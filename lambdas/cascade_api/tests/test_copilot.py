from __future__ import annotations

import json
from typing import Any

import pytest

from conftest import FIXED_NOW, FakeAVP, FakeTable, cedar_simulator, make_settings
from copilot import (
    MANTLE_SERVICE,
    MantleClient,
    _default_signed_post,
    answer_copilot,
    build_fact_sheet,
    build_template_answer,
    canonical_number,
    extract_numbers,
    validate_copilot_request,
    verify_ai_answer,
    _extract_mantle_content,
)
from handler import make_services


class CapturingMantle:
    def __init__(self, answer: str | None) -> None:
        self.answer = answer
        self.calls: list[dict[str, Any]] = []

    def complete(
        self,
        messages: list[dict[str, str]],
        *,
        max_tokens: int = 350,
        temperature: float = 0.1,
    ) -> str | None:
        self.calls.append(
            {
                "messages": messages,
                "max_tokens": max_tokens,
                "temperature": temperature,
            }
        )
        return self.answer


def _services(
    *,
    table: FakeTable | None = None,
    avp: FakeAVP | None = None,
    mantle: Any = None,
):
    return make_services(
        make_settings(),
        table=table if table is not None else FakeTable(),
        avp_client=avp if avp is not None else FakeAVP(cedar_simulator),
        mantle=mantle,
        now_fn=lambda: FIXED_NOW,
    )


def _cascade_en(services: Any) -> dict[str, Any]:
    from cascade_service import build_cascade

    return build_cascade(
        "6E-214",
        "delhi_meltdown",
        gate=services.gate,
        table=services.table,
        now=FIXED_NOW,
    )


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


def test_validate_copilot_request_defaults() -> None:
    query, lang, flight, mode = validate_copilot_request({"query": "  hello  "})
    assert (query, lang, flight, mode) == (
        "hello",
        "en",
        "6E-214",
        "delhi_meltdown",
    )


def test_validate_copilot_request_accepts_hindi_upper_lang_and_trimmed() -> None:
    payload = {
        "query": "स्थिति बताइए",
        "lang": " HI ",
        "flight": "ai-504",
        "mode": "clear_morning",
    }
    query, lang, flight, mode = validate_copilot_request(payload)
    assert (query, lang, flight, mode) == (
        "स्थिति बताइए",
        "hi",
        "AI-504",
        "clear_morning",
    )


@pytest.mark.parametrize(
    "payload",
    [
        None,
        [],
        "text",
        {},
        {"query": ""},
        {"query": "   "},
        {"query": 123},
        {"query": "x" * 1001},
        {"query": "bad\x00char"},
        {"query": "ok", "lang": "fr"},
        {"query": "ok", "lang": 1},
        {"query": "ok", "flight": "!!"},
        {"query": "ok", "mode": "replay"},
    ],
)
def test_validate_copilot_request_rejects_invalid(payload: Any) -> None:
    with pytest.raises(ValueError):
        validate_copilot_request(payload)


# ---------------------------------------------------------------------------
# Number canonicalisation / extraction
# ---------------------------------------------------------------------------


def test_canonical_number_strips_commas_and_normalises() -> None:
    assert canonical_number("1,900") == "1900"
    assert canonical_number("00125") == "125"
    assert canonical_number("12.50") == "12.5"
    assert canonical_number("90") == "90"


def test_extract_numbers_converts_devanagari_digits() -> None:
    assert extract_numbers("देरी १३५ मिनट, RVR १२५m") == ["135", "125"]
    assert extract_numbers("1,900 and 2800") == ["1900", "2800"]


# ---------------------------------------------------------------------------
# Fact sheet and deterministic templates
# ---------------------------------------------------------------------------


