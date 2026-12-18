from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

import handler as handler_module
from conftest import (
    FIXED_NOW,
    FakeAVP,
    FakeTable,
    api_event,
    cedar_simulator,
    make_settings,
    ticking_clock,
)
from handler import (
    ESTIMATED_METRICS,
    build_services,
    handle_request,
    handler,
    make_services,
)


def _services(
    *,
    table: FakeTable | None = None,
    avp: FakeAVP | None = None,
    **setting_overrides: Any,
):
    table = table if table is not None else FakeTable()
    avp = avp if avp is not None else FakeAVP(cedar_simulator)
    return make_services(
        make_settings(**setting_overrides),
        table=table,
        avp_client=avp,
        mantle=None,
        now_fn=lambda: FIXED_NOW,
    )


def _body(response: dict[str, Any]) -> dict[str, Any]:
    return json.loads(response["body"])


# ---------------------------------------------------------------------------
# /v1/health
# ---------------------------------------------------------------------------


def test_health_get_returns_service_metadata() -> None:
    services = _services()

    response = handle_request(api_event("GET", "/v1/health"), services)

    assert response["statusCode"] == 200
    assert response["headers"]["content-type"] == "application/json"
    assert response["headers"]["cache-control"] == "no-store"
    body = _body(response)
    assert body["service"] == "cleartail-cascade-api"
    assert body["region"] == "ap-southeast-2"
    assert body["status"] == "ok"
    assert body["policy_store_configured"] is True
    assert body["audit_table_configured"] is True
    assert body["mantle_configured"] is False
    assert body["time_utc"] == "2026-12-17T04:00:00+00:00"
    assert "stub_ok" not in response["body"]


def test_health_post_is_method_not_allowed() -> None:
    response = handle_request(
        api_event("POST", "/v1/health", body={}), _services()
    )
    assert response["statusCode"] == 405
    assert _body(response) == {"error": "method_not_allowed"}


def test_trailing_slash_and_legacy_httpmethod_are_supported() -> None:
    services = _services()
    event = {"path": "/v1/health/", "httpMethod": "get"}
    response = handle_request(event, services)
    assert response["statusCode"] == 200


# ---------------------------------------------------------------------------
# /v1/airports
# ---------------------------------------------------------------------------


def test_airports_default_mode_is_labelled_live_fallback() -> None:
    response = handle_request(api_event("GET", "/v1/airports"), _services())

    assert response["statusCode"] == 200
    body = _body(response)
    assert body["count"] == 11
    assert body["mode"] == "live"
    assert body["weather_source"] == "REPLAY_ARCHIVE"
    assert body["provenance"] == {"weather": "REPLAY_ARCHIVE"}
    assert "fallback" in body["data_source_label"]
    assert all(a["source"] == "REPLAY_ARCHIVE" for a in body["airports"])


def test_airports_replay_mode_does_not_touch_dynamodb() -> None:
    table = FakeTable(query_error=RuntimeError("should not query"))
    services = _services(table=table)

    response = handle_request(
        api_event("GET", "/v1/airports", query={"mode": "delhi_meltdown"}),
        services,
    )

    assert response["statusCode"] == 200
    assert table.query_calls == []
    body = _body(response)
    assert body["mode"] == "delhi_meltdown"
    assert body["weather_source"] == "REPLAY_ARCHIVE"
    by_icao = {a["icao"]: a for a in body["airports"]}
    assert by_icao["VIDP"]["rvr_m"] == 150


