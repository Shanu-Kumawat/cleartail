"""Amazon Polly (Kajal Neural, hi-IN/en-IN) Voice Alert & S3 Hash Cache Lambda.

Owner: Person 3 (Strands Agent, Cedar & Polly Voice)

Route: POST /v1/voice (API Gateway HTTP API v2)

Flow:
1. Validate the request and compute `sha256 = SHA-256(lang + "\\n" + text)`.
2. Serve a cache hit from DynamoDB (`PK=VOICE#<sha>`, `SK=LANG#<lang>`) when
   the cached S3 object still exists; otherwise synthesize with Amazon Polly
   `Engine="neural"`, `VoiceId="Kajal"`, `LanguageCode=hi-IN|en-IN`, store the
   MP3 in the private S3 audio bucket, and write the 30-day cache row.
3. Return a short-lived presigned S3 URL. If Polly/S3 fails, return
   `audio_url: null` with `fallback_browser_tts: true` (never a false delivery
   claim).
4. Optional family pickup alert: gated by a fail-closed Amazon Verified
   Permissions `notify_pickup_contact` check (explicit consent + quiet hours)
   AND an audit row write. If Cedar denies, errors, or the audit write fails,
   SNS is NOT published. The ALLOW/DENY outcome is always audited under
   `AUDIT#<hold_id>` / `TS#<ISO_UTC>` (same schema as cascade_api).

NOTE for Person 2: `PollyVoiceFn` currently lacks
`verifiedpermissions:IsAuthorized` in `infra/lib/cleartail-stack.ts`. Until
that grant is added, this handler fails closed (DENY `POLICY_ENGINE_ERROR`)
and does not publish family SNS alerts. Audio synthesis/caching still works.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Mapping
from urllib.parse import parse_qs

logger = logging.getLogger(__name__)

SERVICE_NAME = "cleartail-polly-voice"
VOICE_ID = "Kajal"
POLLY_ENGINE = "neural"
POLLY_OUTPUT_FORMAT = "mp3"
ALLOWED_LANGS = ("hi-IN", "en-IN")
MAX_TEXT_LENGTH = 2800
MAX_AUDIO_BYTES = 5 * 1024 * 1024
DEFAULT_LANG = "en-IN"

ALLOW = "ALLOW"
DENY = "DENY"
ENGINE_VERIFIED_PERMISSIONS = "AMAZON_VERIFIED_PERMISSIONS"
ACTION_NOTIFY_PICKUP_CONTACT = "notify_pickup_contact"

DEFAULT_HOLD_ID = "NO_HOLD"
INVALID_RESOURCE_LABEL = "INVALID_RESOURCE"
DEFAULT_AUDIT_TTL_DAYS = 30
DEFAULT_CACHE_TTL_DAYS = 30
DEFAULT_URL_EXPIRES_SECONDS = 3600
DEFAULT_REGION = "ap-southeast-2"

REASON_INVALID_INPUT = "INVALID_INPUT"
REASON_POLICY_STORE_NOT_CONFIGURED = "POLICY_STORE_NOT_CONFIGURED"
REASON_POLICY_ENGINE_ERROR = "POLICY_ENGINE_ERROR"
REASON_POLICY_ENGINE_RESPONSE_INVALID = "POLICY_ENGINE_RESPONSE_INVALID"
REASON_DEFAULT_DENY = "DEFAULT_DENY"
REASON_AUDIT_WRITE_FAILED = "AUDIT_WRITE_FAILED"

_FLIGHT_SAFE_RE = re.compile(r"^[A-Z0-9][A-Z0-9 _-]{0,31}$")
_MAX_HOLD_ID_LENGTH = 128
_MAX_FIELD_LENGTH = 256
_MAX_RESOURCE_LENGTH = 512


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# Settings (self-contained: polly_voice does not share cascade_api's folder)
# ---------------------------------------------------------------------------


def _parse_policy_id_map(raw: str | None) -> dict[str, str]:
    if not raw:
        return {}
    try:
        parsed: Any = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    if not isinstance(parsed, dict):
        return {}
    result: dict[str, str] = {}
    for raw_id, logical_id in parsed.items():
        if (
            isinstance(raw_id, str)
            and raw_id.strip()
            and isinstance(logical_id, str)
            and logical_id.strip()
        ):
            result[raw_id.strip()] = logical_id.strip()
    return result


def _parse_positive_int(raw: str | None, default: int) -> int:
    if raw is None:
        return default
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return default
    return value if value > 0 else default


@dataclass(frozen=True)
class VoiceSettings:
    policy_store_id: str = ""
    table_name: str = ""
    audio_bucket: str = ""
    alerts_topic_arn: str = ""
    region: str = DEFAULT_REGION
    policy_id_map: Mapping[str, str] = field(default_factory=dict)
    audit_ttl_days: int = DEFAULT_AUDIT_TTL_DAYS
    cache_ttl_days: int = DEFAULT_CACHE_TTL_DAYS
    url_expires_seconds: int = DEFAULT_URL_EXPIRES_SECONDS

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> "VoiceSettings":
        env = os.environ if environ is None else environ
        return cls(
            policy_store_id=(env.get("POLICY_STORE_ID") or "").strip(),
            table_name=(env.get("TABLE_NAME") or "").strip(),
            audio_bucket=(env.get("AUDIO_BUCKET") or "").strip(),
            alerts_topic_arn=(env.get("ALERTS_TOPIC_ARN") or "").strip(),
            region=(env.get("AWS_REGION") or DEFAULT_REGION).strip()
            or DEFAULT_REGION,
            policy_id_map=_parse_policy_id_map(env.get("CEDAR_POLICY_ID_MAP")),
            audit_ttl_days=_parse_positive_int(
                env.get("AUDIT_TTL_DAYS"), DEFAULT_AUDIT_TTL_DAYS
            ),
            cache_ttl_days=_parse_positive_int(
                env.get("VOICE_CACHE_TTL_DAYS"), DEFAULT_CACHE_TTL_DAYS
            ),
            url_expires_seconds=_parse_positive_int(
                env.get("VOICE_URL_EXPIRES_SECONDS"), DEFAULT_URL_EXPIRES_SECONDS
            ),
        )


@dataclass
class VoiceDependencies:
    settings: VoiceSettings
    table: Any | None = None
    s3: Any | None = None
    polly: Any | None = None
    sns: Any | None = None
    avp: Any | None = None
    now_fn: Callable[[], datetime] = _utcnow


def build_dependencies(environ: Mapping[str, str] | None = None) -> VoiceDependencies:
    env = os.environ if environ is None else environ
    settings = VoiceSettings.from_env(env)

    import boto3  # provided by the Python 3.12 Lambda runtime

    region = settings.region
    session = boto3.Session(region_name=region)
    table: Any | None = None
    if settings.table_name:
        table = session.resource("dynamodb", region_name=region).Table(
            settings.table_name
        )
    return VoiceDependencies(
        settings=settings,
        table=table,
        s3=session.client("s3", region_name=region),
        polly=session.client("polly", region_name=region),
        sns=session.client("sns", region_name=region),
        avp=session.client("verifiedpermissions", region_name=region),
    )


# ---------------------------------------------------------------------------
# Request parsing / validation
# ---------------------------------------------------------------------------


class HttpError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


@dataclass(frozen=True)
class VoiceRequest:
    text: str
    lang: str
    flight: str
    notify_family: bool
    family_alert_consent: bool
    local_hour_ist: int
    projected_delay_min: int
    hold_id: str | None


def _is_long(value: Any) -> bool:
    return type(value) is int


def _has_forbidden_control(value: str, *, allow_whitespace: bool = False) -> bool:
    for ch in value:
        code = ord(ch)
        if code < 32:
            if allow_whitespace and ch in "\n\r\t":
                continue
            return True
        if code == 127:
            return True
    return False


def _ist_hour(now: datetime) -> int:
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    ist = timezone(timedelta(hours=5, minutes=30))
    return now.astimezone(ist).hour


def validate_voice_request(payload: Any, *, now: datetime) -> VoiceRequest:
    if not isinstance(payload, dict):
        raise ValueError("request body must be a JSON object")

    raw_text = payload.get("text")
    if type(raw_text) is not str:
        raise ValueError("text must be a string")
    text = raw_text.strip()
    if not text or len(text) > MAX_TEXT_LENGTH:
        raise ValueError(f"text must be 1..{MAX_TEXT_LENGTH} characters")
    if _has_forbidden_control(text, allow_whitespace=True):
        raise ValueError("text contains unsupported control characters")

    raw_lang = payload.get("lang", DEFAULT_LANG)
    if type(raw_lang) is not str:
        raise ValueError("lang must be 'hi-IN' or 'en-IN'")
    lang = raw_lang.strip()
    if lang not in ALLOWED_LANGS:
        raise ValueError("lang must be 'hi-IN' or 'en-IN'")

    raw_flight = payload.get("flight")
    if raw_flight is None:
        flight = "VOICE-ALERT"
    elif type(raw_flight) is str and raw_flight.strip():
        flight = raw_flight.strip().upper()
        if not _FLIGHT_SAFE_RE.match(flight):
            raise ValueError("flight contains unsupported characters")
    else:
        raise ValueError("flight must be a short alphanumeric identifier")

    raw_notify = payload.get("notify_family", False)
    if type(raw_notify) is not bool:
        raise ValueError("notify_family must be a boolean")
    notify_family = raw_notify

    if "family_alert_consent" in payload:
        raw_consent = payload.get("family_alert_consent")
        if type(raw_consent) is not bool:
            raise ValueError("family_alert_consent must be a boolean")
        consent = raw_consent
    else:
        # The web client sends explicit traveler opt-in as `notify_family`.
        consent = notify_family

    if "local_hour_ist" in payload:
        raw_hour = payload.get("local_hour_ist")
        if not _is_long(raw_hour) or not 0 <= raw_hour <= 23:
            raise ValueError("local_hour_ist must be an integer between 0 and 23")
        local_hour_ist = raw_hour
    else:
        local_hour_ist = _ist_hour(now)

    if "projected_delay_min" in payload:
        raw_delay = payload.get("projected_delay_min")
        if not _is_long(raw_delay) or raw_delay < 0:
            raise ValueError("projected_delay_min must be a non-negative integer")
        projected_delay_min = raw_delay
    else:
        projected_delay_min = 0

    raw_hold = payload.get("hold_id")
    if raw_hold is not None and type(raw_hold) is not str:
        raise ValueError("hold_id must be a string")
    hold_id = raw_hold

    return VoiceRequest(
        text=text,
        lang=lang,
        flight=flight,
        notify_family=notify_family,
        family_alert_consent=consent,
        local_hour_ist=local_hour_ist,
        projected_delay_min=projected_delay_min,
        hold_id=hold_id,
    )


def _response(status: int, payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "statusCode": status,
        "headers": {
            "content-type": "application/json",
            "cache-control": "no-store",
        },
        "body": json.dumps(payload, ensure_ascii=False),
    }


def _parse_event(event: Any) -> tuple[str, str, dict[str, Any]]:
    if not isinstance(event, dict):
        raise HttpError(400, "invalid_event")

    method_raw = (
        ((event.get("requestContext") or {}).get("http") or {}).get("method")
        if isinstance(event.get("requestContext"), dict)
        else None
    ) or event.get("httpMethod") or "GET"
    method = str(method_raw).upper()

    raw_path = event.get("rawPath") or event.get("path") or "/"
    if not isinstance(raw_path, str):
        raw_path = "/"
    if "?" in raw_path:
        raw_path = raw_path.split("?", 1)[0]
    path = raw_path.rstrip("/") or "/"

    body: dict[str, Any] = {}
    raw_body = event.get("body")
    if raw_body is not None and raw_body != "":
        if type(raw_body) is not str:
            raise HttpError(400, "invalid_body")
        if event.get("isBase64Encoded"):
            try:
                raw_body = base64.b64decode(raw_body).decode("utf-8")
            except Exception:
                raise HttpError(400, "invalid_base64_body") from None
        if method in ("POST", "PUT", "PATCH"):
            try:
                parsed = json.loads(raw_body)
            except ValueError:
                raise HttpError(400, "invalid_json_body") from None
            if not isinstance(parsed, dict):
                raise HttpError(400, "body_must_be_json_object")
            body = parsed
    elif method in ("POST", "PUT", "PATCH"):
        raise HttpError(400, "missing_json_body")
    return method, path, body


# ---------------------------------------------------------------------------
# Fail-closed Cedar check for notify_pickup_contact
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class NotifyDecision:
    decision: str
    action: str
    resource_id: str
    reason_code: str
    policy_id: str | None = None
    error: str | None = None


def _valid_text(value: Any, *, max_length: int) -> bool:
    if type(value) is not str:
        return False
    if not value or value != value.strip() or len(value) > max_length:
        return False
    return not any(ord(ch) < 32 for ch in value)


def _safe_exception_code(exc: Exception) -> str:
    response = getattr(exc, "response", None)
    if isinstance(response, Mapping):
        error = response.get("Error")
        if isinstance(error, Mapping):
            code = error.get("Code")
            if isinstance(code, str) and code.strip():
                return code.strip()
    return type(exc).__name__


def _deny_notify(
    *, resource_id: str, reason_code: str, error: str | None = None
) -> NotifyDecision:
    return NotifyDecision(
        decision=DENY,
        action=ACTION_NOTIFY_PICKUP_CONTACT,
        resource_id=resource_id,
        reason_code=reason_code,
        policy_id=None,
        error=error,
    )


def evaluate_notify_policy(deps: VoiceDependencies, req: VoiceRequest) -> NotifyDecision:
    resource_id = req.flight

    if not _valid_text(resource_id, max_length=256):
        return _deny_notify(
            resource_id="",
            reason_code=REASON_INVALID_INPUT,
            error="flight resource id is malformed",
        )
    if type(req.family_alert_consent) is not bool:
        return _deny_notify(
            resource_id=resource_id,
            reason_code=REASON_INVALID_INPUT,
            error="family_alert_consent must be a boolean",
        )
    if not _is_long(req.local_hour_ist) or not 0 <= req.local_hour_ist <= 23:
        return _deny_notify(
            resource_id=resource_id,
            reason_code=REASON_INVALID_INPUT,
            error="local_hour_ist must be an integer between 0 and 23",
        )
    if not _is_long(req.projected_delay_min) or req.projected_delay_min < 0:
        return _deny_notify(
            resource_id=resource_id,
            reason_code=REASON_INVALID_INPUT,
            error="projected_delay_min must be a non-negative integer",
        )

    settings = deps.settings
    if not settings.policy_store_id:
        return _deny_notify(
            resource_id=resource_id,
            reason_code=REASON_POLICY_STORE_NOT_CONFIGURED,
            error="POLICY_STORE_ID is not configured",
        )
    if deps.avp is None:
        return _deny_notify(
            resource_id=resource_id,
            reason_code=REASON_POLICY_ENGINE_ERROR,
            error="Verified Permissions client is not configured",
        )

    principal = {"entityType": "ClearTail::Agent", "entityId": "cleartail-copilot"}
    request = {
        "policyStoreId": settings.policy_store_id,
        "principal": principal,
        "action": {
            "actionType": "ClearTail::Action",
            "actionId": ACTION_NOTIFY_PICKUP_CONTACT,
        },
        "resource": {
            "entityType": "ClearTail::FlightOption",
            "entityId": resource_id,
        },
        "context": {
            "contextMap": {
                "family_alert_consent": {"boolean": req.family_alert_consent},
                "local_hour_ist": {"long": req.local_hour_ist},
                "projected_delay_min": {"long": req.projected_delay_min},
            }
        },
        "entities": {
            "entityList": [{"identifier": principal, "attributes": {}}]
        },
    }

    try:
        response = deps.avp.is_authorized(**request)
    except Exception as exc:
        return _deny_notify(
            resource_id=resource_id,
            reason_code=REASON_POLICY_ENGINE_ERROR,
            error=f"Verified Permissions call failed: {_safe_exception_code(exc)}",
        )

    return _notify_decision_from_response(response, settings, resource_id)


def _notify_decision_from_response(
    response: Any, settings: VoiceSettings, resource_id: str
) -> NotifyDecision:
    def invalid(error: str) -> NotifyDecision:
        return _deny_notify(
            resource_id=resource_id,
            reason_code=REASON_POLICY_ENGINE_RESPONSE_INVALID,
            error=error,
        )

    if not isinstance(response, Mapping):
        return invalid("Verified Permissions response was not an object")
    errors = response.get("errors", [])
    if errors is None:
        errors = []
    if not isinstance(errors, list):
        return invalid("Verified Permissions response had malformed errors")
    if errors:
        return invalid("Verified Permissions returned policy evaluation errors")

    decision = response.get("decision")
    if decision not in (ALLOW, DENY):
        return invalid("Verified Permissions response had an unknown decision")

    determining = response.get("determiningPolicies", [])
    if determining is None:
        determining = []
    if not isinstance(determining, list):
        return invalid("Verified Permissions response had malformed determiningPolicies")

    raw_ids: list[str] = []
    for item in determining:
        if not isinstance(item, Mapping):
            return invalid("Verified Permissions determining policy was malformed")
        policy_id = item.get("policyId")
        if type(policy_id) is not str or not policy_id.strip():
            return invalid("Verified Permissions determining policy had no policyId")
        raw_ids.append(policy_id.strip())

    if decision == ALLOW and not raw_ids:
        return invalid("Verified Permissions ALLOW had no determining permit")

    mapped = sorted(
        {settings.policy_id_map.get(raw_id, raw_id) for raw_id in raw_ids}
    )
    if decision == DENY and not mapped:
        return _deny_notify(resource_id=resource_id, reason_code=REASON_DEFAULT_DENY)

    policy_id = mapped[0] if mapped else None
    return NotifyDecision(
        decision=decision,
        action=ACTION_NOTIFY_PICKUP_CONTACT,
        resource_id=resource_id,
        reason_code=policy_id or REASON_DEFAULT_DENY,
        policy_id=policy_id,
    )


# ---------------------------------------------------------------------------
# Audit write (same DynamoDB schema as cascade_api/audit.py)
# ---------------------------------------------------------------------------


def _normalize_hold_id(hold_id: str | None) -> str:
    if hold_id is None:
        return DEFAULT_HOLD_ID
    if type(hold_id) is not str:
        raise ValueError("hold_id must be a string or None")
    if not hold_id.strip():
        return DEFAULT_HOLD_ID
    if not _valid_text(hold_id, max_length=_MAX_HOLD_ID_LENGTH):
        raise ValueError("hold_id is malformed")
    return hold_id


def _normalize_resource(resource: Any) -> str:
    if _valid_text(resource, max_length=_MAX_RESOURCE_LENGTH):
        return resource
    return INVALID_RESOURCE_LABEL


def write_notify_audit(
    deps: VoiceDependencies,
    req: VoiceRequest,
    raw_decision: NotifyDecision,
) -> tuple[NotifyDecision, bool, str | None]:
    """Persist the ALLOW/DENY row; downgrade ALLOW to DENY on audit failure."""

    try:
        hold_id = _normalize_hold_id(req.hold_id)
        resource = _normalize_resource(raw_decision.resource_id)
        action = raw_decision.action
        reason = raw_decision.reason_code
        policy_id = raw_decision.policy_id or "none"
        engine = ENGINE_VERIFIED_PERMISSIONS
        for name, value, limit in (
            ("action", action, _MAX_FIELD_LENGTH),
            ("resource", resource, _MAX_RESOURCE_LENGTH),
            ("reason", reason, _MAX_FIELD_LENGTH),
            ("policy_id", policy_id, _MAX_FIELD_LENGTH),
            ("engine", engine, _MAX_FIELD_LENGTH),
        ):
            if not _valid_text(value, max_length=limit):
                raise ValueError(f"{name} is malformed")
        if deps.table is None:
            raise RuntimeError("Audit table is not configured")

        now = deps.now_fn()
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        now = now.astimezone(timezone.utc)
        timestamp = now.isoformat()
        ttl = int(now.timestamp()) + deps.settings.audit_ttl_days * 86400
        item = {
            "PK": f"AUDIT#{hold_id}",
            "SK": f"TS#{timestamp}",
            "GSI1PK": "AUDIT#GLOBAL",
            "GSI1SK": f"TS#{timestamp}",
            "hold_id": hold_id,
            "action": action,
            "resource": resource,
            "decision": raw_decision.decision,
            "policy_id": policy_id,
            "engine": engine,
            "reason": reason,
            "created_at": timestamp,
            "ttl": ttl,
        }
        deps.table.put_item(Item=item)
    except Exception as exc:
        error = f"Audit write failed: {type(exc).__name__}"
        logger.error("Notify audit write failed: %s", type(exc).__name__)
        if raw_decision.decision == ALLOW:
            denied = NotifyDecision(
                decision=DENY,
                action=ACTION_NOTIFY_PICKUP_CONTACT,
                resource_id=raw_decision.resource_id,
                reason_code=REASON_AUDIT_WRITE_FAILED,
                policy_id=None,
                error=error,
            )
            return denied, False, error
        return raw_decision, False, error
    return raw_decision, True, None


# ---------------------------------------------------------------------------
# Voice synthesis + S3 hash cache
# ---------------------------------------------------------------------------


def compute_sha256(lang: str, text: str) -> str:
    return hashlib.sha256(f"{lang}\n{text}".encode("utf-8")).hexdigest()


def _s3_key(lang: str, sha256: str) -> str:
    return f"alerts/{lang}/{sha256}.mp3"


def _presign(deps: VoiceDependencies, bucket: str, key: str) -> str | None:
    if deps.s3 is None:
        return None
    try:
        url = deps.s3.generate_presigned_url(
            "get_object",
            Params={"Bucket": bucket, "Key": key},
            ExpiresIn=deps.settings.url_expires_seconds,
        )
    except Exception:
        return None
    return url if type(url) is str and url else None


def _cached_object_exists(deps: VoiceDependencies, bucket: str, key: str) -> bool:
    if deps.s3 is None:
        return False
    try:
        deps.s3.head_object(Bucket=bucket, Key=key)
    except Exception:
        return False
    return True


def _audio_base(req: VoiceRequest, sha256: str) -> dict[str, Any]:
    return {
        "voice_id": VOICE_ID,
        "lang": req.lang,
        "sha256": sha256,
        "text": req.text,
        "audio_url": None,
        "cache_hit": False,
        "fallback_browser_tts": True,
    }


def handle_audio(
    req: VoiceRequest, deps: VoiceDependencies, sha256: str
) -> dict[str, Any]:
    base = _audio_base(req, sha256)
    bucket = deps.settings.audio_bucket
    if not bucket:
        base["voice_error"] = "AUDIO_BUCKET_NOT_CONFIGURED"
        return base
    if deps.s3 is None:
        base["voice_error"] = "STORAGE_NOT_CONFIGURED"
        return base

    s3_key = _s3_key(req.lang, sha256)
    cache_pk = f"VOICE#{sha256}"
    cache_sk = f"LANG#{req.lang}"

    # 1. Cache lookup: DynamoDB row + live S3 object check.
    if deps.table is not None:
        try:
            cached = deps.table.get_item(Key={"PK": cache_pk, "SK": cache_sk})
            item = cached.get("Item") if isinstance(cached, Mapping) else None
            if (
                isinstance(item, Mapping)
                and item.get("s3_key") == s3_key
                and item.get("voice_id") == VOICE_ID
                and _cached_object_exists(deps, bucket, s3_key)
            ):
                url = _presign(deps, bucket, s3_key)
                if url is not None:
                    base["audio_url"] = url
                    base["cache_hit"] = True
                    base["fallback_browser_tts"] = False
                    return base
                base["cache_hit"] = True
                base["voice_error"] = "PRESIGN_FAILED"
                return base
        except Exception:
            # Cache read failure is non-fatal: fall through to synthesis.
            pass

    # 2. Cache miss: synthesize with Polly Kajal Neural.
    if deps.polly is None:
        base["voice_error"] = "POLLY_NOT_CONFIGURED"
        return base
    try:
        polly_resp = deps.polly.synthesize_speech(
            Engine=POLLY_ENGINE,
            OutputFormat=POLLY_OUTPUT_FORMAT,
            VoiceId=VOICE_ID,
            LanguageCode=req.lang,
            Text=req.text,
        )
        stream = polly_resp.get("AudioStream") if isinstance(polly_resp, Mapping) else None
        audio_bytes = stream.read() if hasattr(stream, "read") else stream
        if isinstance(audio_bytes, bytearray):
            audio_bytes = bytes(audio_bytes)
        if (
            not isinstance(audio_bytes, bytes)
            or not audio_bytes
            or len(audio_bytes) > MAX_AUDIO_BYTES
        ):
            raise ValueError("empty or oversized audio stream")
    except Exception as exc:
        logger.error("Polly synthesis failed: %s", type(exc).__name__)
        base["voice_error"] = "VOICE_SYNTHESIS_FAILED"
        return base

    # 3. Store private S3 object.
    try:
        deps.s3.put_object(
            Bucket=bucket,
            Key=s3_key,
            Body=audio_bytes,
            ContentType="audio/mpeg",
            ServerSideEncryption="AES256",
        )
    except Exception as exc:
        logger.error("Audio S3 upload failed: %s", type(exc).__name__)
        base["voice_error"] = "AUDIO_STORAGE_FAILED"
        return base

    # 4. Write cache row (best effort; never blocks returning valid audio).
    if deps.table is not None:
        try:
            now = deps.now_fn()
            if now.tzinfo is None:
                now = now.replace(tzinfo=timezone.utc)
            now = now.astimezone(timezone.utc)
            ttl = int(now.timestamp()) + deps.settings.cache_ttl_days * 86400
            deps.table.put_item(
                Item={
                    "PK": cache_pk,
                    "SK": cache_sk,
                    "s3_key": s3_key,
                    "voice_id": VOICE_ID,
                    "text_preview": req.text[:120],
                    "lang": req.lang,
                    "sha256": sha256,
                    "created_at": now.isoformat(),
                    "ttl": ttl,
                }
            )
            base["cache_written"] = True
        except Exception as exc:
            logger.error("Voice cache write failed: %s", type(exc).__name__)
            base["cache_written"] = False

    # 5. Return a short-lived presigned URL.
    url = _presign(deps, bucket, s3_key)
    if url is None:
        base["voice_error"] = "PRESIGN_FAILED"
        return base
    base["audio_url"] = url
    base["fallback_browser_tts"] = False
    return base


# ---------------------------------------------------------------------------
# Consent/Cedar-gated family SNS alert
# ---------------------------------------------------------------------------


def publish_family_alert(req: VoiceRequest, deps: VoiceDependencies) -> dict[str, Any]:
    if not req.notify_family:
        return {"requested": False, "sent": False}

    raw_decision = evaluate_notify_policy(deps, req)
    final_decision, audit_written, audit_error = write_notify_audit(
        deps, req, raw_decision
    )

    result: dict[str, Any] = {
        "requested": True,
        "sent": False,
        "decision": final_decision.decision,
        "policy_id": final_decision.policy_id or final_decision.reason_code,
        "reason": final_decision.reason_code,
        "engine": ENGINE_VERIFIED_PERMISSIONS,
        "audit_written": audit_written,
    }
    if final_decision.error:
        result["error"] = final_decision.error
    if audit_error:
        result["audit_error"] = audit_error

    if final_decision.decision != ALLOW or not audit_written:
        return result

    topic_arn = deps.settings.alerts_topic_arn
    if not topic_arn:
        result["error"] = "ALERTS_TOPIC_NOT_CONFIGURED"
        return result
    if deps.sns is None:
        result["error"] = "SNS_NOT_CONFIGURED"
        return result

    subject = f"ClearTail pickup alert: {req.flight}"[:100]
    try:
        publish_resp = deps.sns.publish(
            TopicArn=topic_arn,
            Subject=subject,
            Message=req.text,
        )
    except Exception as exc:
        logger.error("Family SNS publish failed: %s", type(exc).__name__)
        result["error"] = "SNS_PUBLISH_FAILED"
        return result

    result["sent"] = True
    if isinstance(publish_resp, Mapping):
        message_id = publish_resp.get("MessageId")
        if type(message_id) is str and message_id:
            result["message_id"] = message_id
    return result


def handle_voice_request(body: dict[str, Any], deps: VoiceDependencies) -> dict[str, Any]:
    now = deps.now_fn()
    req = validate_voice_request(body, now=now)
    sha256 = compute_sha256(req.lang, req.text)
    audio_fields = handle_audio(req, deps, sha256)
    family_alert = publish_family_alert(req, deps)
    payload = {
        **audio_fields,
        "flight": req.flight,
        "family_alert": family_alert,
    }
    return _response(200, payload)


def handle_request(event: Any, deps: VoiceDependencies) -> dict[str, Any]:
    try:
        method, path, body = _parse_event(event)
        if path != "/v1/voice":
            raise HttpError(404, "not_found")
        if method != "POST":
            raise HttpError(405, "method_not_allowed")
        return handle_voice_request(body, deps)
    except HttpError as exc:
        return _response(exc.status, {"error": exc.message})
    except ValueError as exc:
        return _response(400, {"error": str(exc)})
    except Exception as exc:
        logger.error("Unhandled voice error: %s", type(exc).__name__)
        return _response(500, {"error": "internal_error"})


def handler(event: dict[str, Any], context: object) -> dict[str, Any]:
    del context
    try:
        deps = build_dependencies()
    except Exception as exc:
        logger.error("Voice service initialization failed: %s", type(exc).__name__)
        return _response(500, {"error": "service_initialization_failed"})
    return handle_request(event, deps)