def test_fact_sheet_contains_engine_facts_cedar_results_and_policy_thresholds() -> None:
    services = _services()
    facts = build_fact_sheet(_cascade_en(services))

    assert facts["flight"] == "6E-214"
    assert facts["projected_delay_min"] == 136
    assert facts["hops"][0]["rvr_m"] == 150
    assert facts["hops"][0]["metar_age_min"] == 12
    alts = {alt["flight"]: alt for alt in facts["alternatives"]}
    assert alts["6E-519"]["cedar_decision"] == "DENY"
    assert alts["QP-1402"]["cedar_decision"] == "ALLOW"
    assert facts["policy_rules"] == {
        "lvp_rvr_threshold_m": 550,
        "max_metar_age_min": 90,
        "quiet_hours_end_ist": 7,
        "quiet_hours_delay_exempt_min": 120,
        "default_max_budget_inr": 4500,
    }


def test_template_answer_en_meltdown_explains_delay_and_cedar() -> None:
    services = _services()
    cascade = _cascade_en(services)
    answer = build_template_answer("Explain the fog cascade", "en", cascade)

    assert "6E-214" in answer.text
    assert "136" in answer.text
    assert "150m" in answer.text
    assert "HOLD_AT_HOME" in answer.text
    assert "11:30 IST" in answer.text
    assert "TEMPLATE_FALLBACK" not in answer.text
    assert answer.cedar_badge == "INFO"
    assert "150m" in answer.verified_numbers
    assert "+136 min" in answer.verified_numbers


def test_template_answer_en_switch_question_mentions_deny_and_allow() -> None:
    services = _services()
    cascade = _cascade_en(services)
    answer = build_template_answer(
        "Should I switch to an alternative flight?", "en", cascade
    )

    assert "DENY" in answer.text
    assert "ALLOW" in answer.text
    assert "6E-519" in answer.text
    assert "QP-1402" in answer.text
    assert answer.cedar_badge == "ALLOW"
    assert "₹2800" in answer.verified_numbers


def test_template_answer_hi_meltdown_and_switch() -> None:
    services = _services()
    cascade = _cascade_en(services)

    info = build_template_answer("कोहरे की स्थिति", "hi", cascade)
    assert "6E-214" in info.text
    assert "136" in info.text
    assert "150m" in info.text
    assert info.cedar_badge == "INFO"
    assert "+136 min" in info.verified_numbers

    switch = build_template_answer("क्या मैं दूसरी उड़ान में बदलूँ?", "hi", cascade)
    assert "DENY" in switch.text
    assert "ALLOW" in switch.text
    assert "QP-1402" in switch.text
    assert switch.cedar_badge == "ALLOW"


def test_template_answer_clear_morning_has_no_delay() -> None:
    services = _services()
    from cascade_service import build_cascade

    cascade = build_cascade(
        "6E-214",
        "clear_morning",
        gate=services.gate,
        table=services.table,
        now=FIXED_NOW,
    )
    answer = build_template_answer("Any delay?", "en", cascade)
    assert "+0 min" in answer.text
    assert "PROCEED_NORMAL" in answer.text
    assert answer.cedar_badge == "INFO"


# ---------------------------------------------------------------------------
# Fact verifier
# ---------------------------------------------------------------------------


def _facts(services: Any) -> dict[str, Any]:
    return build_fact_sheet(_cascade_en(services))


def test_verify_ai_answer_accepts_facts_derived_numbers() -> None:
    facts = _facts(_services())
    ok, reason, found = verify_ai_answer(
        "Aircraft is held at Delhi with RVR 150m and fare delta ₹2800; "
        "projected delay is 136 min (range 58 to 273 min).",
        facts,
    )
    assert ok is True
    assert reason == "VERIFIED"
    assert "136" in found
    assert "58" in found
    assert "273" in found
    assert "150" in found
    assert "2800" in found


