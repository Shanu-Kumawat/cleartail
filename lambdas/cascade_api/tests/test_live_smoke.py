from __future__ import annotations

import copy
import importlib.util
import sys
from pathlib import Path
from typing import Any

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "live_smoke.py"
_spec = importlib.util.spec_from_file_location("cascade_live_smoke", SCRIPT_PATH)
assert _spec is not None and _spec.loader is not None
live_smoke = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = live_smoke
_spec.loader.exec_module(live_smoke)


def _health_body(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "status": "ok",
        "region": "ap-southeast-2",
        "policy_store_configured": True,
        "audit_table_configured": True,
        "mantle_configured": True,
    }
    body.update(overrides)
    return body


def _airports_body() -> dict[str, Any]:
    return {
        "mode": "delhi_meltdown",
        "weather_source": "REPLAY_ARCHIVE",
        "airports": [
            {
                "icao": f"AAAA{i}",
                "city": f"City {i}",
                "rvr_m": 6000,
                "source": "REPLAY_ARCHIVE",
            }
            for i in range(11)
        ],
    }


def _cascade_body() -> dict[str, Any]:
    return {
        "flight": "6E-214",
        "projected_delay_min": 135,
        "recommendation": "HOLD_AT_HOME",
        "provenance": {
            "weather": "REPLAY_ARCHIVE",
            "rotation": "PUBLISHED_ROTATION_MODEL",
        },
        "alternatives": [
            {
                "flight": "6E-519",
                "upstream_min_rvr_m": 175,
                "touches_lvp_hub": True,
                "cedar_decision": "DENY",
                "cedar_policy_id": "forbid-fog-tainted-rebook",
                "cedar_audit_written": True,
                "cedar_reason": "Policy 1: fog-tainted rebook blocked.",
            },
            {
                "flight": "QP-1402",
                "upstream_min_rvr_m": 6000,
                "touches_lvp_hub": False,
                "cedar_decision": "ALLOW",
                "cedar_policy_id": "permit-clean-rebook",
                "cedar_audit_written": True,
                "cedar_reason": "Clean upstream and within budget.",
            },
        ],
    }


def _audit_body(*, include_rows: bool = True) -> dict[str, Any]:
    records: list[dict[str, Any]] = []
    if include_rows:
        records = [
            {
                "action": "recommend_switch",
                "resource": "6E-519",
                "decision": "DENY",
                "policy_id": "forbid-fog-tainted-rebook",
            },
            {
                "action": "recommend_switch",
                "resource": "QP-1402",
                "decision": "ALLOW",
                "policy_id": "permit-clean-rebook",
            },
        ]
    return {
        "audit_status": "ok",
        "records": records,
        "metrics": {"source": "ESTIMATED_UNIT_MODEL"},
    }


def _copilot_body(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "answer": "Aircraft is delayed; Cedar blocked 6E-519 and allowed QP-1402.",
        "provenance": "BEDROCK_MANTLE",
        "cedar_badge": "ALLOW",
        "verification": {"accepted": True, "reason": "VERIFIED"},
        "fallback_reason": None,
    }
    body.update(overrides)
    return body


def _voice_body(*, cache_hit: bool = False) -> dict[str, Any]:
    return {
        "voice_id": "Kajal",
        "lang": "en-IN",
        "flight": "6E-214",
        "audio_url": (
            "https://audio-bucket.s3.ap-southeast-2.amazonaws.com/"
            "alerts/en-IN/abc123.mp3?X-Amz-Signature=deadbeef"
        ),
        "fallback_browser_tts": False,
        "cache_hit": cache_hit,
        "family_alert": {"requested": False, "sent": False},
    }


# ---------------------------------------------------------------------------
# Pure payload evaluators
# ---------------------------------------------------------------------------


def test_evaluate_health_passes_warns_and_fails_closed() -> None:
    good = live_smoke.evaluate_health(200, _health_body())
    assert good.status == live_smoke.PASS

    no_mantle = live_smoke.evaluate_health(200, _health_body(mantle_configured=False))
    assert no_mantle.status == live_smoke.WARN

    stub = live_smoke.evaluate_health(
        200, {"service": "cleartail-cascade-api", "status": "stub_ok"}
    )
    assert stub.status == live_smoke.FAIL
    assert "stub_ok" in stub.detail

    no_store = live_smoke.evaluate_health(
        200, _health_body(policy_store_configured=False)
    )
    assert no_store.status == live_smoke.FAIL

    wrong_region = live_smoke.evaluate_health(200, _health_body(region="us-east-1"))
    assert wrong_region.status == live_smoke.FAIL

    bad_http = live_smoke.evaluate_health(500, None)
    assert bad_http.status == live_smoke.FAIL