def test_airports_live_mode_reads_dynamodb_snapshot() -> None:
    table = FakeTable()
    table.items[("AIRPORT#VIDP", "TS#2026-12-17T03:50:00+00:00")] = {
        "PK": "AIRPORT#VIDP",
        "SK": "TS#2026-12-17T03:50:00+00:00",
        "raw_metar": "VIDP 180000Z 00000KT 0125 R28/0125N FG VV001 07/07 Q1018",
        "rvr_m": 125,
        "visibility_m": 125,
        "lvp_active": True,
        "fog_lift_ist": "10:45 IST",
        "source": "LIVE_NOAA",
    }
    services = _services(table=table)

    response = handle_request(
        api_event("GET", "/v1/airports", query={"mode": "live"}), services
    )

    assert response["statusCode"] == 200
    body = _body(response)
    assert body["weather_source"] == "MIXED_LIVE_AND_REPLAY"
    vidp = next(a for a in body["airports"] if a["icao"] == "VIDP")
    assert vidp["source"] == "LIVE_NOAA"
    assert vidp["rvr_m"] == 125
    assert vidp["metar_age_min"] == 10
    assert "1/11 LIVE_NOAA" in body["data_source_label"]


def test_airports_invalid_mode_returns_400() -> None:
    response = handle_request(
        api_event("GET", "/v1/airports", query={"mode": "bogus"}), _services()
    )
    assert response["statusCode"] == 400
    assert "mode must be one of" in _body(response)["error"]


def test_airports_post_is_method_not_allowed() -> None:
    response = handle_request(
        api_event("POST", "/v1/airports", body={}), _services()
    )
    assert response["statusCode"] == 405


# ---------------------------------------------------------------------------
# /v1/cascade
# ---------------------------------------------------------------------------


def test_cascade_get_returns_cedar_evaluated_alternatives_and_audit_rows() -> None:
    table = FakeTable()
    services = _services(table=table)

    response = handle_request(
        api_event(
            "GET",
            "/v1/cascade",
            query={"flight": "6e-214", "mode": "delhi_meltdown"},
        ),
        services,
    )

    assert response["statusCode"] == 200
    body = _body(response)
    assert body["flight"] == "6E-214"
    assert body["projected_delay_min"] == 136
    alts = {alt["flight"]: alt for alt in body["alternatives"]}
    assert alts["6E-519"]["cedar_decision"] == "DENY"
    assert alts["6E-519"]["cedar_policy_id"] == "forbid-fog-tainted-rebook"
    assert alts["QP-1402"]["cedar_decision"] == "ALLOW"
    assert alts["QP-1402"]["cedar_policy_id"] == "permit-clean-rebook"
    assert len(table.audit_puts()) == 2


def test_cascade_parses_raw_query_string_and_query_in_rawpath() -> None:
    services = _services()
    response = handle_request(
        {
            "rawPath": "/v1/cascade",
            "rawQueryString": "flight=6E-214&mode=clear_morning",
            "requestContext": {"http": {"method": "GET"}},
        },
        services,
    )
    assert response["statusCode"] == 200
    body = _body(response)
    assert body["mode"] == "clear_morning"
    assert body["projected_delay_min"] == 0

    response2 = handle_request(
        {
            "rawPath": "/v1/cascade?flight=6E-214&mode=delhi_meltdown",
            "requestContext": {"http": {"method": "GET"}},
        },
        services,
    )
    assert response2["statusCode"] == 200
    assert _body(response2)["mode"] == "delhi_meltdown"


def test_cascade_missing_flight_returns_400() -> None:
    response = handle_request(api_event("GET", "/v1/cascade"), _services())
    assert response["statusCode"] == 400
    assert "flight" in _body(response)["error"]


def test_cascade_unknown_curated_flight_returns_404() -> None:
    response = handle_request(
        api_event("GET", "/v1/cascade", query={"flight": "ZZ-999"}), _services()
    )
    assert response["statusCode"] == 404
    assert "Unknown curated flight" in _body(response)["error"]


def test_cascade_malformed_flight_returns_400() -> None:
    response = handle_request(
        api_event("GET", "/v1/cascade", query={"flight": "!!! "}), _services()
    )
    assert response["statusCode"] == 400