def test_verify_ai_answer_accepts_devanagari_digits_matching_facts() -> None:
    facts = _facts(_services())
    ok, reason, found = verify_ai_answer("देरी १३६ मिनट है और RVR १५०m।", facts)
    assert ok is True
    assert reason == "VERIFIED"
    assert found == ["136", "150"]


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("Projected delay is 999 min.", "UNVERIFIED_NUMBER"),
        ("Delay is +135 min plus an extra 3.5 hours.", "UNVERIFIED_NUMBER"),
        ("Your flight has been booked and ticket changed.", "DISALLOWED_CLAIM"),
        ("मैंने आपकी टिकट बदल दी है, बुक हो गया।", "DISALLOWED_CLAIM"),
        ("We confirmed your rebooking.", "DISALLOWED_CLAIM"),
        ("Pickup alert has been sent to family.", "DISALLOWED_CLAIM"),
        ("", "EMPTY_AI_RESPONSE"),
        ("   ", "EMPTY_AI_RESPONSE"),
        ("x" * 1501, "ANSWER_TOO_LONG"),
        ("delay 135\x00min", "INVALID_CHARACTERS"),
    ],
)
def test_verify_ai_answer_rejects_unverifiable_or_unsafe_answers(
    text: str, reason: str
) -> None:
    facts = _facts(_services())
    ok, actual_reason, _ = verify_ai_answer(text, facts)
    assert ok is False
    assert actual_reason == reason


def test_verify_ai_answer_rejects_non_string() -> None:
    facts = _facts(_services())
    assert verify_ai_answer(None, facts)[0:2] == (False, "EMPTY_AI_RESPONSE")
    assert verify_ai_answer(135, facts)[0:2] == (False, "EMPTY_AI_RESPONSE")


# ---------------------------------------------------------------------------
# Bedrock Mantle client
# ---------------------------------------------------------------------------


class FakeResponse:
    def __init__(self, status_code: int, content: bytes) -> None:
        self.status_code = status_code
        self.content = content


def test_mantle_client_posts_openai_compatible_body_and_extracts_text() -> None:
    calls: list[dict[str, Any]] = []
    payload = {
        "choices": [
            {"message": {"role": "assistant", "content": " Verified answer 135. "}}
        ]
    }

    def post_fn(url: str, body: bytes, timeout: float, region: str):
        calls.append(
            {"url": url, "body": json.loads(body.decode("utf-8")), "timeout": timeout, "region": region}
        )
        return 200, json.dumps(payload).encode("utf-8")

    client = MantleClient(
        "https://bedrock-mantle.test/v1/chat/completions",
        "openai.gpt-oss-120b",
        "ap-southeast-2",
        post_fn=post_fn,
        timeout_seconds=5.0,
    )
    result = client.complete(
        [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}]
    )

    assert result == "Verified answer 135."
    assert len(calls) == 1
    assert calls[0]["url"] == "https://bedrock-mantle.test/v1/chat/completions"
    assert calls[0]["body"]["model"] == "openai.gpt-oss-120b"
    assert calls[0]["body"]["max_tokens"] == 350
    assert calls[0]["body"]["temperature"] == 0.1
    assert calls[0]["body"]["messages"][1]["content"] == "u"
    assert calls[0]["timeout"] == 5.0
    assert calls[0]["region"] == "ap-southeast-2"


def test_mantle_client_handles_content_parts_and_failures() -> None:
    content_list = {
        "choices": [
            {
                "message": {
                    "content": [
                        {"type": "text", "text": "Part one "},
                        "Part two",
                    ]
                }
            }
        ]
    }

    def make_client(status: int, raw: bytes | str, *, fail: bool = False):
        def post_fn(url: str, body: bytes, timeout: float, region: str):
            if fail:
                raise RuntimeError("throttled")
            return status, raw

        return MantleClient("https://x", "m", "r", post_fn=post_fn)

    assert make_client(200, json.dumps(content_list).encode()).complete([]) == (
        "Part one Part two"
    )
    assert make_client(429, b'{"error":"throttle"}').complete([]) is None
    assert make_client(200, b"not json").complete([]) is None
    assert make_client(200, b"{}").complete([]) is None
    assert make_client(200, b"", fail=True).complete([]) is None
    assert MantleClient("", "m", "r").complete([]) is None
    assert MantleClient("https://x", "", "r").complete([]) is None


