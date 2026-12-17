from __future__ import annotations

import base64
import copy
import hashlib
import importlib.util
import io
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable

import pytest

# Load polly_voice/handler.py under a unique module name so it does not collide
# with cascade_api/handler.py in the shared pytest session.
_HANDLER_PATH = Path(__file__).resolve().parents[1] / "handler.py"
_SPEC = importlib.util.spec_from_file_location("polly_voice_handler", _HANDLER_PATH)
assert _SPEC is not None and _SPEC.loader is not None
voice = importlib.util.module_from_spec(_SPEC)
sys.modules["polly_voice_handler"] = voice
_SPEC.loader.exec_module(voice)

FIXED_NOW = datetime(2026, 12, 17, 4, 0, 0, tzinfo=timezone.utc)
# 04:00 UTC == 09:30 IST
IST_HOUR = 9


def make_settings(**overrides: Any) -> Any:
    values: dict[str, Any] = {
        "policy_store_id": "store-test",
        "table_name": "table-test",
        "audio_bucket": "audio-bucket-test",
        "alerts_topic_arn": "arn:aws:sns:ap-southeast-2:111122223333:ClearTailAlerts",
        "region": "ap-southeast-2",
        "policy_id_map": {
            "raw-consented": "permit-consented-notify",
            "raw-unconsented": "forbid-unconsented-family-alert",
            "raw-quiet": "forbid-quiet-hours-alert",
        },
        "audit_ttl_days": 30,
        "cache_ttl_days": 30,
        "url_expires_seconds": 900,
    }
    values.update(overrides)
    return voice.VoiceSettings(**values)


class FakeTable:
    def __init__(
        self,
        *,
        put_error: Exception | None = None,
        get_error: Exception | None = None,
    ) -> None:
        self.items: dict[tuple[str, str], dict[str, Any]] = {}
        self.put_calls: list[dict[str, Any]] = []
        self.get_calls: list[dict[str, Any]] = []
        self.put_error = put_error
        self.get_error = get_error

    def get_item(self, *, Key: dict[str, Any]) -> dict[str, Any]:
        self.get_calls.append(copy.deepcopy(Key))
        if self.get_error is not None:
            raise self.get_error
        item = self.items.get((Key["PK"], Key["SK"]))
        return {"Item": copy.deepcopy(item)} if item is not None else {}

    def put_item(self, *, Item: dict[str, Any]) -> dict[str, Any]:
        self.put_calls.append(copy.deepcopy(Item))
        if self.put_error is not None:
            raise self.put_error
        self.items[(Item["PK"], Item["SK"])] = copy.deepcopy(Item)
        return {"ResponseMetadata": {"HTTPStatusCode": 200}}

    def audit_puts(self) -> list[dict[str, Any]]:
        return [
            item
            for item in self.put_calls
            if str(item.get("PK", "")).startswith("AUDIT#")
        ]

    def cache_puts(self) -> list[dict[str, Any]]:
        return [
            item
            for item in self.put_calls
            if str(item.get("PK", "")).startswith("VOICE#")
        ]


class FakeS3:
    def __init__(
        self,
        *,
        existing_objects: set[tuple[str, str]] | None = None,
        put_error: Exception | None = None,
        presign_error: Exception | None = None,
        head_error: Exception | None = None,
    ) -> None:
        self.objects: dict[tuple[str, str], bytes] = {}
        for bucket, key in existing_objects or set():
            self.objects[(bucket, key)] = b"cached-mp3"
        self.put_error = put_error
        self.presign_error = presign_error
        self.head_error = head_error
        self.put_calls: list[dict[str, Any]] = []
        self.presign_calls: list[dict[str, Any]] = []
        self.head_calls: list[dict[str, Any]] = []

    def put_object(self, **kwargs: Any) -> dict[str, Any]:
        self.put_calls.append(copy.deepcopy(kwargs))
        if self.put_error is not None:
            raise self.put_error
        self.objects[(kwargs["Bucket"], kwargs["Key"])] = kwargs["Body"]
        return {"ETag": '"etag"'}

    def generate_presigned_url(
        self, operation: str, *, Params: dict[str, Any], ExpiresIn: int
    ) -> str:
        self.presign_calls.append(
            {"operation": operation, "params": dict(Params), "expires_in": ExpiresIn}
        )
        if self.presign_error is not None:
            raise self.presign_error
        return (
            f"https://{Params['Bucket']}.s3.ap-southeast-2.amazonaws.com/"
            f"{Params['Key']}?X-Amz-Expires={ExpiresIn}&X-Amz-Signature=fake"
        )

    def head_object(self, **kwargs: Any) -> dict[str, Any]:
        self.head_calls.append(copy.deepcopy(kwargs))
        if self.head_error is not None:
            raise self.head_error
        if (kwargs["Bucket"], kwargs["Key"]) not in self.objects:
            raise LookupError("404 NoSuchKey")
        return {"ContentLength": len(self.objects[(kwargs["Bucket"], kwargs["Key"])])}


