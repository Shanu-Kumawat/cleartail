"""Fact-grounded ClearTail co-pilot, template fallback, and fact verifier.

Owner: Person 3 (Strands Agent, Cedar & Polly Voice)

Invariants enforced here:
- The LLM (Bedrock Mantle OpenAI-compatible endpoint) only phrases an answer
  from deterministic engine/Cedar tool facts.
- Every numerical token in an LLM answer is verified against the fact sheet.
  Any invented number, disallowed completion claim, empty response, timeout or
  provider error rejects the LLM answer and returns the deterministic template
  labelled `TEMPLATE_FALLBACK`.
- Reading facts and recommending alternatives both pass through `PolicyGate`,
  so every Cedar decision is audited in DynamoDB.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, Callable

from catalog import (
    DEFAULT_FLIGHT,
    DEFAULT_MAX_BUDGET_INR,
    DEFAULT_MODE,
    FLIGHTS,
    LVP_RVR_THRESHOLD_M,
    normalize_flight,
    normalize_mode,
)
from cascade_service import (
    HOLD_AT_HOME_THRESHOLD_MIN,
    STALE_METAR_LIMIT_MIN,
    build_cascade,
)
from gate import PolicyGate

logger = logging.getLogger(__name__)

COPILOT_LANGS = ("en", "hi")
DEFAULT_COPILOT_LANG = "en"
MAX_QUERY_LENGTH = 1000
MAX_AI_ANSWER_LENGTH = 1500

QUIET_HOURS_END_IST = 7
QUIET_HOURS_DELAY_EXEMPT_MIN = 120

_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
_NUMBER_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")

_DISALLOWED_CLAIM_PATTERNS = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"\bbooked\b",
        r"\brebooked\b",
        r"\bbooking (?:is )?(?:complete|completed|confirmed|done)\b",
        r"\bticket (?:has been |is |was )?(?:changed|booked|confirmed|issued)\b",
        r"\bpayment (?:is )?(?:complete|completed|processed)\b",
        r"\b(?:has|have|was|were) (?:been )?(?:booked|rebooked|changed|confirmed|issued)\b",
        r"\bconfirmed your\b",
        r"\bwe (?:booked|rebooked|changed|confirmed|cancelled|canceled)\b",
        r"\b(?:alert|notification|message) (?:has been |was )?(?:sent|delivered)\b",
        r"बुक (?:हो गया|कर दिया|हो चुका)",
        r"टिकट (?:बदल|कन्फर्म|पक्का)",
    )
)

_SWITCH_INTENT_TOKENS = (
    "switch",
    "rebook",
    "alternative",
    "backup",
    "safe",
    "change",
    "badal",
    "बदल",
    "दूसरी",
    "विकल्प",
    "सुरक्षित",
)


@dataclass(frozen=True)
class TemplateAnswer:
    text: str
    verified_numbers: tuple[str, ...]
    cedar_badge: str


def _unique(items: list[str]) -> tuple[str, ...]:
    seen: set[str] = set()
    ordered: list[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            ordered.append(item)
    return tuple(ordered)


def canonical_number(token: str) -> str:
    """Normalize a numeric token: strip commas, leading/trailing zeros."""

    cleaned = token.replace(",", "")
    value = Decimal(cleaned)
    if value == value.to_integral_value():
        return str(int(value))
    return format(value.normalize(), "f")


def extract_numbers(text: str) -> list[str]:
    translated = text.translate(_DEVANAGARI_DIGITS)
    return [canonical_number(match.group(0)) for match in _NUMBER_RE.finditer(translated)]


def validate_copilot_request(payload: Any) -> tuple[str, str, str, str]:
    if not isinstance(payload, dict):
        raise ValueError("request body must be a JSON object")
    query_raw = payload.get("query")
    if type(query_raw) is not str:
        raise ValueError("query must be a string")
    query = query_raw.strip()
    if not query or len(query) > MAX_QUERY_LENGTH:
        raise ValueError(f"query must be 1..{MAX_QUERY_LENGTH} characters")
    if any(ord(ch) < 32 and ch not in "\n\r\t" for ch in query):
        raise ValueError("query contains control characters")

    lang_raw = payload.get("lang", DEFAULT_COPILOT_LANG)
    if type(lang_raw) is not str:
        raise ValueError("lang must be 'en' or 'hi'")
    lang = lang_raw.strip().lower()
    if lang not in COPILOT_LANGS:
        raise ValueError("lang must be 'en' or 'hi'")

    flight = normalize_flight(payload.get("flight", DEFAULT_FLIGHT))
    mode = normalize_mode(payload.get("mode", DEFAULT_MODE))
    if flight not in FLIGHTS:
        raise ValueError(f"Unknown curated flight: {flight}")
    return query, lang, flight, mode


def build_fact_sheet(cascade: dict[str, Any]) -> dict[str, Any]:
    """Deterministic fact sheet passed to the LLM and the fact verifier."""

    return {
        "flight": cascade["flight"],
        "route": cascade["route"],
        "tail_reg": cascade["tail_reg"],
        "mode": cascade["mode"],
        "provenance": cascade["provenance"],
        "airline_board_status": cascade["airline_board_status"],
        "cleartail_status": cascade["cleartail_status"],
        "projected_delay_min": cascade["projected_delay_min"],
        "projected_delay_range_min": cascade["projected_delay_range_min"],
        "recommendation": cascade["recommendation"],
        "fog_lift_eta_ist": cascade["fog_lift_eta_ist"],
        "hops": [
            {
                "hop": hop["hop"],
                "airport": hop["airport"],
                "city": hop["city"],
                "scheduled_ist": hop["scheduled_ist"],
                "rvr_m": hop["rvr_m"],
                "lvp_active": hop["lvp_active"],
                "runway_rate_per_hr": hop["runway_rate_per_hr"],
                "queue_backlog_min": hop["queue_backlog_min"],
                "turnaround_slack_absorbed_min": hop["turnaround_slack_absorbed_min"],
                "propagated_delay_min": hop["propagated_delay_min"],
                "metar_age_min": hop["metar_age_min"],
            }
            for hop in cascade["hops"]
        ],
        "alternatives": [
            {
                "flight": alt["flight"],
                "departure_ist": alt["departure_ist"],
                "fare_delta_inr": alt["fare_delta_inr"],
                "upstream_origin": alt["upstream_origin"],
                "upstream_min_rvr_m": alt["upstream_min_rvr_m"],
                "touches_lvp_hub": alt["touches_lvp_hub"],
                "cedar_decision": alt["cedar_decision"],
                "cedar_policy_id": alt["cedar_policy_id"],
                "cedar_reason": alt["cedar_reason"],
            }
            for alt in cascade["alternatives"]
        ],
        "policy_rules": {
            "lvp_rvr_threshold_m": LVP_RVR_THRESHOLD_M,
            "max_metar_age_min": STALE_METAR_LIMIT_MIN,
            "quiet_hours_end_ist": QUIET_HOURS_END_IST,
            "quiet_hours_delay_exempt_min": QUIET_HOURS_DELAY_EXEMPT_MIN,
            "default_max_budget_inr": DEFAULT_MAX_BUDGET_INR,
        },
        "data_source_label": cascade["data_source_label"],
    }


def _is_switch_question(query: str) -> bool:
    lower = query.lower()
    return any(token in lower for token in _SWITCH_INTENT_TOKENS)


def build_template_answer(
    query: str, lang: str, cascade: dict[str, Any]
) -> TemplateAnswer:
    """Deterministic engine/Cedar-grounded explanation in English or Hindi."""

    flight = cascade["flight"]
    route = cascade["route"]
    tail_reg = cascade["tail_reg"]
    delay = cascade["projected_delay_min"]
    recommendation = cascade["recommendation"]
    hop1 = cascade["hops"][0]
    city = hop1["city"]
    airport = hop1["airport"]
    rvr = hop1["rvr_m"]
    rate = hop1.get("runway_rate_per_hr") or (15 if hop1["lvp_active"] else 40)
    fog_lift = cascade.get("fog_lift_eta_ist")
    alternatives = cascade.get("alternatives", [])
    clean = next((a for a in alternatives if a["cedar_decision"] == "ALLOW"), None)
    blocked = next((a for a in alternatives if a["cedar_decision"] == "DENY"), None)
    asking_switch = _is_switch_question(query)
    is_delayed = delay >= HOLD_AT_HOME_THRESHOLD_MIN

    if lang == "hi":
        if not is_delayed:
            return TemplateAnswer(
                text=(
                    f"{flight} ({route}) पर अभी कोई बड़ा कोहरा कैस्केड नहीं है। "
                    f"अपस्ट्रीम {city} ({airport}) पर RVR {rvr}m है और अनुमानित देरी "
                    f"+{delay} मिनट है। सलाह: {recommendation}।"
                ),
                verified_numbers=_unique([f"{rvr}m", f"+{delay} min"]),
                cedar_badge="INFO",
            )
        if asking_switch and clean is not None and blocked is not None:
            return TemplateAnswer(
                text=(
                    f"Cedar नीति ने {blocked['flight']} को DENY किया "
                    f"({blocked['upstream_origin']} RVR {blocked['upstream_min_rvr_m']}m, "
                    f"LVP/असुरक्षित) और {clean['flight']} ({clean['departure_ist']} IST) "
                    f"को ALLOW किया ({clean['upstream_origin']} RVR "
                    f"{clean['upstream_min_rvr_m']}m, किराया अंतर "
                    f"+₹{clean['fare_delta_inr']})। यह केवल सिफारिश है; बुकिंग आप स्वयं "
                    "पुष्टि करें।"
                ),
                verified_numbers=_unique(
                    [
                        f"{blocked['upstream_min_rvr_m']}m",
                        f"{clean['upstream_min_rvr_m']}m",
                        f"₹{clean['fare_delta_inr']}",
                    ]
                ),
                cedar_badge="ALLOW",
            )
        if asking_switch and clean is not None:
            return TemplateAnswer(
                text=(
                    f"Cedar नीति ने {clean['flight']} ({clean['departure_ist']} IST) को "
                    f"ALLOW किया ({clean['upstream_origin']} RVR "
                    f"{clean['upstream_min_rvr_m']}m, किराया अंतर "
                    f"+₹{clean['fare_delta_inr']})। {flight} की अनुमानित देरी "
                    f"+{delay} मिनट है; बुकिंग आप स्वयं पुष्टि करें।"
                ),
                verified_numbers=_unique(
                    [
                        f"{clean['upstream_min_rvr_m']}m",
                        f"₹{clean['fare_delta_inr']}",
                        f"+{delay} min",
                    ]
                ),
                cedar_badge="ALLOW",
            )
        if asking_switch:
            return TemplateAnswer(
                text=(
                    f"Cedar नीति ने सभी विकल्पों को DENY किया। {flight} की अनुमानित देरी "
                    f"+{delay} मिनट है और {city} ({airport}) पर RVR {rvr}m है; "
                    "कोहरे वाले विकल्प में दोबारा बुकिंग न करें।"
                ),
                verified_numbers=_unique([f"+{delay} min", f"{rvr}m"]),
                cedar_badge="DENY",
            )
        fog_phrase = f", कोहरा छंटने का अनुमान ~{fog_lift}" if fog_lift else ""
        return TemplateAnswer(
            text=(
                f"एयरपोर्ट बोर्ड पर {flight} '{cascade['airline_board_status']}' दिख रही है, "
                f"लेकिन विमान {tail_reg} पहले {city} ({airport}) में {rvr}m कोहरे "
                f"(LVP, लगभग {rate} arr/hr) में फंसा है। कुल अनुमानित देरी +{delay} मिनट "
                f"है ({recommendation}{fog_phrase})।"
            ),
            verified_numbers=_unique([f"{rvr}m", f"+{delay} min", f"{rate} arr/hr"]),
            cedar_badge="INFO",
        )

    # English
    if not is_delayed:
        return TemplateAnswer(
            text=(
                f"{flight} ({route}) shows clear upstream conditions: {city} "
                f"({airport}) RVR is {rvr}m with +{delay} min projected delay. "
                f"Recommendation: {recommendation}."
            ),
            verified_numbers=_unique([f"{rvr}m", f"+{delay} min"]),
            cedar_badge="INFO",
        )
    if asking_switch and clean is not None and blocked is not None:
        return TemplateAnswer(
            text=(
                f"Cedar blocked {blocked['flight']} (DENY: {blocked['upstream_origin']} "
                f"RVR {blocked['upstream_min_rvr_m']}m under LVP or unsafe) and allowed "
                f"the recommendation to consider {clean['flight']} at "
                f"{clean['departure_ist']} IST (ALLOW: {clean['upstream_origin']} RVR "
                f"{clean['upstream_min_rvr_m']}m, fare delta +₹{clean['fare_delta_inr']}). "
                "This is a recommendation only; you still confirm any rebooking yourself."
            ),
            verified_numbers=_unique(
                [
                    f"{blocked['upstream_min_rvr_m']}m",
                    f"{clean['upstream_min_rvr_m']}m",
                    f"₹{clean['fare_delta_inr']}",
                ]
            ),
            cedar_badge="ALLOW",
        )
    if asking_switch and clean is not None:
        return TemplateAnswer(
            text=(
                f"Cedar allowed the recommendation to consider {clean['flight']} at "
                f"{clean['departure_ist']} IST (ALLOW: {clean['upstream_origin']} RVR "
                f"{clean['upstream_min_rvr_m']}m, fare delta +₹{clean['fare_delta_inr']}). "
                f"{flight} has +{delay} min projected delay; you still confirm any "
                "rebooking yourself."
            ),
            verified_numbers=_unique(
                [
                    f"{clean['upstream_min_rvr_m']}m",
                    f"₹{clean['fare_delta_inr']}",
                    f"+{delay} min",
                ]
            ),
            cedar_badge="ALLOW",
        )
    if asking_switch:
        return TemplateAnswer(
            text=(
                f"Cedar denied every candidate alternative. {flight} has +{delay} min "
                f"projected delay and {city} ({airport}) RVR is {rvr}m; do not rebook "
                "into a fog-tainted option."
            ),
            verified_numbers=_unique([f"+{delay} min", f"{rvr}m"]),
            cedar_badge="DENY",
        )
    fog_phrase = f", fog lift ~{fog_lift}" if fog_lift else ""
    return TemplateAnswer(
        text=(
            f"Although the local board says {cascade['airline_board_status']}, aircraft "
            f"{tail_reg} originates in {city} ({airport}) under {rvr}m CAT-III LVP "
            f"(~{rate} arr/hr). Total propagated delay for {flight} is +{delay} min "
            f"({recommendation}{fog_phrase})."
        ),
        verified_numbers=_unique([f"{rvr}m", f"+{delay} min", f"{rate} arr/hr"]),
        cedar_badge="INFO",
    )


def verify_ai_answer(
    text: Any, facts: dict[str, Any]
) -> tuple[bool, str, list[str]]:
    """Check an LLM answer for invented numbers / disallowed completion claims."""

    if type(text) is not str:
        return False, "EMPTY_AI_RESPONSE", []
    cleaned = text.strip()
    if not cleaned:
        return False, "EMPTY_AI_RESPONSE", []
    if len(cleaned) > MAX_AI_ANSWER_LENGTH:
        return False, "ANSWER_TOO_LONG", []
    if any(ord(ch) < 32 and ch not in "\n\r\t" for ch in cleaned):
        return False, "INVALID_CHARACTERS", []

    for pattern in _DISALLOWED_CLAIM_PATTERNS:
        if pattern.search(cleaned):
            return False, "DISALLOWED_CLAIM", []

    # Use ", " separator so JSON number arrays like [58, 273] don't merge into "58273"
    # under the comma-aware numeric extractor.
    facts_text = json.dumps(facts, ensure_ascii=False, separators=(", ", ":"))
    allowed = set(extract_numbers(facts_text))
    found = extract_numbers(cleaned)
    for number in found:
        if number not in allowed:
            return False, "UNVERIFIED_NUMBER", found
    return True, "VERIFIED", found


# ---------------------------------------------------------------------------
# Bedrock Mantle client (OpenAI-compatible chat completions, SigV4 signed)
# ---------------------------------------------------------------------------

MANTLE_SERVICE = "bedrock-mantle"


def _default_signed_post(
    url: str, body: bytes, timeout_seconds: float, region: str
) -> tuple[int, bytes]:
    """Sign a Mantle request with SigV4 (`bedrock-mantle`) and POST via httpx."""

    import httpx  # bundled in the shared Lambda layer

    import boto3
    from botocore.auth import SigV4Auth
    from botocore.awsrequest import AWSRequest

    headers = {
        "content-type": "application/json",
        "accept": "application/json",
    }
    session = boto3.Session(region_name=region)
    credentials = session.get_credentials()
    if credentials is None:
        raise RuntimeError("No AWS credentials available for Bedrock Mantle")
    frozen = credentials.get_frozen_credentials()
    request = AWSRequest(method="POST", url=url, data=body, headers=headers)
    SigV4Auth(frozen, MANTLE_SERVICE, region).add_auth(request)
    signed_headers = dict(request.prepare().headers)
    with httpx.Client(timeout=timeout_seconds) as client:
        response = client.post(url, content=body, headers=signed_headers)
    return int(response.status_code), response.content


def _extract_content_text(content: Any) -> str | None:
    if isinstance(content, str):
        text = content.strip()
        return text or None
    if isinstance(content, list):
        parts: list[str] = []
        for part in content:
            if isinstance(part, str):
                parts.append(part)
            elif isinstance(part, dict) and type(part.get("text")) is str:
                parts.append(part["text"])
        text = "".join(parts).strip()
        return text or None
    return None


def _extract_mantle_content(data: Any) -> str | None:
    if not isinstance(data, dict):
        return None
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices:
        return None
    choice = choices[0]
    if not isinstance(choice, dict):
        return None
    message = choice.get("message")
    if isinstance(message, dict):
        text = _extract_content_text(message.get("content"))
        if text is not None:
            return text
    # Legacy completions shape: {"choices": [{"text": "..."}]}
    legacy_text = choice.get("text")
    if isinstance(legacy_text, str):
        text = legacy_text.strip()
        return text or None
    return None


class MantleClient:
    """Small fail-safe client for the configured Bedrock Mantle model."""

    def __init__(
        self,
        endpoint: str,
        model: str,
        region: str,
        *,
        post_fn: Callable[[str, bytes, float, str], tuple[int, bytes]] | None = None,
        timeout_seconds: float = 8.0,
    ) -> None:
        self._endpoint = (endpoint or "").strip()
        self._model = (model or "").strip()
        self._region = (region or "").strip()
        self._post_fn = post_fn or _default_signed_post
        self._timeout_seconds = timeout_seconds

    def complete(
        self,
        messages: list[dict[str, str]],
        *,
        max_tokens: int = 350,
        temperature: float = 0.1,
    ) -> str | None:
        if not self._endpoint or not self._model:
            return None
        body = json.dumps(
            {
                "model": self._model,
                "messages": messages,
                "max_tokens": max_tokens,
                "temperature": temperature,
            },
            ensure_ascii=False,
        ).encode("utf-8")
        try:
            status, raw_body = self._post_fn(
                self._endpoint, body, self._timeout_seconds, self._region
            )
        except Exception as exc:
            logger.warning("Bedrock Mantle request failed: %s", type(exc).__name__)
            return None
        if not (200 <= status < 300):
            # Log only the status code: response bodies may contain account or
            # request detail and must not reach user-facing output.
            logger.warning("Bedrock Mantle returned HTTP %s", status)
            return None
        try:
            decoded = (
                raw_body.decode("utf-8")
                if isinstance(raw_body, (bytes, bytearray))
                else raw_body
            )
            data = json.loads(decoded)
        except (TypeError, ValueError, UnicodeDecodeError):
            logger.warning("Bedrock Mantle returned a non-JSON response")
            return None
        content = _extract_mantle_content(data)
        if content is None:
            logger.warning("Bedrock Mantle response had no message content")
        return content


def _copilot_messages(
    query: str, lang: str, facts: dict[str, Any]
) -> list[dict[str, str]]:
    language_name = "Hindi (Devanagari script)" if lang == "hi" else "English"
    system = (
        "You are ClearTail's bilingual flight-disruption explainer. "
        "Explain ONLY using the FACTS JSON. Every number you write must appear "
        "verbatim in FACTS. Never invent numbers, times, prices, or policies. "
        "Never claim a booking, ticket change, payment, or alert was completed; "
        "you only explain and recommend, and the traveler confirms manually. "
        f"Answer in {language_name} in one short plain paragraph (max 80 words), "
        "no markdown lists or headings. Mention the Cedar ALLOW/DENY result when "
        "the question asks about switching or alternative flights."
    )
    user = (
        "FACTS:\n"
        + json.dumps(facts, ensure_ascii=False, separators=(",", ":"))
        + "\nQUESTION: "
        + query
    )
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]


def _denied_view_answer(lang: str, reason_code: str) -> str:
    if lang == "hi":
        return (
            "ClearTail Cedar नीति ने उड़ान तथ्यों तक पहुँच DENY कर दी "
            f"({reason_code})। कोई उड़ान डेटा उपयोग नहीं किया गया।"
        )
    return (
        "ClearTail Cedar policy denied access to flight facts "
        f"({reason_code}). No flight data was used."
    )


def answer_copilot(
    payload: Any,
    *,
    gate: PolicyGate,
    mantle: MantleClient | None = None,
    table: Any | None = None,
    now: datetime | None = None,
    hold_id: str | None = None,
) -> dict[str, Any]:
    """Run the Cedar-gated, fact-verified copilot turn."""

    query, lang, flight, mode = validate_copilot_request(payload)

    view_outcome = gate.view_flight_facts(f"{flight}@{mode}", hold_id=hold_id)
    if not view_outcome.allowed:
        reason_code = view_outcome.decision.reason_code
        return {
            "answer": _denied_view_answer(lang, reason_code),
            "lang": lang,
            "provenance": "TEMPLATE_FALLBACK",
            "cedar_badge": "DENY",
            "verified_numbers": [],
            "flight": flight,
            "mode": mode,
            "cedar": view_outcome.to_dict(),
            "facts_source": None,
            "fallback_reason": "CEDAR_VIEW_DENIED",
            "verification": {
                "accepted": False,
                "reason": "CEDAR_VIEW_DENIED",
                "numbers_checked": [],
            },
        }

    cascade = build_cascade(
        flight, mode, gate=gate, table=table, now=now, hold_id=hold_id
    )
    facts = build_fact_sheet(cascade)
    template = build_template_answer(query, lang, cascade)

    answer_text = template.text
    provenance = "TEMPLATE_FALLBACK"
    verified_numbers = list(template.verified_numbers)
    fallback_reason: str | None = "AI_NOT_CONFIGURED"
    verification_reason = "AI_NOT_CONFIGURED"
    numbers_checked: list[str] = []

    if mantle is not None:
        messages = _copilot_messages(query, lang, facts)
        try:
            raw_answer = mantle.complete(messages)
        except Exception as exc:
            logger.warning("Copilot model call failed: %s", type(exc).__name__)
            raw_answer = None
        if raw_answer is None:
            fallback_reason = "AI_UNAVAILABLE"
            verification_reason = "AI_UNAVAILABLE"
        else:
            ok, reason, found = verify_ai_answer(raw_answer, facts)
            numbers_checked = found
            if ok:
                answer_text = raw_answer.strip()
                provenance = "BEDROCK_MANTLE"
                fallback_reason = None
                verification_reason = "VERIFIED"
                verified_numbers = found or list(template.verified_numbers)
            else:
                fallback_reason = reason
                verification_reason = reason

    return {
        "answer": answer_text,
        "lang": lang,
        "provenance": provenance,
        "cedar_badge": template.cedar_badge,
        "verified_numbers": verified_numbers,
        "flight": flight,
        "mode": mode,
        "cedar": view_outcome.to_dict(),
        "facts_source": cascade["provenance"],
        "fallback_reason": fallback_reason,
        "verification": {
            "accepted": provenance == "BEDROCK_MANTLE",
            "reason": verification_reason,
            "numbers_checked": numbers_checked,
        },
    }
