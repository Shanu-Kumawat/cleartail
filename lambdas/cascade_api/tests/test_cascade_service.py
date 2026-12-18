from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Callable

import pytest

from cascade_service import UnknownFlightError, build_cascade
from conftest import (
    FIXED_NOW,
    FakeAVP,
    FakeTable,
    cedar_simulator,
    make_settings,
    ticking_clock,
)
from handler import make_services


def _services(
    *,
    table: FakeTable | None = None,
    avp: FakeAVP | None = None,
    clock: Callable[[], datetime] | None = None,
    **setting_overrides: Any,
):
    table = table if table is not None else FakeTable()
    avp = avp if avp is not None else FakeAVP(cedar_simulator)
    clock = clock or ticking_clock()
    return make_services(
        make_settings(**setting_overrides),
        table=table,
        avp_client=avp,
        mantle=None,
        now_fn=clock,
    )


def test_delhi_meltdown_cascade_uses_engine_and_audits_cedar_alternatives() -> None:
    table = FakeTable()
    avp = FakeAVP(cedar_simulator)
    clock = ticking_clock()
    services = _services(table=table, avp=avp, clock=clock)

    cascade = build_cascade("6e-214", "delhi_meltdown", gate=services.gate, table=table)

    assert cascade["flight"] == "6E-214"
    assert cascade["route"] == "BLR -> GOI"
    assert cascade["tail_reg"] == "VT-IJB"
    assert cascade["mode"] == "delhi_meltdown"
    assert cascade["projected_delay_min"] == 136
    assert cascade["projected_delay_range_min"] == [58, 273]
    assert cascade["recommendation"] == "HOLD_AT_HOME"
    assert cascade["airline_board_status"] == "ON_TIME"
    assert cascade["cleartail_status"] == "CASCADE_DELAY_LIKELY"
    assert cascade["fog_lift_eta_ist"] == "11:30 IST"
    assert cascade["provenance"] == {
        "weather": "REPLAY_ARCHIVE",
        "rotation": "PUBLISHED_ROTATION_MODEL",
    }
    assert "PUBLISHED_ROTATION_MODEL" in cascade["data_source_label"]
    assert "REPLAY_ARCHIVE" in cascade["data_source_label"]

    hops = cascade["hops"]
    assert [hop["hop"] for hop in hops] == [1, 2, 3]
    assert [hop["airport"] for hop in hops] == ["VIDP", "VOHS", "VOBL"]
    assert hops[0]["city"] == "Delhi IGI"
    assert hops[0]["rvr_m"] == 150
    assert hops[0]["lvp_active"] is True
    assert hops[0]["runway_rate_per_hr"] == 6
    assert hops[0]["queue_backlog_min"] == 156
    assert hops[0]["propagated_delay_min"] == 156
    assert hops[0]["backlog_aircraft"] == 38.6
    assert hops[0]["effective_capacity_per_hr"] == 6.0
    assert hops[0]["demand_per_hr"] == 32.0
    assert hops[0]["metar_age_min"] == 12
    assert hops[1]["turnaround_slack_absorbed_min"] == 20
    assert hops[1]["propagated_delay_min"] == 136
    assert hops[1]["runway_rate_per_hr"] == 26
    assert hops[2]["propagated_delay_min"] == 136

    alts = {alt["flight"]: alt for alt in cascade["alternatives"]}
    assert set(alts) == {"6E-519", "QP-1402"}
    assert alts["6E-519"]["upstream_origin"] == "VILK"
    assert alts["6E-519"]["upstream_min_rvr_m"] == 200
    assert alts["6E-519"]["touches_lvp_hub"] is True
    assert alts["6E-519"]["cedar_decision"] == "DENY"
    assert alts["6E-519"]["cedar_policy_id"] == "forbid-fog-tainted-rebook"
    assert "Policy 1" in alts["6E-519"]["cedar_reason"]
    assert alts["6E-519"]["cedar_audit_written"] is True

    assert alts["QP-1402"]["upstream_origin"] == "VABB"
    assert alts["QP-1402"]["upstream_min_rvr_m"] == 3000
    assert alts["QP-1402"]["touches_lvp_hub"] is False
    assert alts["QP-1402"]["fare_delta_inr"] == 2800
    assert alts["QP-1402"]["cedar_decision"] == "ALLOW"
    assert alts["QP-1402"]["cedar_policy_id"] == "permit-clean-rebook"
    assert "Fog-isolated" in alts["QP-1402"]["cedar_reason"]

    # Two AVP recommend_switch checks, both using the copilot agent principal.
    assert len(avp.calls) == 2
    assert all(
        call["action"]
        == {"actionType": "ClearTail::Action", "actionId": "recommend_switch"}
        for call in avp.calls
    )
    assert all(
        call["principal"]
        == {"entityType": "ClearTail::Agent", "entityId": "cleartail-copilot"}
        for call in avp.calls
    )

    # Two audit rows written (ALLOW + DENY) to the documented schema.
    audits = table.audit_puts()
    assert len(audits) == 2
    by_resource = {row["resource"]: row for row in audits}
    deny_row = by_resource["6E-519"]
    allow_row = by_resource["QP-1402"]
    for row in (deny_row, allow_row):
        assert row["PK"] == "AUDIT#NO_HOLD"
        assert row["SK"].startswith("TS#")
        assert row["GSI1PK"] == "AUDIT#GLOBAL"
        assert row["GSI1SK"] == row["SK"]
        assert row["hold_id"] == "NO_HOLD"
        assert row["action"] == "recommend_switch"
        assert row["engine"] == "AMAZON_VERIFIED_PERMISSIONS"
        # The ticking clock advances one second per audit call.
        base_ttl = int(FIXED_NOW.timestamp()) + 30 * 86400
        assert base_ttl <= row["ttl"] <= base_ttl + 5
    assert deny_row["decision"] == "DENY"
    assert deny_row["policy_id"] == "forbid-fog-tainted-rebook"
    assert deny_row["reason"] == "forbid-fog-tainted-rebook"
    assert allow_row["decision"] == "ALLOW"
    assert allow_row["policy_id"] == "permit-clean-rebook"
    assert allow_row["reason"] == "permit-clean-rebook"