def test_evaluate_airports_requires_eleven_replay_labelled_rows() -> None:
    good = live_smoke.evaluate_airports(200, _airports_body())
    assert good.status == live_smoke.PASS

    missing = _airports_body()
    missing["airports"].pop()
    assert live_smoke.evaluate_airports(200, missing).status == live_smoke.FAIL

    unlabelled = _airports_body()
    unlabelled["airports"][0]["source"] = "LIVE_NOAA"
    result = live_smoke.evaluate_airports(200, unlabelled)
    assert result.status == live_smoke.FAIL
    assert "REPLAY_ARCHIVE" in result.detail


def test_evaluate_cascade_passes_for_expected_cedar_outcomes() -> None:
    result = live_smoke.evaluate_cascade(200, _cascade_body())
    assert result.status == live_smoke.PASS
    assert "forbid-fog-tainted-rebook" in result.detail
    assert "permit-clean-rebook" in result.detail


def test_evaluate_cascade_detects_unmapped_policy_id_and_missing_audit() -> None:
    body = _cascade_body()
    body["alternatives"][0]["cedar_policy_id"] = "raw-avp-policy-id-123"
    result = live_smoke.evaluate_cascade(200, body)
    assert result.status == live_smoke.FAIL
    assert "CEDAR_POLICY_ID_MAP" in result.detail

    body = _cascade_body()
    body["alternatives"][1]["cedar_audit_written"] = False
    result = live_smoke.evaluate_cascade(200, body)
    assert result.status == live_smoke.FAIL
    assert "cedar_audit_written" in result.detail

    body = _cascade_body()
    body["alternatives"][1]["cedar_decision"] = "DENY"
    assert live_smoke.evaluate_cascade(200, body).status == live_smoke.FAIL

    stub = live_smoke.evaluate_cascade(200, {"status": "stub_ok"})
    assert stub.status == live_smoke.FAIL


def test_evaluate_cascade_rejects_unlabelled_provenance_and_bad_facts() -> None:
    body = _cascade_body()
    body["provenance"]["weather"] = "LIVE_NOAA"
    assert live_smoke.evaluate_cascade(200, body).status == live_smoke.FAIL

    body = _cascade_body()
    body["alternatives"][0]["upstream_min_rvr_m"] = 6000
    body["alternatives"][0]["touches_lvp_hub"] = False
    assert live_smoke.evaluate_cascade(200, body).status == live_smoke.FAIL

    body = _cascade_body()
    body["alternatives"][1]["touches_lvp_hub"] = True
    assert live_smoke.evaluate_cascade(200, body).status == live_smoke.FAIL


def test_evaluate_audit_requires_rows_for_both_decisions_and_honest_metrics() -> None:
    good = live_smoke.evaluate_audit(200, _audit_body())
    assert good.status == live_smoke.PASS

    empty = live_smoke.evaluate_audit(200, _audit_body(include_rows=False))
    assert empty.status == live_smoke.FAIL

    missing_row = _audit_body()
    missing_row["records"] = missing_row["records"][:1]
    assert live_smoke.evaluate_audit(200, missing_row).status == live_smoke.FAIL

    unmapped = _audit_body()
    unmapped["records"][0]["policy_id"] = "raw-id"
    result = live_smoke.evaluate_audit(200, unmapped)
    assert result.status == live_smoke.FAIL
    assert "CEDAR_POLICY_ID_MAP" in result.detail

    unavailable = _audit_body()
    unavailable["audit_status"] = "unavailable"
    assert live_smoke.evaluate_audit(200, unavailable).status == live_smoke.FAIL

    unlabelled = _audit_body()
    unlabelled["metrics"]["source"] = "MEASURED"
    assert live_smoke.evaluate_audit(200, unlabelled).status == live_smoke.FAIL