def test_cascade_post_is_method_not_allowed() -> None:
    response = handle_request(
        api_event("POST", "/v1/cascade", body={}), _services()
    )
    assert response["statusCode"] == 405


# ---------------------------------------------------------------------------
# /v1/copilot
# ---------------------------------------------------------------------------


def test_copilot_post_returns_template_fallback_without_mantle() -> None:
    table = FakeTable()
    services = _services(table=table)

    response = handle_request(
        api_event(
            "POST",
            "/v1/copilot",
            body={
                "query": "Explain the fog cascade for 6E-214",
                "lang": "en",
                "flight": "6E-214",
                "mode": "delhi_meltdown",
            },
        ),
        services,
    )

    assert response["statusCode"] == 200
    body = _body(response)
    assert body["provenance"] == "TEMPLATE_FALLBACK"
    assert body["fallback_reason"] == "AI_NOT_CONFIGURED"
    assert body["lang"] == "en"
    assert body["flight"] == "6E-214"
    assert body["cedar_badge"] == "INFO"
    assert "136" in body["answer"]
    assert body["cedar"]["action"] == "view_flight_facts"
    assert body["cedar"]["decision"] == "ALLOW"
    # view_flight_facts + two recommend_switch calls are all audited.
    assert len(table.audit_puts()) == 3


def test_copilot_accepts_base64_encoded_body() -> None:
    services = _services()
    event = api_event(
        "POST",
        "/v1/copilot",
        raw_body=json.dumps({"query": "Is 6E-214 delayed?", "lang": "hi"}),
        base64_encode=True,
    )
    response = handle_request(event, services)
    assert response["statusCode"] == 200
    body = _body(response)
    assert body["lang"] == "hi"
    assert "6E-214" in body["answer"]


def test_copilot_denies_when_view_flight_facts_is_denied_without_leaking_facts() -> None:
    table = FakeTable()
    avp = FakeAVP(
        response={"decision": "DENY", "determiningPolicies": [], "errors": []}
    )
    services = _services(table=table, avp=avp)

    response = handle_request(
        api_event(
            "POST",
            "/v1/copilot",
            body={"query": "What is the delay on 6E-214?", "flight": "6E-214"},
        ),
        services,
    )

    assert response["statusCode"] == 200
    body = _body(response)
    assert body["cedar_badge"] == "DENY"
    assert body["provenance"] == "TEMPLATE_FALLBACK"
    assert body["fallback_reason"] == "CEDAR_VIEW_DENIED"
    assert body["verified_numbers"] == []
    assert body["cedar"]["decision"] == "DENY"
    assert "DEFAULT_DENY" in body["answer"]
    # No flight facts leaked, and only the view check was attempted.
    assert "135" not in body["answer"]
    assert "VIDP" not in body["answer"]
    assert len(avp.calls) == 1
    assert avp.calls[0]["action"]["actionId"] == "view_flight_facts"
    rows = table.audit_puts()
    assert len(rows) == 1
    assert rows[0]["action"] == "view_flight_facts"
    assert rows[0]["decision"] == "DENY"
    assert rows[0]["reason"] == "DEFAULT_DENY"


@pytest.mark.parametrize(
    ("body", "expected_fragment"),
    [
        ({}, "query"),
        ({"query": ""}, "query"),
        ({"query": 123}, "query"),
        ({"query": "ok", "lang": "fr"}, "lang"),
        ({"query": "ok", "flight": "nope"}, "flight"),
        ({"query": "ok", "flight": "ZZ-999"}, "Unknown curated flight"),
        ({"query": "ok", "mode": "nope"}, "mode"),
    ],
)
def test_copilot_invalid_inputs_return_400(
    body: dict[str, Any], expected_fragment: str
) -> None:
    response = handle_request(
        api_event("POST", "/v1/copilot", body=body), _services()
    )
    assert response["statusCode"] == 400
    assert expected_fragment in _body(response)["error"]