def test_clear_morning_cascade_is_on_schedule_and_clean_alternatives_allowed() -> None:
    table = FakeTable()
    avp = FakeAVP(cedar_simulator)
    services = _services(table=table, avp=avp)

    cascade = build_cascade(
        "6E-214", "clear_morning", gate=services.gate, table=table
    )

    assert cascade["projected_delay_min"] == 0
    # The sensitivity band is strictly for the modeled runway/turnaround cascade;
    # even pessimistic demand remains below clear-weather capacity, so it is zero-width.
    assert cascade["projected_delay_range_min"] == [0, 0]
    assert cascade["recommendation"] == "PROCEED_NORMAL"
    assert cascade["cleartail_status"] == "ON_SCHEDULE"
    assert cascade["fog_lift_eta_ist"] is None
    assert all(hop["lvp_active"] is False for hop in cascade["hops"])
    assert all(hop["propagated_delay_min"] == 0 for hop in cascade["hops"])
    alts = {alt["flight"]: alt for alt in cascade["alternatives"]}
    # Both upstream origins are clear in the clear-morning replay -> both ALLOW.
    assert alts["6E-519"]["cedar_decision"] == "ALLOW"
    assert alts["6E-519"]["upstream_min_rvr_m"] == 2000
    assert alts["QP-1402"]["cedar_decision"] == "ALLOW"
    assert [row["decision"] for row in table.audit_puts()] == ["ALLOW", "ALLOW"]


