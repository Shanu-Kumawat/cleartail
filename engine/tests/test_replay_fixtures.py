import json
from pathlib import Path

from cleartail_engine.replay import simulate_replay_flight

FIXTURES = Path(__file__).resolve().parents[2] / "contracts" / "fixtures"


def load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def test_delhi_meltdown_fixture_contains_real_multi_airport_archive_timelines() -> None:
    fixture = load("delhi_meltdown_replay.json")

    assert fixture["source"] == "REPLAY_ARCHIVE"
    assert fixture["archive_source"] == "IEM_ASOS_GLOBAL_METAR_ARCHIVE"
    assert fixture["service_date_ist"] == "2025-12-19"
    assert len(fixture["airports"]) == 11
    vidp = fixture["airports"]["VIDP"]
    assert len(vidp["timeline"]) >= 30
    assert any(row["raw_metar"].startswith("VIDP 190000Z") for row in vidp["timeline"])
    assert min(row["rvr_m"] or 9999 for row in vidp["timeline"]) <= 175
    assert vidp["rvr_source"] == "MEASURED_RVR"


def test_delhi_meltdown_replay_computes_cascade_instead_of_hardcoding_155() -> None:
    result = simulate_replay_flight(load("delhi_meltdown_replay.json"), "6E-214")

    assert 120 <= result.projected_delay_min <= 160
    assert result.projected_delay_min != 155
    assert result.recommendation == "HOLD_AT_HOME"
    assert result.hops[0].runway_wait_min > 0
    assert result.hops[0].visibility_source == "MEASURED_RVR"
    assert result.fog_lift_ist == "11:30 IST"
    assert result.projected_delay_range_min is not None


def test_clear_morning_replay_stays_quiet_on_real_clear_archive() -> None:
    fixture = load("clear_morning_replay.json")
    result = simulate_replay_flight(fixture, "6E-214")

    assert fixture["service_date_ist"] == "2026-01-25"
    assert result.projected_delay_min == 0
    assert result.projected_delay_range_min == (0, 0)
    assert result.recommendation == "PROCEED_NORMAL"
    assert all(not hop.lvp_active for hop in result.hops)


def test_sample_cascade_contract_matches_computed_delhi_replay_output() -> None:
    sample = load("sample_cascade.json")
    result = simulate_replay_flight(load("delhi_meltdown_replay.json"), "6E-214")

    assert sample["projected_delay_min"] == result.projected_delay_min
    assert sample["projected_delay_range_min"] == list(result.projected_delay_range_min)
    assert sample["recommendation"] == result.recommendation
    assert sample["fog_lift_eta_ist"] == result.fog_lift_ist
    assert sample["hops"][0]["runway_rate_per_hr"] == round(result.hops[0].effective_capacity_per_hr)
    assert sample["hops"][0]["queue_backlog_min"] == result.hops[0].runway_wait_min
    assert sample["hops"][0]["propagated_delay_min"] == result.hops[0].propagated_delay_min
    assert sample["hops"][1]["propagated_delay_min"] == result.hops[1].propagated_delay_min
    assert sample["hops"][2]["propagated_delay_min"] == result.hops[2].propagated_delay_min


def test_archived_replay_rotations_cover_all_curated_demo_flights() -> None:
    for filename in ("delhi_meltdown_replay.json", "clear_morning_replay.json"):
        fixture = load(filename)
        rotations = fixture["rotations"]
        assert {"6E-214", "AI-504", "UK-812"} <= set(rotations)
        ai_hops = rotations["AI-504"]["hops"]
        assert [(hop["airport"], hop["scheduled_ist"], hop["turnaround_slack_min"]) for hop in ai_hops] == [
            ("VILK", "06:15", 0),
            ("VABB", "08:50", 25),
            ("VOMM", "11:20", 0),
        ]
        uk_hops = rotations["UK-812"]["hops"]
        assert [(hop["airport"], hop["scheduled_ist"], hop["turnaround_slack_min"]) for hop in uk_hops] == [
            ("VABB", "07:10", 0),
            ("VOBL", "09:20", 25),
            ("VABB", "11:45", 0),
        ]