class FakePolly:
    def __init__(
        self,
        *,
        audio: bytes | bytearray = b"ID3-fake-mp3-bytes",
        error: Exception | None = None,
    ) -> None:
        self.audio = audio
        self.error = error
        self.calls: list[dict[str, Any]] = []

    def synthesize_speech(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(copy.deepcopy(kwargs))
        if self.error is not None:
            raise self.error
        return {"AudioStream": io.BytesIO(bytes(self.audio))}


class FakeSNS:
    def __init__(
        self,
        *,
        error: Exception | None = None,
        message_id: str = "msg-123",
    ) -> None:
        self.error = error
        self.message_id = message_id
        self.publish_calls: list[dict[str, Any]] = []

    def publish(self, **kwargs: Any) -> dict[str, Any]:
        self.publish_calls.append(copy.deepcopy(kwargs))
        if self.error is not None:
            raise self.error
        return {"MessageId": self.message_id}


def _unwrap(value: Any) -> Any:
    if isinstance(value, dict):
        for key in ("long", "boolean", "string"):
            if key in value:
                return value[key]
    return value


def notify_simulator(request: dict[str, Any]) -> dict[str, Any]:
    action = request["action"]["actionId"]
    if action != "notify_pickup_contact":
        return {"decision": "DENY", "determiningPolicies": [], "errors": []}
    context_raw = request.get("context", {}).get("contextMap", {})
    context = {key: _unwrap(value) for key, value in context_raw.items()}
    consent = context.get("family_alert_consent")
    hour = context.get("local_hour_ist")
    delay = context.get("projected_delay_min")
    if consent is not True:
        return {
            "decision": "DENY",
            "determiningPolicies": [{"policyId": "raw-unconsented"}],
            "errors": [],
        }
    if (
        isinstance(hour, int)
        and not isinstance(hour, bool)
        and hour < 7
        and isinstance(delay, int)
        and not isinstance(delay, bool)
        and delay <= 120
    ):
        return {
            "decision": "DENY",
            "determiningPolicies": [{"policyId": "raw-quiet"}],
            "errors": [],
        }
    return {
        "decision": "ALLOW",
        "determiningPolicies": [{"policyId": "raw-consented"}],
        "errors": [],
    }


_UNSET = object()


class FakeAVP:
    def __init__(
        self,
        handler: Callable[[dict[str, Any]], Any] | None = None,
        *,
        response: Any = _UNSET,
        error: Exception | None = None,
    ) -> None:
        self.handler = handler or notify_simulator
        self.response = response
        self.error = error
        self.calls: list[dict[str, Any]] = []

    def is_authorized(self, **kwargs: Any) -> Any:
        self.calls.append(copy.deepcopy(kwargs))
        if self.error is not None:
            raise self.error
        if self.response is not _UNSET:
            return copy.deepcopy(self.response)
        return copy.deepcopy(self.handler(kwargs))


def make_deps(
    *,
    table: FakeTable | None = None,
    s3: FakeS3 | None = None,
    polly: FakePolly | None = None,
    sns: FakeSNS | None = None,
    avp: FakeAVP | None = None,
    **setting_overrides: Any,
) -> Any:
    return voice.VoiceDependencies(
        settings=make_settings(**setting_overrides),
        table=table if table is not None else FakeTable(),
        s3=s3 if s3 is not None else FakeS3(),
        polly=polly if polly is not None else FakePolly(),
        sns=sns if sns is not None else FakeSNS(),
        avp=avp if avp is not None else FakeAVP(),
        now_fn=lambda: FIXED_NOW,
    )


def voice_event(
    body: dict[str, Any] | None = None,
    *,
    method: str = "POST",
    path: str = "/v1/voice",
    raw_body: str | None = None,
    base64_encode: bool = False,
) -> dict[str, Any]:
    event: dict[str, Any] = {
        "rawPath": path,
        "requestContext": {"http": {"method": method}},
    }
    if body is not None:
        raw_body = json.dumps(body)
    if raw_body is not None:
        if base64_encode:
            event["body"] = base64.b64encode(raw_body.encode("utf-8")).decode("ascii")
            event["isBase64Encoded"] = True
        else:
            event["body"] = raw_body
    return event


def _body(response: dict[str, Any]) -> dict[str, Any]:
    return json.loads(response["body"])


# ---------------------------------------------------------------------------
# SHA-256 + request validation
# ---------------------------------------------------------------------------


def test_compute_sha256_matches_lang_newline_text_contract() -> None:
    expected = hashlib.sha256("hi-IN\nकोहरा अलर्ट".encode("utf-8")).hexdigest()
    digest = voice.compute_sha256("hi-IN", "कोहरा अलर्ट")
    assert digest == expected
    assert len(digest) == 64
    other_lang = voice.compute_sha256("en-IN", "कोहरा अलर्ट")
    assert other_lang != digest


def test_validate_voice_request_defaults_safely() -> None:
    req = voice.validate_voice_request({"text": "  Hello  "}, now=FIXED_NOW)

    assert req.text == "Hello"
    assert req.lang == "en-IN"
    assert req.flight == "VOICE-ALERT"
    assert req.notify_family is False
    assert req.family_alert_consent is False
    assert req.local_hour_ist == IST_HOUR
    assert req.projected_delay_min == 0
    assert req.hold_id is None


def test_validate_voice_request_uses_explicit_consent_hour_and_flight() -> None:
    req = voice.validate_voice_request(
        {
            "text": "Flight 6E-214 delayed",
            "lang": "hi-IN",
            "flight": " 6e-214 ",
            "notify_family": True,
            "family_alert_consent": True,
            "local_hour_ist": 11,
            "projected_delay_min": 135,
            "hold_id": "hold-1",
        },
        now=FIXED_NOW,
    )
    assert req.lang == "hi-IN"
    assert req.flight == "6E-214"
    assert req.notify_family is True
    assert req.family_alert_consent is True
    assert req.local_hour_ist == 11
    assert req.projected_delay_min == 135
    assert req.hold_id == "hold-1"


def test_validate_voice_request_consent_defaults_to_notify_family_when_omitted() -> None:
    req = voice.validate_voice_request(
        {"text": "Hello", "notify_family": True}, now=FIXED_NOW
    )
    assert req.family_alert_consent is True


def test_ist_hour_conversion() -> None:
    # 00:30 UTC == 06:00 IST; 19:00 UTC == 00:30 IST next day.
    assert voice._ist_hour(datetime(2026, 12, 17, 0, 30, tzinfo=timezone.utc)) == 6
    assert voice._ist_hour(datetime(2026, 12, 17, 19, 0, tzinfo=timezone.utc)) == 0
    assert voice._ist_hour(datetime(2026, 12, 17, 0, 30)) == 6


@pytest.mark.parametrize(
    "payload",
    [
        None,
        [],
        "text",
        {},
        {"text": ""},
        {"text": "   "},
        {"text": 123},
        {"text": "x" * 2801},
        {"text": "bad\x00text"},
        {"text": "ok", "lang": "en-US"},
        {"text": "ok", "lang": 1},
        {"text": "ok", "flight": "bad\x01flight"},
        {"text": "ok", "flight": ""},
        {"text": "ok", "flight": 7},
        {"text": "ok", "notify_family": "yes"},
        {"text": "ok", "notify_family": 1},
        {"text": "ok", "family_alert_consent": "true"},
        {"text": "ok", "local_hour_ist": 24},
        {"text": "ok", "local_hour_ist": -1},
        {"text": "ok", "local_hour_ist": True},
        {"text": "ok", "local_hour_ist": "9"},
        {"text": "ok", "projected_delay_min": -5},
        {"text": "ok", "projected_delay_min": False},
        {"text": "ok", "hold_id": 9},
    ],
)
def test_validate_voice_request_rejects_invalid(payload: Any) -> None:
    with pytest.raises(ValueError):
        voice.validate_voice_request(payload, now=FIXED_NOW)


# ---------------------------------------------------------------------------
# Voice synthesis + S3/DynamoDB cache
# ---------------------------------------------------------------------------


def test_cache_miss_synthesizes_kajal_neural_stores_s3_and_cache_row() -> None:
    table = FakeTable()
    s3 = FakeS3()
    polly = FakePolly()
    sns = FakeSNS()
    deps = make_deps(table=table, s3=s3, polly=polly, sns=sns)

    response = voice.handle_voice_request(
        {"text": "Flight 6E-214 is delayed", "lang": "en-IN", "flight": "6E-214"},
        deps,
    )

    assert response["statusCode"] == 200
    body = _body(response)
    digest = hashlib.sha256("en-IN\nFlight 6E-214 is delayed".encode()).hexdigest()
    key = f"alerts/en-IN/{digest}.mp3"
    assert body["voice_id"] == "Kajal"
    assert body["lang"] == "en-IN"
    assert body["sha256"] == digest
    assert body["cache_hit"] is False
    assert body["fallback_browser_tts"] is False
    assert body["audio_url"].startswith("https://audio-bucket-test.s3.ap-southeast-2.amazonaws.com/")
    assert key in body["audio_url"]
    assert body["flight"] == "6E-214"
    assert body["text"] == "Flight 6E-214 is delayed"
    assert "stub_ok" not in response["body"]

    assert len(polly.calls) == 1
    assert polly.calls[0] == {
        "Engine": "neural",
        "OutputFormat": "mp3",
        "VoiceId": "Kajal",
        "LanguageCode": "en-IN",
        "Text": "Flight 6E-214 is delayed",
    }
    assert len(s3.put_calls) == 1
    put = s3.put_calls[0]
    assert put["Bucket"] == "audio-bucket-test"
    assert put["Key"] == key
    assert put["Body"] == b"ID3-fake-mp3-bytes"
    assert put["ContentType"] == "audio/mpeg"
    assert put["ServerSideEncryption"] == "AES256"

    cache_rows = table.cache_puts()
    assert len(cache_rows) == 1
    row = cache_rows[0]
    assert row["PK"] == f"VOICE#{digest}"
    assert row["SK"] == "LANG#en-IN"
    assert row["s3_key"] == key
    assert row["voice_id"] == "Kajal"
    assert row["text_preview"] == "Flight 6E-214 is delayed"
    assert row["lang"] == "en-IN"
    assert row["sha256"] == digest
    assert row["created_at"] == "2026-12-17T04:00:00+00:00"
    assert row["ttl"] == int(FIXED_NOW.timestamp()) + 30 * 86400

    assert s3.presign_calls == [
        {
            "operation": "get_object",
            "params": {"Bucket": "audio-bucket-test", "Key": key},
            "expires_in": 900,
        }
    ]
    # No family alert requested -> no SNS, no Cedar decision, no audit row.
    assert body["family_alert"] == {"requested": False, "sent": False}
    assert sns.publish_calls == []
    assert table.audit_puts() == []


def test_cache_hit_skips_polly_and_s3_upload() -> None:
    table = FakeTable()
    s3 = FakeS3()
    polly = FakePolly()
    deps = make_deps(table=table, s3=s3, polly=polly)
    text = "कोहरा चेतावनी"
    lang = "hi-IN"
    digest = hashlib.sha256(f"{lang}\n{text}".encode()).hexdigest()
    key = f"alerts/{lang}/{digest}.mp3"
    user = voice.validate_voice_request(
        {"text": text, "lang": lang}, now=FIXED_NOW
    )
    # Prime cache with a private S3 object + matching DynamoDB row.
    s3.objects[("audio-bucket-test", key)] = b"existing-mp3"
    table.items[(f"VOICE#{digest}", f"LANG#{lang}")] = {
        "PK": f"VOICE#{digest}",
        "SK": f"LANG#{lang}",
        "s3_key": key,
        "voice_id": "Kajal",
        "text_preview": text,
        "lang": lang,
    }

    result = voice.handle_audio(user, deps, digest)

    assert result["cache_hit"] is True
    assert result["fallback_browser_tts"] is False
    assert result["audio_url"] and key in result["audio_url"]
    assert polly.calls == []
    assert s3.put_calls == []
    assert s3.head_calls == [{"Bucket": "audio-bucket-test", "Key": key}]
    assert table.cache_puts() == []


def test_stale_cache_row_with_missing_s3_object_resynthesizes() -> None:
    table = FakeTable()
    s3 = FakeS3()
    polly = FakePolly()
    deps = make_deps(table=table, s3=s3, polly=polly)
    digest = hashlib.sha256("en-IN\nHello".encode()).hexdigest()
    key = f"alerts/en-IN/{digest}.mp3"
    table.items[(f"VOICE#{digest}", "LANG#en-IN")] = {
        "PK": f"VOICE#{digest}",
        "SK": "LANG#en-IN",
        "s3_key": key,
        "voice_id": "Kajal",
    }

    result = voice.handle_audio(
        voice.validate_voice_request({"text": "Hello"}, now=FIXED_NOW),
        deps,
        digest,
    )

    assert result["cache_hit"] is False
    assert len(polly.calls) == 1
    assert len(s3.put_calls) == 1


def test_cache_read_failure_is_non_fatal_and_synthesizes() -> None:
    table = FakeTable(get_error=RuntimeError("ddb read failed"))
    polly = FakePolly()
    deps = make_deps(table=table, polly=polly)
    digest = hashlib.sha256("en-IN\nHello".encode()).hexdigest()

    result = voice.handle_audio(
        voice.validate_voice_request({"text": "Hello"}, now=FIXED_NOW),
        deps,
        digest,
    )

    assert result["cache_hit"] is False
    assert result["fallback_browser_tts"] is False
    assert result["audio_url"]
    assert len(polly.calls) == 1


def test_polly_failure_returns_explicit_browser_fallback_no_false_delivery() -> None:
    s3 = FakeS3()
    polly = FakePolly(error=RuntimeError("polly throttled"))
    deps = make_deps(s3=s3, polly=polly)

    response = voice.handle_voice_request({"text": "Hello"}, deps)

    assert response["statusCode"] == 200
    body = _body(response)
    assert body["audio_url"] is None
    assert body["fallback_browser_tts"] is True
    assert body["cache_hit"] is False
    assert body["voice_error"] == "VOICE_SYNTHESIS_FAILED"
    assert s3.put_calls == []
    assert body["voice_id"] == "Kajal"


def test_empty_polly_stream_is_rejected() -> None:
    polly = FakePolly(audio=b"")
    deps = make_deps(polly=polly)
    response = voice.handle_voice_request({"text": "Hello"}, deps)
    body = _body(response)
    assert body["audio_url"] is None
    assert body["fallback_browser_tts"] is True
    assert body["voice_error"] == "VOICE_SYNTHESIS_FAILED"


def test_s3_upload_failure_returns_browser_fallback() -> None:
    s3 = FakeS3(put_error=RuntimeError("s3 denied"))
    deps = make_deps(s3=s3)
    response = voice.handle_voice_request({"text": "Hello"}, deps)
    body = _body(response)
    assert body["audio_url"] is None
    assert body["fallback_browser_tts"] is True
    assert body["voice_error"] == "AUDIO_STORAGE_FAILED"


def test_presign_failure_returns_browser_fallback() -> None:
    s3 = FakeS3(presign_error=RuntimeError("presign failed"))
    deps = make_deps(s3=s3)
    response = voice.handle_voice_request({"text": "Hello"}, deps)
    body = _body(response)
    assert body["audio_url"] is None
    assert body["fallback_browser_tts"] is True
    assert body["voice_error"] == "PRESIGN_FAILED"


def test_missing_audio_bucket_or_polly_configured_returns_fallback() -> None:
    deps = make_deps(audio_bucket="")
    body = _body(voice.handle_voice_request({"text": "Hello"}, deps))
    assert body["audio_url"] is None
    assert body["fallback_browser_tts"] is True
    assert body["voice_error"] == "AUDIO_BUCKET_NOT_CONFIGURED"

    deps2 = make_deps()
    deps2.polly = None
    body2 = _body(voice.handle_voice_request({"text": "Hello"}, deps2))
    assert body2["audio_url"] is None
    assert body2["fallback_browser_tts"] is True
    assert body2["voice_error"] == "POLLY_NOT_CONFIGURED"


def test_cache_write_failure_still_returns_valid_audio() -> None:
    class CacheWriteFailTable(FakeTable):
        def put_item(self, *, Item: dict[str, Any]) -> dict[str, Any]:
            self.put_calls.append(copy.deepcopy(Item))
            if str(Item.get("PK", "")).startswith("VOICE#"):
                raise RuntimeError("cache write failed")
            return {"ResponseMetadata": {"HTTPStatusCode": 200}}

    table = CacheWriteFailTable()
    deps = make_deps(table=table)
    body = _body(voice.handle_voice_request({"text": "Hello"}, deps))
    assert body["audio_url"]
    assert body["fallback_browser_tts"] is False
    assert body["cache_written"] is False


# ---------------------------------------------------------------------------
# Consent / Cedar-gated family SNS alerts
# ---------------------------------------------------------------------------


def test_family_alert_not_requested_skips_policy_and_sns() -> None:
    table = FakeTable()
    avp = FakeAVP()
    sns = FakeSNS()
    deps = make_deps(table=table, avp=avp, sns=sns)

    response = voice.handle_voice_request(
        {"text": "Hello", "flight": "6E-214"}, deps
    )

    body = _body(response)
    assert body["family_alert"] == {"requested": False, "sent": False}
    assert avp.calls == []
    assert sns.publish_calls == []
    assert table.audit_puts() == []


def test_family_alert_allowed_publishes_sns_and_audits() -> None:
    table = FakeTable()
    avp = FakeAVP()
    sns = FakeSNS(message_id="sns-msg-1")
    deps = make_deps(table=table, avp=avp, sns=sns)

    response = voice.handle_voice_request(
        {
            "text": "6E-214 is delayed by 135 minutes",
            "lang": "en-IN",
            "flight": "6E-214",
            "notify_family": True,
            "local_hour_ist": 10,
            "projected_delay_min": 135,
            "hold_id": "hold-9",
        },
        deps,
    )

    body = _body(response)
    alert = body["family_alert"]
    assert alert["requested"] is True
    assert alert["sent"] is True
    assert alert["decision"] == "ALLOW"
    assert alert["policy_id"] == "permit-consented-notify"
    assert alert["reason"] == "permit-consented-notify"
    assert alert["engine"] == "AMAZON_VERIFIED_PERMISSIONS"
    assert alert["audit_written"] is True
    assert alert["message_id"] == "sns-msg-1"
    assert "error" not in alert

    assert len(avp.calls) == 1
    call = avp.calls[0]
    assert call["policyStoreId"] == "store-test"
    assert call["action"] == {
        "actionType": "ClearTail::Action",
        "actionId": "notify_pickup_contact",
    }
    assert call["principal"] == {
        "entityType": "ClearTail::Agent",
        "entityId": "cleartail-copilot",
    }
    assert call["resource"] == {
        "entityType": "ClearTail::FlightOption",
        "entityId": "6E-214",
    }
    assert call["context"]["contextMap"] == {
        "family_alert_consent": {"boolean": True},
        "local_hour_ist": {"long": 10},
        "projected_delay_min": {"long": 135},
    }

    assert sns.publish_calls == [
        {
            "TopicArn": "arn:aws:sns:ap-southeast-2:111122223333:ClearTailAlerts",
            "Subject": "ClearTail pickup alert: 6E-214",
            "Message": "6E-214 is delayed by 135 minutes",
        }
    ]
    rows = table.audit_puts()
    assert len(rows) == 1
    row = rows[0]
    assert row["PK"] == "AUDIT#hold-9"
    assert row["SK"].startswith("TS#2026-12-17T04:00:00")
    assert row["GSI1PK"] == "AUDIT#GLOBAL"
    assert row["GSI1SK"] == row["SK"]
    assert row["hold_id"] == "hold-9"
    assert row["action"] == "notify_pickup_contact"
    assert row["resource"] == "6E-214"
    assert row["decision"] == "ALLOW"
    assert row["policy_id"] == "permit-consented-notify"
    assert row["engine"] == "AMAZON_VERIFIED_PERMISSIONS"
    assert row["reason"] == "permit-consented-notify"
    assert row["ttl"] == int(FIXED_NOW.timestamp()) + 30 * 86400


def test_family_alert_without_consent_is_denied_audited_and_not_published() -> None:
    table = FakeTable()
    sns = FakeSNS()
    deps = make_deps(table=table, sns=sns)

    response = voice.handle_voice_request(
        {
            "text": "Flight delayed",
            "flight": "6E-214",
            "notify_family": True,
            "family_alert_consent": False,
            "local_hour_ist": 10,
            "projected_delay_min": 135,
        },
        deps,
    )

    alert = _body(response)["family_alert"]
    assert alert["decision"] == "DENY"
    assert alert["sent"] is False
    assert alert["policy_id"] == "forbid-unconsented-family-alert"
    assert alert["reason"] == "forbid-unconsented-family-alert"
    assert alert["audit_written"] is True
    assert sns.publish_calls == []
    rows = table.audit_puts()
    assert len(rows) == 1
    assert rows[0]["PK"] == "AUDIT#NO_HOLD"
    assert rows[0]["decision"] == "DENY"
    assert rows[0]["policy_id"] == "forbid-unconsented-family-alert"


def test_family_alert_blocked_in_quiet_hours_unless_delay_exempt() -> None:
    # 03:00 IST and short delay -> forbid-quiet-hours-alert.
    table = FakeTable()
    sns = FakeSNS()
    deps = make_deps(table=table, sns=sns)
    body = _body(
        voice.handle_voice_request(
            {
                "text": "Delayed",
                "flight": "6E-214",
                "notify_family": True,
                "family_alert_consent": True,
                "local_hour_ist": 3,
                "projected_delay_min": 30,
            },
            deps,
        )
    )
    alert = body["family_alert"]
    assert alert["decision"] == "DENY"
    assert alert["reason"] == "forbid-quiet-hours-alert"
    assert alert["sent"] is False
    assert sns.publish_calls == []
    assert table.audit_puts()[0]["reason"] == "forbid-quiet-hours-alert"

    # Same quiet hour but delay 130 > 120 min exemption -> ALLOW + SNS.
    table2 = FakeTable()
    sns2 = FakeSNS()
    deps2 = make_deps(table=table2, sns=sns2)
    body2 = _body(
        voice.handle_voice_request(
            {
                "text": "Major delay",
                "flight": "6E-214",
                "notify_family": True,
                "family_alert_consent": True,
                "local_hour_ist": 3,
                "projected_delay_min": 130,
            },
            deps2,
        )
    )
    assert body2["family_alert"]["decision"] == "ALLOW"
    assert body2["family_alert"]["sent"] is True
    assert len(sns2.publish_calls) == 1


def test_default_local_hour_from_now_blocks_quiet_hour_alert() -> None:
    # 00:30 UTC == 06:00 IST, before the 07:00 quiet-hours end.
    table = FakeTable()
    sns = FakeSNS()
    deps = make_deps(table=table, sns=sns)
    deps.now_fn = lambda: datetime(2026, 12, 17, 0, 30, tzinfo=timezone.utc)

    body = _body(
        voice.handle_voice_request(
            {
                "text": "Delayed",
                "flight": "6E-214",
                "notify_family": True,
                "family_alert_consent": True,
                "projected_delay_min": 20,
            },
            deps,
        )
    )
    assert body["family_alert"]["decision"] == "DENY"
    assert body["family_alert"]["reason"] == "forbid-quiet-hours-alert"
    assert sns.publish_calls == []


def test_policy_store_missing_denies_family_alert_and_audits() -> None:
    table = FakeTable()
    avp = FakeAVP()
    sns = FakeSNS()
    deps = make_deps(table=table, avp=avp, sns=sns, policy_store_id="")

    body = _body(
        voice.handle_voice_request(
            {
                "text": "Alert",
                "flight": "6E-214",
                "notify_family": True,
                "family_alert_consent": True,
                "local_hour_ist": 10,
                "projected_delay_min": 200,
            },
            deps,
        )
    )
    alert = body["family_alert"]
    assert alert["decision"] == "DENY"
    assert alert["reason"] == "POLICY_STORE_NOT_CONFIGURED"
    assert alert["audit_written"] is True
    assert avp.calls == []
    assert sns.publish_calls == []
    assert table.audit_puts()[0]["reason"] == "POLICY_STORE_NOT_CONFIGURED"
    assert table.audit_puts()[0]["policy_id"] == "none"


def test_missing_avp_client_denies_family_alert_fail_closed() -> None:
    table = FakeTable()
    sns = FakeSNS()
    deps = make_deps(table=table, sns=sns)
    deps.avp = None

    body = _body(
        voice.handle_voice_request(
            {
                "text": "Alert",
                "flight": "6E-214",
                "notify_family": True,
                "family_alert_consent": True,
                "local_hour_ist": 10,
                "projected_delay_min": 200,
            },
            deps,
        )
    )
    assert body["family_alert"]["decision"] == "DENY"
    assert body["family_alert"]["reason"] == "POLICY_ENGINE_ERROR"
    assert body["family_alert"]["audit_written"] is True
    assert sns.publish_calls == []
    assert table.audit_puts()[0]["reason"] == "POLICY_ENGINE_ERROR"


def test_avp_exception_denies_fail_closed_and_hides_secret_detail() -> None:
    table = FakeTable()
    secret_error = RuntimeError("internal-secret-detail")
    secret_error.response = {"Error": {"Code": "AccessDeniedException"}}  # type: ignore[attr-defined]
    avp = FakeAVP(error=secret_error)
    sns = FakeSNS()
    deps = make_deps(table=table, avp=avp, sns=sns)

    body = _body(
        voice.handle_voice_request(
            {
                "text": "Alert",
                "flight": "6E-214",
                "notify_family": True,
                "family_alert_consent": True,
                "local_hour_ist": 10,
                "projected_delay_min": 200,
            },
            deps,
        )
    )
    alert = body["family_alert"]
    assert alert["decision"] == "DENY"
    assert alert["reason"] == "POLICY_ENGINE_ERROR"
    assert alert["audit_written"] is True
    assert "secret" not in alert.get("error", "")
    assert "AccessDeniedException" in alert.get("error", "")
    assert sns.publish_calls == []
    assert table.audit_puts()[0]["reason"] == "POLICY_ENGINE_ERROR"


def test_default_deny_with_no_determining_policies_is_audited_with_none() -> None:
    table = FakeTable()
    avp = FakeAVP(
        response={"decision": "DENY", "determiningPolicies": [], "errors": []}
    )
    sns = FakeSNS()
    deps = make_deps(table=table, avp=avp, sns=sns)

    body = _body(
        voice.handle_voice_request(
            {
                "text": "Alert",
                "flight": "6E-214",
                "notify_family": True,
                "family_alert_consent": True,
                "local_hour_ist": 10,
                "projected_delay_min": 200,
            },
            deps,
        )
    )
    alert = body["family_alert"]
    assert alert["decision"] == "DENY"
    assert alert["policy_id"] == "DEFAULT_DENY"
    assert alert["reason"] == "DEFAULT_DENY"
    assert table.audit_puts()[0]["policy_id"] == "none"
    assert sns.publish_calls == []


def test_unknown_raw_policy_ids_are_preserved_in_audit() -> None:
    table = FakeTable()
    avp = FakeAVP(
        response={
            "decision": "ALLOW",
            "determiningPolicies": [{"policyId": "raw-not-in-map"}],
            "errors": [],
        }
    )
    sns = FakeSNS()
    deps = make_deps(table=table, avp=avp, sns=sns)
    body = _body(
        voice.handle_voice_request(
            {
                "text": "Alert",
                "flight": "6E-214",
                "notify_family": True,
                "family_alert_consent": True,
                "local_hour_ist": 10,
                "projected_delay_min": 200,
            },
            deps,
        )
    )
    assert body["family_alert"]["policy_id"] == "raw-not-in-map"
    assert body["family_alert"]["sent"] is True
    assert table.audit_puts()[0]["policy_id"] == "raw-not-in-map"


@pytest.mark.parametrize(
    "response",
    [
        None,
        "ALLOW",
        {"decision": "ALLOW", "determiningPolicies": [], "errors": []},
        {"decision": "ALLOW", "determiningPolicies": [{"policyId": "raw-consented"}], "errors": [{"error": "x"}]},
        {"decision": "ALLOW", "determiningPolicies": "bad", "errors": []},
        {"decision": "ALLOW", "determiningPolicies": [{}], "errors": []},
        {"decision": "MAYBE", "determiningPolicies": [{"policyId": "raw-consented"}], "errors": []},
        {"decision": "ALLOW", "determiningPolicies": ["raw-consented"], "errors": []},
    ],
)
def test_malformed_avp_responses_deny_fail_closed(response: Any) -> None:
    table = FakeTable()
    avp = FakeAVP(response=response)
    sns = FakeSNS()
    deps = make_deps(table=table, avp=avp, sns=sns)
    body = _body(
        voice.handle_voice_request(
            {
                "text": "Alert",
                "flight": "6E-214",
                "notify_family": True,
                "family_alert_consent": True,
                "local_hour_ist": 10,
                "projected_delay_min": 200,
            },
            deps,
        )
    )
    alert = body["family_alert"]
    assert alert["decision"] == "DENY"
    assert alert["reason"] == "POLICY_ENGINE_RESPONSE_INVALID"
    assert alert["audit_written"] is True
    assert sns.publish_calls == []


def test_audit_write_failure_downgrades_allow_to_deny_and_blocks_sns() -> None:
    table = FakeTable(put_error=RuntimeError("ddb secret failure"))
    avp = FakeAVP()
    sns = FakeSNS()
    deps = make_deps(table=table, avp=avp, sns=sns)
    body = _body(
        voice.handle_voice_request(
            {
                "text": "Alert",
                "flight": "6E-214",
                "notify_family": True,
                "family_alert_consent": True,
                "local_hour_ist": 10,
                "projected_delay_min": 200,
            },
            deps,
        )
    )
    alert = body["family_alert"]
    assert alert["decision"] == "DENY"
    assert alert["reason"] == "AUDIT_WRITE_FAILED"
    assert alert["policy_id"] == "AUDIT_WRITE_FAILED"
    assert alert["audit_written"] is False
    assert alert["sent"] is False
    assert "secret" not in alert.get("audit_error", "")
    assert sns.publish_calls == []
    assert len(table.audit_puts()) == 1  # attempted


def test_audit_failure_on_deny_keeps_original_deny_reason() -> None:
    table = FakeTable(put_error=RuntimeError("ddb down"))
    avp = FakeAVP()
    sns = FakeSNS()
    deps = make_deps(table=table, avp=avp, sns=sns)
    body = _body(
        voice.handle_voice_request(
            {
                "text": "Alert",
                "flight": "6E-214",
                "notify_family": True,
                "family_alert_consent": False,
                "local_hour_ist": 10,
                "projected_delay_min": 200,
            },
            deps,
        )
    )
    alert = body["family_alert"]
    assert alert["decision"] == "DENY"
    assert alert["reason"] == "forbid-unconsented-family-alert"
    assert alert["audit_written"] is False
    assert "audit_error" in alert
    assert sns.publish_calls == []


def test_sns_publish_failure_is_reported_not_claimed_sent() -> None:
    table = FakeTable()
    avp = FakeAVP()
    sns = FakeSNS(error=RuntimeError("sns failed"))
    deps = make_deps(table=table, avp=avp, sns=sns)
    body = _body(
        voice.handle_voice_request(
            {
                "text": "Alert",
                "flight": "6E-214",
                "notify_family": True,
                "family_alert_consent": True,
                "local_hour_ist": 10,
                "projected_delay_min": 200,
            },
            deps,
        )
    )
    alert = body["family_alert"]
    assert alert["decision"] == "ALLOW"
    assert alert["sent"] is False
    assert alert["error"] == "SNS_PUBLISH_FAILED"
    assert alert["audit_written"] is True
    assert len(sns.publish_calls) == 1


def test_missing_topic_or_sns_client_marks_allow_but_not_sent() -> None:
    table = FakeTable()
    avp = FakeAVP()
    deps = make_deps(table=table, avp=avp, sns=FakeSNS(), alerts_topic_arn="")
    alert = _body(
        voice.handle_voice_request(
            {
                "text": "Alert",
                "flight": "6E-214",
                "notify_family": True,
                "family_alert_consent": True,
                "local_hour_ist": 10,
                "projected_delay_min": 200,
            },
            deps,
        )
    )["family_alert"]
    assert alert["decision"] == "ALLOW"
    assert alert["sent"] is False
    assert alert["error"] == "ALERTS_TOPIC_NOT_CONFIGURED"

    table2 = FakeTable()
    deps2 = make_deps(table=table2, avp=FakeAVP(), sns=None)
    deps2.sns = None
    alert2 = _body(
        voice.handle_voice_request(
            {
                "text": "Alert",
                "flight": "6E-214",
                "notify_family": True,
                "family_alert_consent": True,
                "local_hour_ist": 10,
                "projected_delay_min": 200,
            },
            deps2,
        )
    )["family_alert"]
    assert alert2["decision"] == "ALLOW"
    assert alert2["sent"] is False
    assert alert2["error"] == "SNS_NOT_CONFIGURED"


def test_notify_audit_uses_no_hold_bucket_and_normalizes_bad_resource() -> None:
    table = FakeTable()
    deps = make_deps(table=table)
    req = voice.VoiceRequest(
        text="Alert",
        lang="en-IN",
        flight="6E-214",
        notify_family=True,
        family_alert_consent=True,
        local_hour_ist=10,
        projected_delay_min=200,
        hold_id=None,
    )
    raw_decision = voice.NotifyDecision(
        decision="ALLOW",
        action="notify_pickup_contact",
        resource_id="bad\nresource",
        reason_code="permit-consented-notify",
        policy_id="permit-consented-notify",
    )
    decision, audit_written, error = voice.write_notify_audit(deps, req, raw_decision)

    assert decision.decision == "ALLOW"
    assert audit_written is True
    assert error is None
    row = table.audit_puts()[0]
    assert row["PK"] == "AUDIT#NO_HOLD"
    assert row["resource"] == "INVALID_RESOURCE"


# ---------------------------------------------------------------------------
# Routing / wiring
# ---------------------------------------------------------------------------


def test_post_voice_route_with_base64_body_returns_audio_and_alert() -> None:
    table = FakeTable()
    sns = FakeSNS()
    deps = make_deps(table=table, sns=sns)
    event = voice_event(
        {
            "text": "6E-214 alerts",
            "lang": "en-IN",
            "flight": "6E-214",
            "notify_family": True,
            "family_alert_consent": True,
            "local_hour_ist": 11,
            "projected_delay_min": 135,
        },
        base64_encode=True,
    )
    # Re-encode after json insertion in voice_event base64 path.
    payload = event["body"]
    response = voice.handle_request(event, deps)
    assert response["statusCode"] == 200
    body = _body(response)
    assert body["audio_url"]
    assert body["family_alert"]["sent"] is True
    assert payload

    # Raw base64 body also works.
    raw = base64.b64encode(json.dumps({"text": "Hello"}).encode()).decode()
    response2 = voice.handle_request(
        voice_event(raw_body=raw, base64_encode=True), deps
    )
    # double-encoded base64 is invalid JSON -> 400; proper single encoding:
    response3 = voice.handle_request(
        {
            "rawPath": "/v1/voice",
            "requestContext": {"http": {"method": "POST"}},
            "body": raw,
            "isBase64Encoded": True,
        },
        deps,
    )
    assert response2["statusCode"] == 400
    assert response3["statusCode"] == 200


def test_invalid_body_and_routing_errors() -> None:
    deps = make_deps()
    assert (
        voice.handle_request(voice_event(raw_body="{bad json"), deps)["statusCode"]
        == 400
    )
    assert (
        voice.handle_request(voice_event(raw_body="[1,2]"), deps)["statusCode"]
        == 400
    )
    assert (
        voice.handle_request(voice_event(method="GET"), deps)["statusCode"] == 405
    )
    assert (
        voice.handle_request(
            voice_event(path="/v1/other", body={"text": "Hello"}), deps
        )["statusCode"]
        == 404
    )
    assert (
        voice.handle_request(voice_event(path="/v1/voice", raw_body=None), deps)[
            "statusCode"
        ]
        == 400
    )
    assert voice.handle_request("nope", deps)["statusCode"] == 400
    # GET /v1/health is not served by the voice Lambda.
    assert (
        voice.handle_request(voice_event(path="/v1/health", method="GET"), deps)[
            "statusCode"
        ]
        == 404
    )


def test_lambda_handler_reports_initialization_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def boom(environ: Any = None) -> Any:
        raise RuntimeError("missing env")

    monkeypatch.setattr(voice, "build_dependencies", boom)
    response = voice.handler(voice_event({"text": "Hello"}), object())
    assert response["statusCode"] == 500
    assert _body(response) == {"error": "service_initialization_failed"}


def test_lambda_handler_delegates_to_built_dependencies(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deps = make_deps()
    monkeypatch.setattr(voice, "build_dependencies", lambda environ=None: deps)
    response = voice.handler(voice_event({"text": "Hello"}), object())
    assert response["statusCode"] == 200
    assert _body(response)["audio_url"]


def test_build_dependencies_wires_boto3_clients_and_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    created: dict[str, Any] = {}
    table = FakeTable()

    class FakeDynamoResource:
        def Table(self, name: str) -> Any:
            created["table_name"] = name
            return table

    class FakeSession:
        def __init__(self, region_name: str) -> None:
            created["session_region"] = region_name

        def resource(self, service: str, region_name: str) -> Any:
            created["resource"] = (service, region_name)
            return FakeDynamoResource()

        def client(self, service: str, region_name: str) -> Any:
            created.setdefault("clients", {})[service] = region_name
            return {"s3": FakeS3(), "polly": FakePolly(), "sns": FakeSNS(), "verifiedpermissions": FakeAVP()}[service]

    fake_boto3 = SimpleNamespace(Session=FakeSession)
    monkeypatch.setitem(sys.modules, "boto3", fake_boto3)
    monkeypatch.setenv("POLICY_STORE_ID", "store-x")
    monkeypatch.setenv("TABLE_NAME", "table-x")
    monkeypatch.setenv("AUDIO_BUCKET", "bucket-x")
    monkeypatch.setenv("ALERTS_TOPIC_ARN", "arn:topic")
    monkeypatch.setenv("AWS_REGION", "ap-southeast-2")

    deps = voice.build_dependencies()

    assert deps.settings.policy_store_id == "store-x"
    assert deps.settings.table_name == "table-x"
    assert deps.settings.audio_bucket == "bucket-x"
    assert deps.settings.alerts_topic_arn == "arn:topic"
    assert deps.settings.region == "ap-southeast-2"
    assert deps.table is table
    assert created["table_name"] == "table-x"
    assert created["resource"] == ("dynamodb", "ap-southeast-2")
    assert created["session_region"] == "ap-southeast-2"
    assert created["clients"] == {
        "s3": "ap-southeast-2",
        "polly": "ap-southeast-2",
        "sns": "ap-southeast-2",
        "verifiedpermissions": "ap-southeast-2",
    }


def test_from_env_parses_policy_map_and_ignores_malformed() -> None:
    settings = voice.VoiceSettings.from_env(
        {
            "POLICY_STORE_ID": " store ",
            "TABLE_NAME": " t ",
            "AUDIO_BUCKET": " b ",
            "ALERTS_TOPIC_ARN": " arn ",
            "AWS_REGION": "",
            "CEDAR_POLICY_ID_MAP": json.dumps({"raw": "logical", " ": "x", "y": 3}),
            "AUDIT_TTL_DAYS": "7",
            "VOICE_CACHE_TTL_DAYS": "0",
            "VOICE_URL_EXPIRES_SECONDS": "abc",
        }
    )
    assert settings.policy_store_id == "store"
    assert settings.table_name == "t"
    assert settings.audio_bucket == "b"
    assert settings.alerts_topic_arn == "arn"
    assert settings.region == "ap-southeast-2"
    assert settings.policy_id_map == {"raw": "logical"}
    assert settings.audit_ttl_days == 7
    assert settings.cache_ttl_days == 30
    assert settings.url_expires_seconds == 3600

    bad_map = voice.VoiceSettings.from_env({"CEDAR_POLICY_ID_MAP": "not json"})
    assert bad_map.policy_id_map == {}
    list_map = voice.VoiceSettings.from_env({"CEDAR_POLICY_ID_MAP": "[1,2]"})
    assert list_map.policy_id_map == {}