def test_other_curated_flight_ai504_propagates_vilk_fog() -> None:
    table = FakeTable()
    services = _services(table=table)

    cascade = build_cascade(
        "AI-504", "delhi_meltdown", gate=services.gate, table=table
    )

    # The real archive shows Lucknow recovering during the departure bank. The
    # first-hop queue is only 28 min, and 25 min of turnaround slack leaves a
    # small residual instead of the old hard-coded 155/130 min cascade.
    assert cascade["projected_delay_min"] == 3
    assert cascade["projected_delay_range_min"] == [0, 31]
    assert cascade["recommendation"] == "PROCEED_NORMAL"
    assert cascade["route"] == "MAA -> PNQ"
    assert cascade["fog_lift_eta_ist"] == "06:30 IST"
    assert cascade["hops"][0]["airport"] == "VILK"
    assert cascade["hops"][0]["runway_wait_min"] == 28
    assert cascade["hops"][0]["propagated_delay_min"] == 28
    assert cascade["hops"][0]["effective_capacity_per_hr"] == 4.5
    assert cascade["hops"][1]["turnaround_slack_absorbed_min"] == 25
    assert cascade["hops"][1]["propagated_delay_min"] == 3


def test_live_mode_uses_live_snapshots_when_all_hops_are_live() -> None:
    table = FakeTable()
    now = FIXED_NOW
    for icao, rvr in (("VIDP", 125), ("VOHS", 6000), ("VOBL", 10000)):
        table.items[(f"AIRPORT#{icao}", "TS#2026-12-17T03:50:00+00:00")] = {
            "PK": f"AIRPORT#{icao}",
            "SK": "TS#2026-12-17T03:50:00+00:00",
            "raw_metar": f"{icao} 180000Z AUTO {rvr}",
            "rvr_m": rvr,
            "visibility_m": rvr,
            "lvp_active": rvr < 550,
            "fog_lift_ist": "10:45 IST" if icao == "VIDP" else None,
            "source": "LIVE_NOAA",
        }
    services = _services(table=table, clock=lambda: now)

    cascade = build_cascade("6E-214", "live", gate=services.gate, table=table, now=now)

    assert cascade["provenance"]["weather"] == "LIVE_NOAA"
    assert cascade["projected_delay_min"] == 135
    assert cascade["assessment_source"] == "STATIC_COMPATIBILITY_FALLBACK"
    assert cascade["hops"][0]["metar_age_min"] == 10
    # VILK has no live row, so its snapshot falls back to clear replay and is
    # evaluated honestly (not marked live).
    assert cascade["alternatives"][0]["upstream_min_rvr_m"] == 2000
    assert "LIVE_NOAA" in cascade["data_source_label"]
    assert "REPLAY_ARCHIVE fallback" in cascade["data_source_label"]


def _put_live_weather_row(
    table: FakeTable,
    icao: str,
    stamp: str,
    visibility_m: int,
    *,
    lift_time: str | None = None,
    lift_visibility_m: int | None = None,
) -> None:
    item = {
        "PK": f"AIRPORT#{icao}",
        "SK": f"TS#{stamp}",
        "observation_time_utc": stamp,
        "raw_metar": f"{icao} 170330Z 00000KT {visibility_m:04d} NSC 10/08 Q1018",
        "rvr_m": visibility_m,
        "measured_rvr_m": visibility_m,
        "visibility_m": visibility_m,
        "operational_visibility_m": visibility_m,
        "rvr_source": "MEASURED_RVR",
        "lvp_active": visibility_m < 550,
        "metar_age_min": 0,
        "fog_lift_ist": "10:45 IST" if lift_time else None,
        "fog_lift_time_utc": lift_time,
        "fog_lift_visibility_m": lift_visibility_m,
        "source": "LIVE_NOAA",
    }
    table.items[(item["PK"], item["SK"])] = item