def test_extract_mantle_content_rejects_malformed_shapes() -> None:
    assert _extract_mantle_content(None) is None
    assert _extract_mantle_content({}) is None
    assert _extract_mantle_content({"choices": []}) is None
    assert _extract_mantle_content({"choices": [None]}) is None
    assert _extract_mantle_content({"choices": [{"message": {"content": "  "}}]}) is None
    assert _extract_mantle_content({"choices": [{"message": {"content": 5}}]}) is None


def test_mantle_client_accepts_2xx_legacy_text_and_rejects_error_payloads() -> None:
    def make(status: int, raw: bytes) -> MantleClient:
        return MantleClient("https://x", "m", "r", post_fn=lambda *_: (status, raw))

    assert (
        make(201, b'{"choices":[{"text":" Legacy 135 "}]}').complete([])
        == "Legacy 135"
    )
    assert (
        make(200, b'{"error":{"message":"model not supported"}}').complete([]) is None
    )
    assert (
        make(500, b'{"choices":[{"message":{"content":"bad"}}]}').complete([]) is None
    )


def _install_fake_aws_and_httpx(
    monkeypatch: pytest.MonkeyPatch, *, credentials: bool = True
) -> dict[str, Any]:
    """Install stand-in boto3/botocore/httpx modules for the SigV4 transport."""

    import sys
    import types

    calls: dict[str, Any] = {}

    class FakeCredentials:
        def get_frozen_credentials(self) -> "FakeCredentials":
            return self

    class FakeSession:
        def __init__(self, region_name: str | None = None) -> None:
            calls["session_region"] = region_name

        def get_credentials(self) -> FakeCredentials | None:
            return FakeCredentials() if credentials else None

    class FakeAWSRequest:
        def __init__(
            self,
            method: str,
            url: str,
            data: bytes | None = None,
            headers: dict[str, str] | None = None,
        ) -> None:
            calls["method"] = method
            calls["request_url"] = url
            calls["request_body"] = data
            self.headers = dict(headers or {})

        def prepare(self) -> "FakeAWSRequest":
            return self

    class FakeSigV4Auth:
        def __init__(self, creds: Any, service: str, region: str) -> None:
            calls["sigv4_service"] = service
            calls["signing_region"] = region

        def add_auth(self, request: FakeAWSRequest) -> None:
            request.headers["Authorization"] = (
                "AWS4-HMAC-SHA256 "
                "Credential=AKIDEXAMPLE/20261218/ap-southeast-2/bedrock-mantle/aws4_request, "
                "SignedHeaders=content-type;host;x-amz-date, Signature=deadbeef"
            )
            request.headers["X-Amz-Date"] = "20261218T000000Z"

    class FakeResponse:
        status_code = 200
        content = b'{"choices":[{"message":{"content":"ok"}}]}'

    class FakeClient:
        def __init__(self, timeout: float | None = None) -> None:
            calls["httpx_timeout"] = timeout

        def __enter__(self) -> "FakeClient":
            return self

        def __exit__(self, *exc: Any) -> bool:
            return False

        def post(
            self, url: str, content: bytes | None = None, headers: dict[str, str] | None = None
        ) -> FakeResponse:
            calls["post_url"] = url
            calls["post_content"] = content
            calls["post_headers"] = headers
            return FakeResponse()

    boto3_mod = types.ModuleType("boto3")
    boto3_mod.Session = FakeSession  # type: ignore[attr-defined]
    botocore_mod = types.ModuleType("botocore")
    auth_mod = types.ModuleType("botocore.auth")
    auth_mod.SigV4Auth = FakeSigV4Auth  # type: ignore[attr-defined]
    awsrequest_mod = types.ModuleType("botocore.awsrequest")
    awsrequest_mod.AWSRequest = FakeAWSRequest  # type: ignore[attr-defined]
    botocore_mod.auth = auth_mod  # type: ignore[attr-defined]
    botocore_mod.awsrequest = awsrequest_mod  # type: ignore[attr-defined]
    httpx_mod = types.ModuleType("httpx")
    httpx_mod.Client = FakeClient  # type: ignore[attr-defined]

    monkeypatch.setitem(sys.modules, "boto3", boto3_mod)
    monkeypatch.setitem(sys.modules, "botocore", botocore_mod)
    monkeypatch.setitem(sys.modules, "botocore.auth", auth_mod)
    monkeypatch.setitem(sys.modules, "botocore.awsrequest", awsrequest_mod)
    monkeypatch.setitem(sys.modules, "httpx", httpx_mod)
    return calls