def test_copilot_get_is_method_not_allowed_and_missing_body_is_400() -> None:
    services = _services()
    assert (
        handle_request(api_event("GET", "/v1/copilot"), services)["statusCode"]
        == 405
    )
    assert (
        handle_request(api_event("POST", "/v1/copilot"), services)["statusCode"]
        == 400
    )


def test_copilot_malformed_json_body_is_400() -> None:
    services = _services()
    assert (
        handle_request(
            api_event("POST", "/v1/copilot", raw_body="{not json"), services
        )["statusCode"]
        == 400
    )
    assert (
        handle_request(
            api_event("POST", "/v1/copilot", raw_body="[1, 2, 3]"), services
        )["statusCode"]
        == 400
    )


# ---------------------------------------------------------------------------
# /v1/audit
# ---------------------------------------------------------------------------


def test_audit_returns_newest_first_records_and_estimated_metrics() -> None:
    table = FakeTable()
    avp = FakeAVP(cedar_simulator)
    clock = ticking_clock(step_seconds=1)
    services = make_services(
        make_settings(), table=table, avp_client=avp, mantle=None, now_fn=clock
    )

    # Populate via real requests: 2 alternative decisions + 1 view decision.
    handle_request(
        api_event(
            "GET",
            "/v1/cascade",
            query={"flight": "6E-214", "mode": "delhi_meltdown"},
        ),
        services,
    )
    handle_request(
        api_event(
            "POST",
            "/v1/copilot",
            body={"query": "explain", "flight": "6E-214"},
        ),
        services,
    )
    # /v1/audit itself makes no gate calls.
    response = handle_request(
        api_event("GET", "/v1/audit", query={"limit": "2"}), services
    )

    assert response["statusCode"] == 200
    body = _body(response)
    assert body["audit_status"] == "ok"
    # 2 cascade alternatives + (1 view + 2 alternatives) from the copilot turn.
    assert body["audited_rows_scanned"] == 5
    assert len(body["records"]) == 2
    assert body["records"][0]["action"] == "recommend_switch"
    assert body["records"][0]["resource"] == "QP-1402"
    assert body["records"][0]["decision"] == "ALLOW"
    assert body["records"][1]["action"] == "recommend_switch"
    assert body["records"][1]["resource"] == "6E-519"
    assert body["records"][1]["decision"] == "DENY"
    for record in body["records"]:
        assert record["audit_id"] == "AUDIT#NO_HOLD"
        assert record["decision"] in ("ALLOW", "DENY")
        assert record["policy_id"]
        assert record["created_at"].startswith("2026-12-17T04:00:0")
    metrics = body["metrics"]
    assert metrics["source"] == "ESTIMATED_UNIT_MODEL"
    assert metrics["cedar_allow_count"] == 3
    assert metrics["cedar_deny_count"] == 2
    for key in (
        "workflow_p50_ms",
        "workflow_p95_ms",
        "cascade_p50_ms",
        "cost_first_voice_inr",
        "cost_cached_voice_inr",
    ):
        assert metrics[key] == ESTIMATED_METRICS[key]


def test_audit_empty_table_returns_empty_records_with_honest_metrics() -> None:
    response = handle_request(api_event("GET", "/v1/audit"), _services())
    assert response["statusCode"] == 200
    body = _body(response)
    assert body["records"] == []
    assert body["metrics"]["cedar_allow_count"] == 0
    assert body["metrics"]["cedar_deny_count"] == 0
    assert body["metrics"]["source"] == "ESTIMATED_UNIT_MODEL"


def test_audit_query_failure_reports_unavailable_not_fake_data() -> None:
    table = FakeTable(query_error=RuntimeError("ddb unavailable"))
    response = handle_request(api_event("GET", "/v1/audit"), _services(table=table))
    assert response["statusCode"] == 200
    body = _body(response)
    assert body["audit_status"] == "unavailable"
    assert body["records"] == []
    assert body["metrics"]["source"] == "ESTIMATED_UNIT_MODEL"