def test_live_mode_uses_dynamodb_history_and_taf_recovery_in_time_aware_queue() -> None:
    table = FakeTable()
    # Dense fog existed before the 06:00 IST (00:30 UTC) VIDP departure bank,
    # so the queue integrator has real history rather than a single latest row.
    for stamp in ("2026-12-16T20:00:00+00:00", "2026-12-17T03:30:00+00:00"):
        _put_live_weather_row(
            table,
            "VIDP",
            stamp,
            150,
            lift_time="2026-12-17T05:15:00+00:00" if stamp.endswith("03:30:00+00:00") else None,
            lift_visibility_m=1200 if stamp.endswith("03:30:00+00:00") else None,
        )
    for icao in ("VOHS", "VOBL"):
        for stamp in ("2026-12-16T20:00:00+00:00", "2026-12-17T03:30:00+00:00"):
            _put_live_weather_row(table, icao, stamp, 6000)
    services = _services(table=table, clock=lambda: FIXED_NOW)

    cascade = build_cascade("6E-214", "live", gate=services.gate, table=table, now=FIXED_NOW)

    assert cascade["assessment_source"] == "TIME_AWARE_QUEUE_MODEL"
    assert cascade["projected_delay_min"] == 282
    assert cascade["projected_delay_range_min"] == [155, 318]
    assert cascade["fog_lift_eta_ist"] == "10:45 IST"
    first = cascade["hops"][0]
    assert first["runway_wait_min"] == 302
    assert first["backlog_aircraft"] == 38.6
    assert first["effective_capacity_per_hr"] == 6.0
    assert first["demand_per_hr"] == 32.0
    assert first["assessment_source"] == "TIME_AWARE_QUEUE_MODEL"


def test_live_mode_marks_mixed_hop_weather_provenance_honestly() -> None:
    table = FakeTable()
    now = FIXED_NOW
    # Only two of the three rotation airports have live rows. Even though the
    # sparse history correctly falls back to the compatibility model, the API
    # must not erase the fact that part of the chain is live.
    for icao in ("VIDP", "VOHS"):
        table.items[(f"AIRPORT#{icao}", "TS#2026-12-17T03:50:00+00:00")] = {
            "PK": f"AIRPORT#{icao}",
            "SK": "TS#2026-12-17T03:50:00+00:00",
            "raw_metar": f"{icao} 170350Z 00000KT 1200 NSC 10/08 Q1018",
            "rvr_m": 1200,
            "visibility_m": 1200,
            "lvp_active": False,
            "source": "LIVE_NOAA",
        }
    services = _services(table=table, clock=lambda: now)

    cascade = build_cascade("6E-214", "live", gate=services.gate, table=table, now=now)

    assert cascade["provenance"]["weather"] == "MIXED_LIVE_AND_REPLAY"
    assert "MIXED" not in cascade["provenance"]["rotation"]


def test_live_mode_with_only_replay_fallbacks_reports_replay_provenance() -> None:
    table = FakeTable()
    services = _services(table=table)

    cascade = build_cascade("6E-214", "live", gate=services.gate, table=table)

    assert cascade["provenance"]["weather"] == "REPLAY_ARCHIVE"
    assert cascade["projected_delay_min"] == 0
    assert "REPLAY_ARCHIVE fallback" in cascade["data_source_label"]


def test_policy_store_missing_denies_every_alternative_fail_closed_and_audits() -> None:
    table = FakeTable()
    avp = FakeAVP(cedar_simulator)
    services = _services(
        table=table, avp=avp, policy_store_id="", clock=ticking_clock()
    )

    cascade = build_cascade(
        "6E-214", "delhi_meltdown", gate=services.gate, table=table
    )

    assert avp.calls == []
    for alt in cascade["alternatives"]:
        assert alt["cedar_decision"] == "DENY"
        assert alt["cedar_policy_id"] == "POLICY_STORE_NOT_CONFIGURED"
        assert alt["cedar_audit_written"] is True
        assert "not configured" in alt["cedar_reason"]
    rows = table.audit_puts()
    assert len(rows) == 2
    assert all(row["decision"] == "DENY" for row in rows)
    assert all(row["reason"] == "POLICY_STORE_NOT_CONFIGURED" for row in rows)


def test_avp_exception_denies_fail_closed_and_still_audits() -> None:
    table = FakeTable()
    avp = FakeAVP(error=RuntimeError("network blew up with secret detail"))
    services = _services(table=table, avp=avp)

    cascade = build_cascade(
        "6E-214", "delhi_meltdown", gate=services.gate, table=table
    )

    for alt in cascade["alternatives"]:
        assert alt["cedar_decision"] == "DENY"
        assert alt["cedar_policy_id"] == "POLICY_ENGINE_ERROR"
        assert alt["cedar_audit_written"] is True
        assert "secret" not in alt["cedar_reason"]
    rows = table.audit_puts()
    assert len(rows) == 2
    assert all(row["decision"] == "DENY" for row in rows)
    assert all(row["reason"] == "POLICY_ENGINE_ERROR" for row in rows)