def test_default_signed_post_signs_with_bedrock_mantle_service_and_posts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _install_fake_aws_and_httpx(monkeypatch)
    url = "https://bedrock-mantle.ap-southeast-2.api.aws/v1/chat/completions"

    status, content = _default_signed_post(
        url, b'{"model":"openai.gpt-oss-120b"}', 7.5, "ap-southeast-2"
    )

    assert status == 200
    assert content == b'{"choices":[{"message":{"content":"ok"}}]}'
    assert calls["session_region"] == "ap-southeast-2"
    assert calls["sigv4_service"] == MANTLE_SERVICE == "bedrock-mantle"
    assert calls["signing_region"] == "ap-southeast-2"
    assert calls["method"] == "POST"
    assert calls["request_url"] == url
    assert calls["request_body"] == b'{"model":"openai.gpt-oss-120b"}'
    assert calls["httpx_timeout"] == 7.5
    assert calls["post_url"] == url
    assert calls["post_content"] == b'{"model":"openai.gpt-oss-120b"}'
    headers = calls["post_headers"]
    assert headers["Authorization"].startswith("AWS4-HMAC-SHA256 ")
    assert "/bedrock-mantle/aws4_request" in headers["Authorization"]
    assert headers["X-Amz-Date"] == "20261218T000000Z"
    assert headers["content-type"] == "application/json"
    assert headers["accept"] == "application/json"


def test_default_signed_post_requires_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_fake_aws_and_httpx(monkeypatch, credentials=False)

    with pytest.raises(RuntimeError):
        _default_signed_post("https://example.invalid", b"{}", 1.0, "ap-southeast-2")


# ---------------------------------------------------------------------------
# answer_copilot orchestration
# ---------------------------------------------------------------------------


def test_answer_copilot_accepts_verified_ai_answer_and_passes_facts_to_model() -> None:
    table = FakeTable()
    mantle = CapturingMantle(
        "Delhi vide RVR 150m ke kaaran 6E-214 ka projected delay 136 min hai; "
        "Cedar blocked 6E-519 and allowed QP-1402 for consideration."
    )
    services = _services(table=table, mantle=mantle)

    result = answer_copilot(
        {"query": "Can I switch?", "lang": "hi", "flight": "6E-214"},
        gate=services.gate,
        mantle=mantle,
        table=table,
        now=FIXED_NOW,
    )

    assert result["provenance"] == "BEDROCK_MANTLE"
    assert result["fallback_reason"] is None
    assert result["verification"]["accepted"] is True
    assert result["verification"]["reason"] == "VERIFIED"
    assert "136" in result["answer"]
    assert result["cedar_badge"] == "ALLOW"
    assert result["cedar"]["decision"] == "ALLOW"
    assert result["cedar"]["action"] == "view_flight_facts"
    # One view_flight_facts + two recommend_switch rows audited.
    assert len(table.audit_puts()) == 3
    # Facts sent to model include engine facts, Cedar decisions and thresholds.
    system_message, user_message = mantle.calls[0]["messages"]
    assert "Every number" in system_message["content"]
    facts_line = user_message["content"].split("\n")[1]
    facts_json = json.loads(facts_line)
    assert facts_json["projected_delay_min"] == 136
    assert facts_json["policy_rules"]["lvp_rvr_threshold_m"] == 550
    assert facts_json["policy_rules"]["max_metar_age_min"] == 90
    assert "FACTS:" in user_message["content"]
    assert "QUESTION: Can I switch?" in user_message["content"]