def test_evaluate_copilot_accepts_verified_mantle_and_labelled_fallback() -> None:
    verified = live_smoke.evaluate_copilot(200, _copilot_body())
    assert verified.status == live_smoke.PASS

    fallback = live_smoke.evaluate_copilot(
        200,
        _copilot_body(
            provenance="TEMPLATE_FALLBACK",
            fallback_reason="AI_UNAVAILABLE",
            verification={"accepted": False, "reason": "AI_UNAVAILABLE"},
        ),
    )
    assert fallback.status == live_smoke.WARN
    assert "AI_UNAVAILABLE" in fallback.detail

    denied = live_smoke.evaluate_copilot(
        200,
        _copilot_body(
            provenance="TEMPLATE_FALLBACK",
            fallback_reason="CEDAR_VIEW_DENIED",
            cedar_badge="DENY",
            verification={"accepted": False, "reason": "CEDAR_VIEW_DENIED"},
        ),
    )
    assert denied.status == live_smoke.FAIL

    inconsistent = live_smoke.evaluate_copilot(
        200,
        _copilot_body(verification={"accepted": False, "reason": "AI_UNAVAILABLE"}),
    )
    assert inconsistent.status == live_smoke.FAIL

    stub = live_smoke.evaluate_copilot(200, {"status": "stub_ok"})
    assert stub.status == live_smoke.FAIL


def test_evaluate_voice_checks_kajal_url_cache_and_family_alert() -> None:
    first = live_smoke.evaluate_voice_first(200, _voice_body(cache_hit=False))
    assert first.status == live_smoke.PASS
    assert "synthesized" in first.detail

    cached = live_smoke.evaluate_voice_cached(200, _voice_body(cache_hit=True))
    assert cached.status == live_smoke.PASS

    not_cached = live_smoke.evaluate_voice_cached(200, _voice_body(cache_hit=False))
    assert not_cached.status == live_smoke.FAIL

    no_audio = _voice_body()
    no_audio["audio_url"] = None
    no_audio["fallback_browser_tts"] = True
    no_audio["voice_error"] = "VOICE_SYNTHESIS_FAILED"
    failed = live_smoke.evaluate_voice_first(200, no_audio)
    assert failed.status == live_smoke.FAIL
    assert "VOICE_SYNTHESIS_FAILED" in failed.detail

    family_body = _voice_body(cache_hit=True)
    family_body["family_alert"] = {
        "requested": True,
        "sent": True,
        "decision": "ALLOW",
        "policy_id": "permit-consented-notify",
        "audit_written": True,
        "message_id": "msg-1",
    }
    alert = live_smoke.evaluate_family_alert(200, family_body)
    assert alert.status == live_smoke.PASS

    denied_body = copy.deepcopy(family_body)
    denied_body["family_alert"].update(
        {"decision": "DENY", "sent": False, "policy_id": "forbid-quiet-hours-alert"}
    )
    denied = live_smoke.evaluate_family_alert(200, denied_body)
    assert denied.status == live_smoke.FAIL
    assert "forbid-quiet-hours-alert" in denied.detail

    not_sent = copy.deepcopy(family_body)
    not_sent["family_alert"].update({"sent": False, "error": "SNS_PUBLISH_FAILED"})
    assert live_smoke.evaluate_family_alert(200, not_sent).status == live_smoke.FAIL


# ---------------------------------------------------------------------------
# Runner orchestration
# ---------------------------------------------------------------------------


def test_run_smoke_calls_routes_and_retries_audit_until_rows_appear() -> None:
    calls: list[tuple[str, str, Any]] = []
    audit_calls = {"count": 0}
    sleeps: list[float] = []

    def fake_http(method: str, url: str, payload: Any, timeout: float):
        calls.append((method, url, payload))
        if url.endswith("/v1/health"):
            return 200, _health_body(), ""
        if "/v1/airports?mode=delhi_meltdown" in url:
            return 200, _airports_body(), ""
        if "/v1/cascade?flight=6E-214&mode=delhi_meltdown" in url:
            return 200, _cascade_body(), ""
        if url.endswith("/v1/audit?limit=50"):
            audit_calls["count"] += 1
            return (
                200,
                _audit_body(include_rows=audit_calls["count"] > 1),
                "",
            )
        if url.endswith("/v1/copilot"):
            assert payload["flight"] == "6E-214"
            assert payload["lang"] == "en"
            return 200, _copilot_body(), ""
        if url.endswith("/v1/voice"):
            voice_calls = [c for c in calls if c[1].endswith("/v1/voice")]
            assert len(voice_calls) in (1, 2)
            assert payload["notify_family"] is False
            return 200, _voice_body(cache_hit=len(voice_calls) == 2), ""
        raise AssertionError(f"unexpected request: {method} {url}")

    results = live_smoke.run_smoke(
        "https://api.test/",
        http_fn=fake_http,
        sleep_fn=sleeps.append,
    )

    names = [r.name for r in results]
    assert names == [
        "health",
        "airports",
        "cascade",
        "audit",
        "copilot",
        "voice",
        "voice-cache",
    ]
    assert all(r.status != live_smoke.FAIL for r in results)
    assert audit_calls["count"] == 2
    assert sleeps == [1.0]
    voice_calls = [c for c in calls if c[1].endswith("/v1/voice")]
    assert len(voice_calls) == 2
    assert voice_calls[0][0] == "POST"