def test_audit_write_failure_downgrades_allow_to_deny_for_alternatives() -> None:
    table = FakeTable(put_error=RuntimeError("ddb denied with secret"))
    avp = FakeAVP(cedar_simulator)
    services = _services(table=table, avp=avp)

    cascade = build_cascade(
        "6E-214", "delhi_meltdown", gate=services.gate, table=table
    )

    for alt in cascade["alternatives"]:
        assert alt["cedar_decision"] == "DENY"
        assert alt["cedar_audit_written"] is False
    alts = {alt["flight"]: alt for alt in cascade["alternatives"]}
    # QP-1402 was allowed by AVP but audit failed -> downgraded with reason.
    assert alts["QP-1402"]["cedar_policy_id"] == "AUDIT_WRITE_FAILED"
    assert "audit" in alts["QP-1402"]["cedar_reason"].lower()
    assert "secret" not in alts["QP-1402"]["cedar_reason"]
    # 6E-519 was a genuine DENY; audit failure reported separately.
    assert alts["6E-519"]["cedar_policy_id"] == "forbid-fog-tainted-rebook"
    assert len(table.audit_puts()) == 2  # both writes were attempted


def test_malformed_avp_response_denies_and_audits() -> None:
    table = FakeTable()
    avp = FakeAVP(response={"decision": "ALLOW", "determiningPolicies": [], "errors": []})
    services = _services(table=table, avp=avp)

    cascade = build_cascade(
        "6E-214", "delhi_meltdown", gate=services.gate, table=table
    )

    assert all(alt["cedar_decision"] == "DENY" for alt in cascade["alternatives"])
    assert all(
        alt["cedar_policy_id"] == "POLICY_ENGINE_RESPONSE_INVALID"
        for alt in cascade["alternatives"]
    )


def test_default_deny_response_is_audited_with_default_deny_reason() -> None:
    table = FakeTable()
    avp = FakeAVP(response={"decision": "DENY", "determiningPolicies": [], "errors": []})
    services = _services(table=table, avp=avp)

    cascade = build_cascade(
        "6E-214", "delhi_meltdown", gate=services.gate, table=table
    )

    for alt in cascade["alternatives"]:
        assert alt["cedar_decision"] == "DENY"
        assert alt["cedar_policy_id"] == "DEFAULT_DENY"
        assert "DEFAULT_DENY" in alt["cedar_reason"]
    assert [row["reason"] for row in table.audit_puts()] == [
        "DEFAULT_DENY",
        "DEFAULT_DENY",
    ]


def test_over_budget_denial_reason_mentions_policy_2() -> None:
    table = FakeTable()

    def over_budget(request: dict[str, Any]) -> dict[str, Any]:
        if request["resource"]["entityId"] == "QP-1402":
            return {
                "decision": "DENY",
                "determiningPolicies": [{"policyId": "raw-over-budget"}],
                "errors": [],
            }
        return cedar_simulator(request)

    services = _services(table=table, avp=FakeAVP(over_budget))
    cascade = build_cascade(
        "6E-214", "delhi_meltdown", gate=services.gate, table=table
    )
    qp = next(alt for alt in cascade["alternatives"] if alt["flight"] == "QP-1402")
    assert qp["cedar_decision"] == "DENY"
    assert qp["cedar_policy_id"] == "forbid-over-budget-switch"
    assert "Policy 2" in qp["cedar_reason"]
    assert "₹2800" in qp["cedar_reason"]


def test_stale_metar_denial_reason_mentions_policy_6() -> None:
    table = FakeTable()

    def stale(request: dict[str, Any]) -> dict[str, Any]:
        if request["resource"]["entityId"] == "QP-1402":
            return {
                "decision": "DENY",
                "determiningPolicies": [{"policyId": "raw-stale"}],
                "errors": [],
            }
        return cedar_simulator(request)

    services = _services(table=table, avp=FakeAVP(stale))
    cascade = build_cascade(
        "6E-214", "delhi_meltdown", gate=services.gate, table=table
    )
    qp = next(alt for alt in cascade["alternatives"] if alt["flight"] == "QP-1402")
    assert qp["cedar_policy_id"] == "forbid-stale-metar-advice"
    assert "Policy 6" in qp["cedar_reason"]


