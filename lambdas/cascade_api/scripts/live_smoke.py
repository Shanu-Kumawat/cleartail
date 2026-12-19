#!/usr/bin/env python3
"""Live smoke test for the deployed ClearTail API (Person 3 routes).

Owner: Person 3 (Strands Agent, Cedar & Polly Voice)

Uses only the Python standard library and needs no AWS credentials. It calls
the public API Gateway endpoints and verifies the real deployed behaviour:

  - /v1/health        returns status=ok (never stub_ok) with expected config
  - /v1/airports      returns 11 replay-labelled airports for delhi_meltdown
  - /v1/cascade       audits 6E-519 DENY (forbid-fog-tainted-rebook) and
                      QP-1402 ALLOW (permit-clean-rebook)
  - /v1/audit         shows both fresh audit rows + ESTIMATED_UNIT_MODEL label
  - /v1/copilot       returns a fact-verified BEDROCK_MANTLE answer or an
                      explicitly labelled TEMPLATE_FALLBACK
  - /v1/voice         synthesizes a Kajal MP3 URL, then serves it from cache

Usage:
    python lambdas/cascade_api/scripts/live_smoke.py
    python lambdas/cascade_api/scripts/live_smoke.py --base-url https://...
    python lambdas/cascade_api/scripts/live_smoke.py --skip-voice
    python lambdas/cascade_api/scripts/live_smoke.py --family-alert  # sends a real SNS test alert

Exit code is 0 when there are no FAIL results (WARN is allowed and printed),
1 otherwise.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable

DEFAULT_BASE_URL = "https://je81la0ru6.execute-api.ap-southeast-2.amazonaws.com"
DEFAULT_REGION = "ap-southeast-2"
DEFAULT_TIMEOUT = 15.0
DEFAULT_AUDIT_RETRIES = 5
DEFAULT_AUDIT_RETRY_DELAY = 1.0

PASS = "PASS"
FAIL = "FAIL"
WARN = "WARN"

# Expected policy IDs are the stable logical @id values, which require
# CEDAR_POLICY_ID_MAP in the deployed Lambda environment.
EXPECTED_CASCADE_POLICIES: dict[str, tuple[str, str]] = {
    "6E-519": ("DENY", "forbid-fog-tainted-rebook"),
    "QP-1402": ("ALLOW", "permit-clean-rebook"),
}

DEFAULT_REPLAY_DELAY_MIN = 136


def voice_smoke_text(delay_min: int) -> str:
    return (
        f"ClearTail smoke test: flight 6E-214 is delayed by {delay_min} minutes due to fog "
        "at Delhi."
    )


@dataclass(frozen=True)
class CheckResult:
    name: str
    status: str
    detail: str


class TransportError(RuntimeError):
    """Raised when the HTTP request itself could not be completed."""


def is_stub(payload: Any) -> bool:
    return isinstance(payload, dict) and payload.get("status") == "stub_ok"


def http_json(
    method: str, url: str, payload: dict[str, Any] | None, timeout: float
) -> tuple[int, Any, str]:
    """Perform one HTTP request and return (status, parsed_json, raw_text)."""

    data: bytes | None = None
    headers = {
        "accept": "application/json",
        "user-agent": "cleartail-live-smoke/1.0",
    }
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["content-type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status = int(getattr(response, "status", response.getcode()))
            raw = response.read()
    except urllib.error.HTTPError as exc:
        status = int(exc.code)
        raw = exc.read() if exc.fp is not None else b""
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        raise TransportError(f"{method} {url} failed: {exc}") from exc
    text = raw.decode("utf-8", "replace")
    try:
        parsed = json.loads(text) if text else None
    except ValueError:
        parsed = None
    return status, parsed, text


def _base_problem(status: int, body: Any) -> str | None:
    if status != 200:
        return f"HTTP {status}"
    if body is None:
        return "response body is not JSON"
    if not isinstance(body, dict):
        return "response body is not a JSON object"
    if is_stub(body):
        return "endpoint returned legacy status=stub_ok (stub handler still deployed)"
    return None


def evaluate_health(
    status: int, body: Any, *, expected_region: str = DEFAULT_REGION
) -> CheckResult:
    problem = _base_problem(status, body)
    if problem:
        return CheckResult("health", FAIL, problem)
    if body.get("status") != "ok":
        return CheckResult("health", FAIL, f"unexpected status: {body.get('status')!r}")
    if body.get("region") != expected_region:
        return CheckResult(
            "health",
            FAIL,
            f"region={body.get('region')!r}, expected {expected_region!r}",
        )
    if body.get("policy_store_configured") is not True:
        return CheckResult(
            "health",
            FAIL,
            "policy_store_configured is not true; Cedar calls will fail closed",
        )
    if body.get("audit_table_configured") is not True:
        return CheckResult(
            "health",
            FAIL,
            "audit_table_configured is not true; ALLOW outcomes downgrade on audit failure",
        )
    flags = (
        f"policy_store=ok audit_table=ok "
        f"mantle_configured={body.get('mantle_configured')}"
    )
    if body.get("mantle_configured") is not True:
        return CheckResult(
            "health",
            WARN,
            f"service ok ({flags}); copilot will use labelled TEMPLATE_FALLBACK",
        )
    return CheckResult("health", PASS, f"status=ok region={expected_region} {flags}")


def evaluate_airports(status: int, body: Any) -> CheckResult:
    problem = _base_problem(status, body)
    if problem:
        return CheckResult("airports", FAIL, problem)
    airports = body.get("airports")
    if not isinstance(airports, list):
        return CheckResult("airports", FAIL, "missing airports list")
    if len(airports) != 11:
        return CheckResult("airports", FAIL, f"expected 11 airports, got {len(airports)}")
    if body.get("mode") != "delhi_meltdown":
        return CheckResult(
            "airports", FAIL, f"unexpected mode: {body.get('mode')!r}"
        )
    if body.get("weather_source") != "REPLAY_ARCHIVE":
        return CheckResult(
            "airports",
            FAIL,
            f"replay mode must be labelled REPLAY_ARCHIVE, got {body.get('weather_source')!r}",
        )
    bad = [
        airport
        for airport in airports
        if not isinstance(airport, dict) or airport.get("source") != "REPLAY_ARCHIVE"
    ]
    if bad:
        return CheckResult(
            "airports", FAIL, f"{len(bad)} airport rows lack the REPLAY_ARCHIVE label"
        )
    icaos = {
        airport.get("icao")
        for airport in airports
        if isinstance(airport, dict) and isinstance(airport.get("icao"), str)
    }
    if len(icaos) != 11:
        return CheckResult("airports", FAIL, "airport ICAO codes are missing/duplicated")
    return CheckResult(
        "airports",
        PASS,
        "11 airports for delhi_meltdown, all labelled REPLAY_ARCHIVE",
    )


def evaluate_cascade(status: int, body: Any) -> CheckResult:
    problem = _base_problem(status, body)
    if problem:
        return CheckResult("cascade", FAIL, problem)
    errors: list[str] = []
    if body.get("flight") != "6E-214":
        errors.append(f"flight={body.get('flight')!r}")
    delay = body.get("projected_delay_min")
    if type(delay) is not int or delay < 0:
        errors.append(f"projected_delay_min={delay!r}")
        delay = 0
    if delay < 90:
        errors.append(f"delhi_meltdown should have >=90 min delay, got {delay}")
    expected_recommendation = "HOLD_AT_HOME" if delay >= 90 else "PROCEED_NORMAL"
    if body.get("recommendation") != expected_recommendation:
        errors.append(
            f"recommendation={body.get('recommendation')!r}, expected {expected_recommendation!r}"
        )
    provenance = body.get("provenance")
    if not isinstance(provenance, dict):
        errors.append("missing provenance object")
    else:
        if provenance.get("weather") != "REPLAY_ARCHIVE":
            errors.append(
                f"provenance.weather={provenance.get('weather')!r}, expected REPLAY_ARCHIVE"
            )
        if provenance.get("rotation") != "PUBLISHED_ROTATION_MODEL":
            errors.append(
                f"provenance.rotation={provenance.get('rotation')!r}, expected PUBLISHED_ROTATION_MODEL"
            )

    alternatives = body.get("alternatives")
    by_flight: dict[str, dict[str, Any]] = {}
    if not isinstance(alternatives, list):
        errors.append("missing alternatives list")
    else:
        for alt in alternatives:
            if isinstance(alt, dict) and isinstance(alt.get("flight"), str):
                by_flight[alt["flight"]] = alt

    for flight, (expected_decision, expected_policy) in EXPECTED_CASCADE_POLICIES.items():
        alt = by_flight.get(flight)
        if alt is None:
            errors.append(f"missing alternative {flight}")
            continue
        if alt.get("cedar_decision") != expected_decision:
            errors.append(
                f"{flight} cedar_decision={alt.get('cedar_decision')!r}, expected {expected_decision}"
            )
        actual_policy = alt.get("cedar_policy_id")
        if actual_policy != expected_policy:
            hint = (
                " (CEDAR_POLICY_ID_MAP missing or not covering this policy?)"
                if actual_policy != expected_policy
                else ""
            )
            errors.append(
                f"{flight} cedar_policy_id={actual_policy!r}, expected {expected_policy!r}{hint}"
            )
        if alt.get("cedar_audit_written") is not True:
            errors.append(f"{flight} cedar_audit_written is not true")
        reason = alt.get("cedar_reason")
        if not isinstance(reason, str) or not reason.strip():
            errors.append(f"{flight} cedar_reason is empty")

    fog = by_flight.get("6E-519")
    if fog is not None:
        rvr = fog.get("upstream_min_rvr_m")
        if not isinstance(rvr, int) or isinstance(rvr, bool):
            errors.append(f"6E-519 upstream_min_rvr_m={rvr!r}")
        elif rvr >= 550 and fog.get("touches_lvp_hub") is not True:
            errors.append(
                f"6E-519 should be fog-tainted but has rvr={rvr}, touches_lvp_hub={fog.get('touches_lvp_hub')!r}"
            )
    clean = by_flight.get("QP-1402")
    if clean is not None:
        rvr = clean.get("upstream_min_rvr_m")
        if not isinstance(rvr, int) or isinstance(rvr, bool) or rvr < 550:
            errors.append(f"QP-1402 upstream_min_rvr_m={rvr!r}, expected >=550")
        if clean.get("touches_lvp_hub") is not False:
            errors.append(
                f"QP-1402 touches_lvp_hub={clean.get('touches_lvp_hub')!r}, expected false"
            )

    if errors:
        return CheckResult("cascade", FAIL, "; ".join(errors))
    return CheckResult(
        "cascade",
        PASS,
        f"6E-214 delay={delay} min HOLD_AT_HOME; "
        "6E-519 DENY forbid-fog-tainted-rebook (audited); "
        "QP-1402 ALLOW permit-clean-rebook (audited)",
    )


def evaluate_audit(status: int, body: Any) -> CheckResult:
    problem = _base_problem(status, body)
    if problem:
        return CheckResult("audit", FAIL, problem)
    if body.get("audit_status") != "ok":
        return CheckResult(
            "audit",
            FAIL,
            f"audit_status={body.get('audit_status')!r} (table or GSI1 query unavailable?)",
        )
    records = body.get("records")
    if not isinstance(records, list) or not records:
        return CheckResult(
            "audit",
            FAIL,
            "no audit records returned yet (GSI eventual consistency or audit write failure)",
        )
    metrics = body.get("metrics")
    if not isinstance(metrics, dict) or metrics.get("source") != "ESTIMATED_UNIT_MODEL":
        return CheckResult(
            "audit",
            FAIL,
            "metrics.source must be labelled ESTIMATED_UNIT_MODEL",
        )
    missing: list[str] = []
    for flight, (expected_decision, expected_policy) in EXPECTED_CASCADE_POLICIES.items():
        found = any(
            isinstance(record, dict)
            and record.get("action") == "recommend_switch"
            and record.get("resource") == flight
            and record.get("decision") == expected_decision
            and record.get("policy_id") == expected_policy
            for record in records
        )
        if not found:
            missing.append(
                f"{flight} {expected_decision} {expected_policy}"
            )
    if missing:
        return CheckResult(
            "audit",
            FAIL,
            "missing fresh audit rows: "
            + ", ".join(missing)
            + " (check cascade cedar_audit_written / CEDAR_POLICY_ID_MAP / GSI1)",
        )
    return CheckResult(
        "audit",
        PASS,
        f"found audited 6E-519 DENY and QP-1402 ALLOW among {len(records)} records; "
        "metrics.source=ESTIMATED_UNIT_MODEL",
    )


def evaluate_copilot(status: int, body: Any) -> CheckResult:
    problem = _base_problem(status, body)
    if problem:
        return CheckResult("copilot", FAIL, problem)
    answer = body.get("answer")
    if not isinstance(answer, str) or not answer.strip():
        return CheckResult("copilot", FAIL, "answer is empty")
    badge = body.get("cedar_badge")
    if badge not in ("ALLOW", "DENY", "INFO"):
        return CheckResult("copilot", FAIL, f"unexpected cedar_badge={badge!r}")
    verification = body.get("verification")
    if not isinstance(verification, dict):
        return CheckResult("copilot", FAIL, "missing verification object")
    provenance = body.get("provenance")
    if provenance == "BEDROCK_MANTLE":
        if verification.get("accepted") is not True or verification.get("reason") != "VERIFIED":
            return CheckResult(
                "copilot",
                FAIL,
                "provenance=BEDROCK_MANTLE without verification.accepted=true/VERIFIED",
            )
        return CheckResult(
            "copilot",
            PASS,
            f"BEDROCK_MANTLE answer accepted by fact verifier (cedar_badge={badge})",
        )
    if provenance != "TEMPLATE_FALLBACK":
        return CheckResult("copilot", FAIL, f"unexpected provenance={provenance!r}")
    if verification.get("accepted") is not False:
        return CheckResult(
            "copilot",
            FAIL,
            "TEMPLATE_FALLBACK must report verification.accepted=false",
        )
    reason = body.get("fallback_reason") or verification.get("reason")
    if body.get("fallback_reason") == "CEDAR_VIEW_DENIED":
        return CheckResult(
            "copilot",
            FAIL,
            f"Cedar view_flight_facts was DENIED ({reason}); check policy store, IAM and audit table",
        )
    return CheckResult(
        "copilot",
        WARN,
        f"labelled TEMPLATE_FALLBACK ({reason}) instead of a verified Mantle answer",
    )


def evaluate_voice_first(status: int, body: Any) -> CheckResult:
    problem = _base_problem(status, body)
    if problem:
        return CheckResult("voice", FAIL, problem)
    errors: list[str] = []
    if body.get("voice_id") != "Kajal":
        errors.append(f"voice_id={body.get('voice_id')!r}, expected Kajal")
    if body.get("lang") != "en-IN":
        errors.append(f"lang={body.get('lang')!r}, expected en-IN")
    if body.get("flight") != "6E-214":
        errors.append(f"flight={body.get('flight')!r}, expected 6E-214")
    url = body.get("audio_url")
    if not isinstance(url, str) or not url.startswith("https://"):
        errors.append(
            f"audio_url missing or not HTTPS (voice_error={body.get('voice_error')!r}, "
            f"fallback_browser_tts={body.get('fallback_browser_tts')!r})"
        )
    else:
        path = urllib.parse.urlparse(url).path
        if ".mp3" not in path:
            errors.append(f"audio_url path does not look like an MP3: {path!r}")
    if body.get("fallback_browser_tts") is not False:
        errors.append(
            f"fallback_browser_tts={body.get('fallback_browser_tts')!r}, expected false"
        )
    family = body.get("family_alert")
    if not isinstance(family, dict) or family.get("requested") is not False:
        errors.append(f"unexpected family_alert for notify_family=false: {family!r}")
    if errors:
        return CheckResult("voice", FAIL, "; ".join(errors))
    cache_note = "cache hit on first call" if body.get("cache_hit") else "synthesized and cached"
    return CheckResult("voice", PASS, f"Kajal en-IN MP3 URL returned ({cache_note})")


def evaluate_voice_cached(status: int, body: Any) -> CheckResult:
    problem = _base_problem(status, body)
    if problem:
        return CheckResult("voice-cache", FAIL, problem)
    errors: list[str] = []
    if body.get("cache_hit") is not True:
        errors.append(f"cache_hit={body.get('cache_hit')!r}, expected true on repeat call")
    url = body.get("audio_url")
    if not isinstance(url, str) or not url.startswith("https://"):
        errors.append(f"audio_url missing (voice_error={body.get('voice_error')!r})")
    if body.get("voice_id") != "Kajal":
        errors.append(f"voice_id={body.get('voice_id')!r}, expected Kajal")
    if body.get("fallback_browser_tts") is not False:
        errors.append(f"fallback_browser_tts={body.get('fallback_browser_tts')!r}")
    if errors:
        return CheckResult("voice-cache", FAIL, "; ".join(errors))
    return CheckResult(
        "voice-cache", PASS, "repeat call returned cache_hit=true with presigned MP3 URL"
    )


def evaluate_family_alert(status: int, body: Any) -> CheckResult:
    problem = _base_problem(status, body)
    if problem:
        return CheckResult("voice-family", FAIL, problem)
    family = body.get("family_alert")
    if not isinstance(family, dict):
        return CheckResult("voice-family", FAIL, "missing family_alert object")
    if family.get("requested") is not True:
        return CheckResult("voice-family", FAIL, "family_alert.requested is not true")
    if family.get("decision") != "ALLOW":
        return CheckResult(
            "voice-family",
            FAIL,
            f"family_alert decision={family.get('decision')!r} "
            f"policy_id={family.get('policy_id')!r} reason={family.get('reason')!r} "
            f"error={family.get('error')!r}",
        )
    if family.get("audit_written") is not True:
        return CheckResult("voice-family", FAIL, "family_alert audit_written is not true")
    if family.get("sent") is not True:
        return CheckResult(
            "voice-family",
            FAIL,
            f"family_alert ALLOW audited but SNS not sent (error={family.get('error')!r})",
        )
    return CheckResult(
        "voice-family",
        PASS,
        f"family_alert ALLOW policy_id={family.get('policy_id')!r} sent=true "
        f"message_id={family.get('message_id', '')}",
    )


def run_smoke(
    base_url: str,
    *,
    timeout: float = DEFAULT_TIMEOUT,
    audit_retries: int = DEFAULT_AUDIT_RETRIES,
    audit_retry_delay: float = DEFAULT_AUDIT_RETRY_DELAY,
    expected_region: str = DEFAULT_REGION,
    skip_copilot: bool = False,
    skip_voice: bool = False,
    family_alert: bool = False,
    http_fn: Callable[
        [str, str, dict[str, Any] | None, float], tuple[int, Any, str]
    ] = http_json,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> list[CheckResult]:
    base = base_url.rstrip("/")
    results: list[CheckResult] = []

    def request(name: str, method: str, path: str, payload: dict[str, Any] | None = None):
        try:
            status, body, _text = http_fn(method, base + path, payload, timeout)
        except TransportError as exc:
            results.append(CheckResult(name, FAIL, str(exc)))
            return None
        return status, body

    def simple_check(name: str, method: str, path: str, evaluator) -> None:
        outcome = request(name, method, path)
        if outcome is None:
            return
        results.append(evaluator(*outcome))

    simple_check("health", "GET", "/v1/health", lambda st, b: evaluate_health(st, b, expected_region=expected_region))
    simple_check("airports", "GET", "/v1/airports?mode=delhi_meltdown", evaluate_airports)
    cascade_delay_min = DEFAULT_REPLAY_DELAY_MIN
    cascade_outcome = request("cascade", "GET", "/v1/cascade?flight=6E-214&mode=delhi_meltdown")
    if cascade_outcome is not None:
        cascade_status, cascade_body = cascade_outcome
        results.append(evaluate_cascade(cascade_status, cascade_body))
        if isinstance(cascade_body, dict) and type(cascade_body.get("projected_delay_min")) is int:
            cascade_delay_min = cascade_body["projected_delay_min"]

    audit_result = CheckResult("audit", FAIL, "not run")
    attempts = max(1, audit_retries)
    for attempt in range(1, attempts + 1):
        outcome = request("audit", "GET", "/v1/audit?limit=50")
        if outcome is None:
            audit_result = results.pop()  # keep the transport failure as audit result
            break
        audit_result = evaluate_audit(*outcome)
        if audit_result.status == PASS:
            break
        if attempt < attempts:
            sleep_fn(audit_retry_delay)
    results.append(audit_result)

    if not skip_copilot:
        outcome = request(
            "copilot",
            "POST",
            "/v1/copilot",
            {
                "query": "Should I switch to an alternative flight?",
                "lang": "en",
                "flight": "6E-214",
                "mode": "delhi_meltdown",
            },
        )
        if outcome is not None:
            results.append(evaluate_copilot(*outcome))

    if not skip_voice:
        voice_payload = {
            "text": voice_smoke_text(cascade_delay_min),
            "lang": "en-IN",
            "flight": "6E-214",
            "notify_family": False,
        }
        first = request("voice", "POST", "/v1/voice", voice_payload)
        if first is not None:
            results.append(evaluate_voice_first(*first))
            second = request("voice-cache", "POST", "/v1/voice", voice_payload)
            if second is not None:
                results.append(evaluate_voice_cached(*second))
        if family_alert:
            alert = request(
                "voice-family",
                "POST",
                "/v1/voice",
                {
                    "text": voice_smoke_text(cascade_delay_min),
                    "lang": "en-IN",
                    "flight": "6E-214",
                    "notify_family": True,
                    "family_alert_consent": True,
                    "local_hour_ist": 12,
                    "projected_delay_min": cascade_delay_min,
                    "hold_id": "live-smoke",
                },
            )
            if alert is not None:
                results.append(evaluate_family_alert(*alert))

    return results


def print_results(results: list[CheckResult]) -> None:
    for result in results:
        print(f"[{result.status}] {result.name}: {result.detail}")
    passed = sum(1 for r in results if r.status == PASS)
    warned = sum(1 for r in results if r.status == WARN)
    failed = sum(1 for r in results if r.status == FAIL)
    print(f"\nSummary: {passed} passed, {warned} warning(s), {failed} failed")


def _positive_float(raw: str) -> float:
    value = float(raw)
    if value <= 0:
        raise argparse.ArgumentTypeError("must be > 0")
    return value


def _non_negative_float(raw: str) -> float:
    value = float(raw)
    if value < 0:
        raise argparse.ArgumentTypeError("must be >= 0")
    return value


def _positive_int(raw: str) -> int:
    value = int(raw)
    if value <= 0:
        raise argparse.ArgumentTypeError("must be > 0")
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Live smoke test for the deployed ClearTail API."
    )
    parser.add_argument(
        "--base-url",
        default=DEFAULT_BASE_URL,
        help=f"API Gateway base URL (default: {DEFAULT_BASE_URL})",
    )
    parser.add_argument(
        "--timeout",
        type=_positive_float,
        default=DEFAULT_TIMEOUT,
        help="per-request timeout in seconds",
    )
    parser.add_argument(
        "--region",
        default=DEFAULT_REGION,
        help=f"expected AWS region in /v1/health (default: {DEFAULT_REGION})",
    )
    parser.add_argument(
        "--audit-retries",
        type=_positive_int,
        default=DEFAULT_AUDIT_RETRIES,
        help="attempts for the audit check (GSI eventual consistency)",
    )
    parser.add_argument(
        "--audit-retry-delay",
        type=_non_negative_float,
        default=DEFAULT_AUDIT_RETRY_DELAY,
        help="seconds between audit check attempts",
    )
    parser.add_argument(
        "--skip-copilot",
        action="store_true",
        help="skip the /v1/copilot check (avoids a Bedrock Mantle call)",
    )
    parser.add_argument(
        "--skip-voice",
        action="store_true",
        help="skip the /v1/voice checks (avoids a Polly synthesis call)",
    )
    parser.add_argument(
        "--family-alert",
        action="store_true",
        help="also post a consented family alert (publishes a REAL SNS message)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    results = run_smoke(
        args.base_url,
        timeout=args.timeout,
        audit_retries=args.audit_retries,
        audit_retry_delay=args.audit_retry_delay,
        expected_region=args.region,
        skip_copilot=args.skip_copilot,
        skip_voice=args.skip_voice,
        family_alert=args.family_alert,
    )
    print_results(results)
    return 0 if all(r.status != FAIL for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