def test_run_smoke_voice_payloads_use_cascade_delay() -> None:
    voice_payloads: list[dict[str, Any]] = []
    cascade = _cascade_body()
    cascade["projected_delay_min"] = 136

    def fake_http(method: str, url: str, payload: Any, timeout: float):
        if url.endswith("/v1/health"):
            return 200, _health_body(), ""
        if "/v1/airports" in url:
            return 200, _airports_body(), ""
        if "/v1/cascade" in url:
            return 200, cascade, ""
        if "/v1/audit" in url:
            return 200, _audit_body(), ""
        if url.endswith("/v1/voice"):
            voice_payloads.append(copy.deepcopy(payload))
            if payload.get("notify_family"):
                body = _voice_body(cache_hit=True)
                body["family_alert"] = {
                    "requested": True,
                    "sent": True,
                    "decision": "ALLOW",
                    "policy_id": "permit-consented-notify",
                    "audit_written": True,
                    "message_id": "msg-1",
                }
                return 200, body, ""
            return 200, _voice_body(cache_hit=len(voice_payloads) == 2), ""
        raise AssertionError(f"unexpected request: {url}")

    results = live_smoke.run_smoke(
        "https://api.test",
        http_fn=fake_http,
        skip_copilot=True,
        family_alert=True,
    )

    assert all(r.status != live_smoke.FAIL for r in results)
    assert len(voice_payloads) == 3
    assert all("136 minutes" in payload["text"] for payload in voice_payloads)
    assert voice_payloads[-1]["projected_delay_min"] == 136


def test_run_smoke_skip_flags_and_family_alert() -> None:
    calls: list[str] = []

    def fake_http(method: str, url: str, payload: Any, timeout: float):
        calls.append(url)
        if url.endswith("/v1/health"):
            return 200, _health_body(), ""
        if "/v1/airports" in url:
            return 200, _airports_body(), ""
        if "/v1/cascade" in url:
            return 200, _cascade_body(), ""
        if "/v1/audit" in url:
            return 200, _audit_body(), ""
        if url.endswith("/v1/voice"):
            if payload.get("notify_family"):
                body = _voice_body(cache_hit=True)
                body["family_alert"] = {
                    "requested": True,
                    "sent": True,
                    "decision": "ALLOW",
                    "policy_id": "permit-consented-notify",
                    "audit_written": True,
                    "message_id": "msg-1",
                }
                return 200, body, ""
            return 200, _voice_body(cache_hit=True), ""
        raise AssertionError(f"unexpected request: {url}")

    results = live_smoke.run_smoke(
        "https://api.test",
        http_fn=fake_http,
        skip_copilot=True,
        family_alert=True,
    )
    names = [r.name for r in results]
    assert "copilot" not in names
    assert names == ["health", "airports", "cascade", "audit", "voice", "voice-cache", "voice-family"]
    assert all(r.status != live_smoke.FAIL for r in results)
    voice_payloads = [c for c in calls if c.endswith("/v1/voice")]
    assert len(voice_payloads) == 3

    calls.clear()
    results = live_smoke.run_smoke(
        "https://api.test",
        http_fn=fake_http,
        skip_copilot=True,
        skip_voice=True,
    )
    assert [r.name for r in results] == ["health", "airports", "cascade", "audit"]


def test_run_smoke_reports_transport_failures_without_crashing() -> None:
    def fake_http(method: str, url: str, payload: Any, timeout: float):
        raise live_smoke.TransportError(f"{method} {url} unreachable")

    results = live_smoke.run_smoke(
        "https://api.test",
        http_fn=fake_http,
        skip_copilot=True,
        skip_voice=True,
        audit_retries=1,
    )
    assert [r.name for r in results] == ["health", "airports", "cascade", "audit"]
    assert all(r.status == live_smoke.FAIL for r in results)
    assert all("unreachable" in r.detail for r in results)


def test_main_exit_codes(monkeypatch: Any) -> None:
    results = [
        live_smoke.CheckResult("health", live_smoke.PASS, "ok"),
        live_smoke.CheckResult("copilot", live_smoke.WARN, "fallback"),
    ]
    monkeypatch.setattr(live_smoke, "run_smoke", lambda *a, **k: results)
    assert live_smoke.main(["--skip-voice"]) == 0

    results = [live_smoke.CheckResult("health", live_smoke.FAIL, "stub_ok")]
    assert live_smoke.main(["--skip-voice"]) == 1