def test_answer_copilot_falls_back_on_invented_number() -> None:
    table = FakeTable()
    mantle = CapturingMantle("Delay is 999 minutes due to fog.")
    services = _services(table=table, mantle=mantle)

    result = answer_copilot(
        {"query": "Explain the delay", "lang": "en"},
        gate=services.gate,
        mantle=mantle,
        table=table,
        now=FIXED_NOW,
    )

    assert result["provenance"] == "TEMPLATE_FALLBACK"
    assert result["fallback_reason"] == "UNVERIFIED_NUMBER"
    assert result["verification"]["accepted"] is False
    assert result["verification"]["reason"] == "UNVERIFIED_NUMBER"
    assert "999" not in result["answer"]
    assert "136" in result["answer"]
    assert result["verified_numbers"] == ["150m", "+136 min", "6 arr/hr"]


def test_answer_copilot_falls_back_on_disallowed_claim() -> None:
    mantle = CapturingMantle("I have booked QP-1402 for you with 135 min delay.")
    services = _services(mantle=mantle)

    result = answer_copilot(
        {"query": "Switch me to the alternative", "lang": "en"},
        gate=services.gate,
        mantle=mantle,
        table=services.table,
        now=FIXED_NOW,
    )

    assert result["provenance"] == "TEMPLATE_FALLBACK"
    assert result["fallback_reason"] == "DISALLOWED_CLAIM"
    assert "booked QP-1402" not in result["answer"]
    assert "ALLOW" in result["answer"]


def test_answer_copilot_falls_back_when_mantle_returns_none() -> None:
    mantle = CapturingMantle(None)
    services = _services(mantle=mantle)

    result = answer_copilot(
        {"query": "Explain the delay", "lang": "en"},
        gate=services.gate,
        mantle=mantle,
        table=services.table,
        now=FIXED_NOW,
    )

    assert result["provenance"] == "TEMPLATE_FALLBACK"
    assert result["fallback_reason"] == "AI_UNAVAILABLE"
    assert result["verified_numbers"] == ["150m", "+136 min", "6 arr/hr"]


def test_answer_copilot_with_mantle_raising_falls_back_to_template() -> None:
    class RaisingMantle:
        def complete(self, messages, *, max_tokens=350, temperature=0.1):
            raise RuntimeError("throttled with internal detail")

    services = _services()
    result = answer_copilot(
        {"query": "Explain", "lang": "en"},
        gate=services.gate,
        mantle=RaisingMantle(),
        table=services.table,
        now=FIXED_NOW,
    )

    assert result["provenance"] == "TEMPLATE_FALLBACK"
    assert result["fallback_reason"] == "AI_UNAVAILABLE"
    assert "internal detail" not in result["answer"]
    assert "136" in result["answer"]


def test_answer_copilot_invalid_payload_raises_value_error() -> None:
    services = _services()
    with pytest.raises(ValueError):
        answer_copilot(None, gate=services.gate, table=services.table, now=FIXED_NOW)


def test_answer_copilot_uses_hold_id_in_audit_rows() -> None:
    table = FakeTable()
    services = _services(table=table)
    answer_copilot(
        {"query": "Explain", "lang": "en", "hold_id": "hold-77"},
        gate=services.gate,
        table=table,
        now=FIXED_NOW,
        hold_id="hold-77",
    )
    rows = table.audit_puts()
    assert len(rows) == 3
    assert all(row["PK"] == "AUDIT#hold-77" for row in rows)


def test_answer_copilot_audit_failure_denies_view_and_does_not_leak_facts() -> None:
    table = FakeTable(put_error=RuntimeError("audit down"))
    services = _services(table=table)

    result = answer_copilot(
        {"query": "Explain the delay", "lang": "en"},
        gate=services.gate,
        table=table,
        now=FIXED_NOW,
    )

    assert result["cedar_badge"] == "DENY"
    assert result["provenance"] == "TEMPLATE_FALLBACK"
    assert result["fallback_reason"] == "CEDAR_VIEW_DENIED"
    assert result["cedar"]["decision"] == "DENY"
    assert result["cedar"]["reason_code"] == "AUDIT_WRITE_FAILED"
    assert "135" not in result["answer"]
    # Only the view check was attempted (and its audit failed), so no
    # recommend_switch calls/audits occurred.
    assert len(table.audit_puts()) == 1