def test_audit_missing_table_reports_unavailable() -> None:
    services = make_services(
        make_settings(), table=None, avp_client=FakeAVP(), mantle=None
    )
    response = handle_request(api_event("GET", "/v1/audit"), services)
    body = _body(response)
    assert body["audit_status"] == "unavailable"


@pytest.mark.parametrize("limit", ["0", "101", "-1", "abc", "1.5"])
def test_audit_invalid_limit_returns_400(limit: str) -> None:
    response = handle_request(
        api_event("GET", "/v1/audit", query={"limit": limit}), _services()
    )
    assert response["statusCode"] == 400
    assert "limit" in _body(response)["error"]


# ---------------------------------------------------------------------------
# Routing / wiring
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("path", ["/unknown", "/v1/voice", "/v1/gatehold/abc"])
def test_unknown_paths_return_404(path: str) -> None:
    response = handle_request(api_event("GET", path), _services())
    assert response["statusCode"] == 404
    assert _body(response) == {"error": "not_found"}


def test_invalid_event_returns_400() -> None:
    response = handle_request("not-an-event", _services())
    assert response["statusCode"] == 400
    assert _body(response) == {"error": "invalid_event"}


def test_lambda_handler_reports_initialization_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def boom() -> Any:
        raise RuntimeError("missing env")

    monkeypatch.setattr(handler_module, "build_services", boom)
    response = handler(api_event("GET", "/v1/health"), object())
    assert response["statusCode"] == 500
    assert _body(response) == {"error": "service_initialization_failed"}


def test_lambda_handler_delegates_to_built_services(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    services = _services()
    monkeypatch.setattr(handler_module, "build_services", lambda: services)
    response = handler(api_event("GET", "/v1/health"), object())
    assert response["statusCode"] == 200
    assert _body(response)["status"] == "ok"


def test_build_services_uses_injected_boto3_clients(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    created: dict[str, Any] = {}

    class FakeResource:
        def Table(self, name: str) -> Any:
            created["table_name"] = name
            table = FakeTable()
            created["table"] = table
            return table

    class FakeSession:
        def __init__(self, region_name: str) -> None:
            created["session_region"] = region_name

        def resource(self, service: str, region_name: str) -> Any:
            created["resource"] = (service, region_name)
            return FakeResource()

    def fake_resource(service: str, region_name: str) -> Any:
        created["resource"] = (service, region_name)
        return FakeResource()

    def fake_client(service: str, region_name: str) -> Any:
        created.setdefault("clients", []).append((service, region_name))
        return FakeAVP(cedar_simulator)

    from types import SimpleNamespace

    fake_boto3 = SimpleNamespace(
        Session=FakeSession,
        resource=fake_resource,
        client=fake_client,
    )
    monkeypatch.setitem(sys.modules, "boto3", fake_boto3)
    monkeypatch.setenv("POLICY_STORE_ID", "store-from-env")
    monkeypatch.setenv("TABLE_NAME", "table-from-env")
    monkeypatch.setenv("BEDROCK_MANTLE_ENDPOINT", "https://mantle.test/v1/chat/completions")
    monkeypatch.setenv("BEDROCK_MANTLE_MODEL", "openai.gpt-oss-120b")
    monkeypatch.setenv("AWS_REGION", "ap-southeast-2")

    services = build_services()

    assert services.settings.policy_store_id == "store-from-env"
    assert services.table is not None
    assert created.get("table_name") == "table-from-env"
    assert created.get("resource") == ("dynamodb", "ap-southeast-2")
    assert services.mantle is not None
    assert services.mantle._endpoint == "https://mantle.test/v1/chat/completions"
    assert services.mantle._model == "openai.gpt-oss-120b"
    assert ("verifiedpermissions", "ap-southeast-2") in created.get("clients", [])