def test_unknown_flight_and_invalid_inputs_raise() -> None:
    services = _services()
    with pytest.raises(UnknownFlightError):
        build_cascade("ZZ-999", "delhi_meltdown", gate=services.gate, table=services.table)
    with pytest.raises(ValueError):
        build_cascade("not-a-flight", "delhi_meltdown", gate=services.gate)
    with pytest.raises(ValueError):
        build_cascade("6E-214", "bogus", gate=services.gate)


def test_custom_budget_is_passed_into_cedar_context() -> None:
    table = FakeTable()
    avp = FakeAVP(cedar_simulator)
    services = _services(table=table, avp=avp)

    cascade = build_cascade(
        "6E-214",
        "delhi_meltdown",
        gate=services.gate,
        table=table,
        max_budget_inr=2500,
    )

    budget_calls = [
        call
        for call in avp.calls
        if call["action"]["actionId"] == "recommend_switch"
    ]
    assert all(
        call["context"]["contextMap"]["max_budget_inr"] == {"long": 2500}
        for call in budget_calls
    )
    alts = {alt["flight"]: alt for alt in cascade["alternatives"]}
    # QP-1402 fares +₹2800 > ₹2500 budget -> DENY over budget.
    assert alts["QP-1402"]["cedar_decision"] == "DENY"
    assert alts["QP-1402"]["cedar_policy_id"] == "forbid-over-budget-switch"


def test_audit_ttl_uses_configured_days() -> None:
    table = FakeTable()
    now = datetime(2026, 12, 17, 4, 0, tzinfo=timezone.utc)
    services = _services(
        table=table,
        policy_store_id="store-test",
        audit_ttl_days=7,
        clock=lambda: now,
    )
    build_cascade("6E-214", "delhi_meltdown", gate=services.gate, table=table)
    rows = table.audit_puts()
    assert len(rows) == 2  # same clock overwrites same PK/SK, but both attempted
    assert all(row["ttl"] == int(now.timestamp()) + 7 * 86400 for row in rows)


def test_delhi_meltdown_uses_time_aware_archive_physics_not_static_155() -> None:
    table = FakeTable()
    services = _services(table=table)

    cascade = build_cascade("6E-214", "delhi_meltdown", gate=services.gate, table=table)

    assert cascade["assessment_source"] == "TIME_AWARE_QUEUE_MODEL"
    assert 120 <= cascade["projected_delay_min"] <= 160
    assert cascade["projected_delay_min"] != 155
    assert cascade["projected_delay_range_min"][0] < cascade["projected_delay_min"] < cascade["projected_delay_range_min"][1]

    first = cascade["hops"][0]
    assert first["assessment_source"] == "TIME_AWARE_QUEUE_MODEL"
    assert first["visibility_source"] == "MEASURED_RVR"
    assert first["operational_visibility_m"] == 150
    assert first["runway_rate_per_hr"] == 6
    assert first["backlog_aircraft"] > 0
    assert first["runway_wait_min"] > 0
    assert first["queue_backlog_min"] == first["runway_wait_min"]


def test_replay_mode_uses_machine_readable_fixture_rotation(monkeypatch: pytest.MonkeyPatch) -> None:
    import copy

    import catalog

    fixture = copy.deepcopy(catalog.load_fixture("delhi_meltdown_replay.json"))
    fixture["rotations"]["6E-214"]["hops"][0]["scheduled_ist"] = "06:30"
    monkeypatch.setitem(catalog._FIXTURE_CACHE, "delhi_meltdown_replay.json", fixture)
    services = _services()

    cascade = build_cascade("6E-214", "delhi_meltdown", gate=services.gate, table=services.table)

    assert cascade["hops"][0]["scheduled_ist"] == "06:30"
    assert cascade["assessment_source"] == "TIME_AWARE_QUEUE_MODEL"
