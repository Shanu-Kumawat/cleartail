from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

import catalog
from catalog import (
    AIRPORT_PROFILES,
    FLIGHTS,
    fixture_search_dirs,
    list_airports,
    live_weather_timeline,
    load_fixture,
    normalize_flight,
    normalize_mode,
)
from conftest import FakeTable


def test_delhi_meltdown_airports_are_labelled_replay_and_match_fixture() -> None:
    airports, meta = list_airports("delhi_meltdown")

    assert len(airports) == 11
    assert {a["icao"] for a in airports} == {p.icao for p in AIRPORT_PROFILES}
    by_icao = {a["icao"]: a for a in airports}
    assert by_icao["VIDP"]["rvr_m"] == 150
    assert by_icao["VIDP"]["lvp_active"] is True
    assert by_icao["VIDP"]["fog_lift_ist"] == "11:30 IST"
    assert by_icao["VIDP"]["raw_metar"].startswith("VIDP 190000Z")
    assert by_icao["VILK"]["rvr_m"] == 200
    assert by_icao["VILK"]["lvp_active"] is True
    assert by_icao["VABB"]["rvr_m"] == 3000
    assert by_icao["VABB"]["lvp_active"] is False
    assert by_icao["VOBL"]["rvr_m"] == 2000
    assert by_icao["VOGO"]["rvr_m"] == 3000
    assert by_icao["VECC"]["rvr_m"] == 2200
    assert all(a["source"] == "REPLAY_ARCHIVE" for a in airports)
    assert all(a["metar_age_min"] == 12 for a in airports)
    assert meta["weather_source"] == "REPLAY_ARCHIVE"
    assert "delhi_meltdown_replay.json" in meta["data_source_label"]
    # AirportStatus contract fields are all present.
    expected_keys = {
        "icao",
        "city",
        "region",
        "raw_metar",
        "rvr_m",
        "visibility_m",
        "lvp_active",
        "temp_c",
        "dewpoint_c",
        "fog_lift_ist",
        "metar_age_min",
        "source",
    }
    assert expected_keys <= set(by_icao["VIDP"])


def test_clear_morning_airports_are_labelled_replay_and_not_lvp() -> None:
    airports, meta = list_airports("clear_morning")

    by_icao = {a["icao"]: a for a in airports}
    assert len(airports) == 11
    assert by_icao["VIDP"]["rvr_m"] == 4000
    assert by_icao["VIDP"]["lvp_active"] is False
    assert by_icao["VILK"]["rvr_m"] == 2000
    assert by_icao["VOHS"]["rvr_m"] == 4000
    assert by_icao["VOBL"]["rvr_m"] == 4000
    assert all(a["fog_lift_ist"] is None for a in airports)
    assert all(a["source"] == "REPLAY_ARCHIVE" for a in airports)
    assert all(a["metar_age_min"] == 8 for a in airports)
    assert meta["weather_source"] == "REPLAY_ARCHIVE"
    assert "clear_morning_replay.json" in meta["data_source_label"]


def test_live_mode_without_snapshots_falls_back_honestly_to_replay() -> None:
    airports, meta = list_airports("live", table=FakeTable())

    assert len(airports) == 11
    assert all(a["source"] == "REPLAY_ARCHIVE" for a in airports)
    assert meta["live_count"] == 0
    assert meta["weather_source"] == "REPLAY_ARCHIVE"
    assert "REPLAY_ARCHIVE fallback" in meta["data_source_label"]


def test_live_mode_reads_latest_dynamodb_snapshot_and_computes_age() -> None:
    table = FakeTable()
    now = datetime(2026, 12, 17, 1, 0, tzinfo=timezone.utc)
    table.items[("AIRPORT#VIDP", "TS#2026-12-17T00:00:00+00:00")] = {
        "PK": "AIRPORT#VIDP",
        "SK": "TS#2026-12-17T00:00:00+00:00",
        "raw_metar": "VIDP 180030Z 00000KT 0125 R28/0125N FG VV001 07/07 Q1018",
        "rvr_m": Decimal("125"),
        "visibility_m": Decimal("125"),
        "lvp_active": True,
        "fog_lift_ist": "10:45 IST",
        "source": "LIVE_NOAA",
    }

    airports, meta = list_airports("live", table=table, now=now)
    vidp = next(a for a in airports if a["icao"] == "VIDP")
    others = [a for a in airports if a["icao"] != "VIDP"]

    assert vidp["rvr_m"] == 125
    assert isinstance(vidp["rvr_m"], int)
    assert vidp["metar_age_min"] == 60
    assert vidp["source"] == "LIVE_NOAA"
    assert vidp["lvp_active"] is True
    assert all(a["source"] == "REPLAY_ARCHIVE" for a in others)
    assert meta["live_count"] == 1
    assert meta["weather_source"] == "MIXED_LIVE_AND_REPLAY"
    assert "1/11 LIVE_NOAA" in meta["data_source_label"]


def test_live_mode_recomputes_age_from_observation_time_not_stale_ingest_field() -> None:
    table = FakeTable()
    now = datetime(2026, 12, 17, 1, 0, tzinfo=timezone.utc)
    table.items[("AIRPORT#VIDP", "TS#2026-12-17T00:00:00+00:00")] = {
        "PK": "AIRPORT#VIDP",
        "SK": "TS#2026-12-17T00:00:00+00:00",
        "observation_time_utc": "2026-12-17T00:00:00+00:00",
        "raw_metar": "VIDP 170000Z 00000KT 1200 BR 08/07 Q1018",
        "rvr_m": 1200,
        "visibility_m": 1200,
        "metar_age_min": 0,
        "source": "LIVE_NOAA",
    }

    airports, _ = list_airports("live", table=table, now=now)
    vidp = next(a for a in airports if a["icao"] == "VIDP")

    assert vidp["metar_age_min"] == 60


def test_live_mode_derives_lvp_and_handles_missing_age() -> None:
    table = FakeTable()
    table.items[("AIRPORT#VILK", "TS#2026-12-17T00:30:00Z")] = {
        "PK": "AIRPORT#VILK",
        "SK": "TS#2026-12-17T00:30:00Z",
        "raw_metar": "VILK 180030Z 00000KT 0175 R27/0175N FG VV001 06/06 Q1018",
        "rvr_m": 175,
        "visibility_m": 175,
        "fog_lift_ist": None,
    }

    airports, meta = list_airports(
        "live", table=table, now=datetime(2026, 12, 17, 1, 0, tzinfo=timezone.utc)
    )
    vilk = next(a for a in airports if a["icao"] == "VILK")
    assert vilk["lvp_active"] is True
    assert vilk["metar_age_min"] == 30
    assert vilk["source"] == "LIVE_NOAA"
    assert meta["live_count"] == 1


def test_live_weather_timeline_reads_history_and_appends_taf_recovery_point() -> None:
    table = FakeTable()
    rows = [
        ("2026-12-17T00:30:00+00:00", 150, None, None),
        ("2026-12-17T03:30:00+00:00", 150, "2026-12-17T05:15:00+00:00", 1200),
    ]
    for stamp, rvr, lift_time, lift_visibility in rows:
        table.items[(f"AIRPORT#VIDP", f"TS#{stamp}")] = {
            "PK": "AIRPORT#VIDP",
            "SK": f"TS#{stamp}",
            "observation_time_utc": stamp,
            "raw_metar": "VIDP 170330Z 00000KT 0050 R28/0150 FG 07/07 Q1018",
            "rvr_m": rvr,
            "measured_rvr_m": rvr,
            "visibility_m": 50,
            "operational_visibility_m": rvr,
            "rvr_source": "MEASURED_RVR",
            "weather_codes": ["FG"],
            "source": "LIVE_NOAA",
            "fog_lift_time_utc": lift_time,
            "fog_lift_visibility_m": lift_visibility,
        }

    timeline = live_weather_timeline("VIDP", table)

    assert len(timeline) == 4
    assert [point.time_utc.isoformat() for point in timeline[:2]] == [
        "2026-12-17T00:30:00+00:00",
        "2026-12-17T03:30:00+00:00",
    ]
    assert timeline[0].operational_visibility_m == 150
    assert timeline[0].visibility_source == "MEASURED_RVR"
    assert timeline[2].time_utc.isoformat() == "2026-12-17T05:15:00+00:00"
    assert timeline[2].operational_visibility_m == 1200
    assert timeline[2].forecast is True
    assert timeline[2].source == "LIVE_NOAA_TAF"
    assert timeline[3].time_utc > timeline[2].time_utc


def test_live_weather_timeline_labels_open_meteo_recovery_basis_separately() -> None:
    table = FakeTable()
    table.items[("AIRPORT#VIDP", "TS#2026-12-17T01:30:00+00:00")] = {
        "PK": "AIRPORT#VIDP",
        "SK": "TS#2026-12-17T01:30:00+00:00",
        "observation_time_utc": "2026-12-17T01:30:00+00:00",
        "rvr_m": 150,
        "operational_visibility_m": 150,
        "raw_metar": "VIDP 170130Z 00000KT 0050 R28/0150 FG",
        "fog_lift_time_utc": "2026-12-17T05:15:00+00:00",
        "fog_lift_visibility_m": 1200,
        "fog_lift_basis": "OPEN_METEO_SOLAR_MIXING_HEURISTIC",
    }

    timeline = live_weather_timeline("VIDP", table)

    assert len(timeline) == 3
    assert timeline[1].source == "OPEN_METEO_HEURISTIC"
    assert timeline[1].visibility_source == "OPEN_METEO_RECOVERY_PROXY"
    assert timeline[2].source == "OPEN_METEO_HEURISTIC"


def test_live_weather_timeline_does_not_reuse_stale_lift_from_older_row() -> None:
    table = FakeTable()
    table.items[("AIRPORT#VIDP", "TS#2026-12-17T00:30:00+00:00")] = {
        "PK": "AIRPORT#VIDP",
        "SK": "TS#2026-12-17T00:30:00+00:00",
        "observation_time_utc": "2026-12-17T00:30:00+00:00",
        "rvr_m": 150,
        "operational_visibility_m": 150,
        "raw_metar": "VIDP 170030Z 00000KT 0050 R28/0150 FG",
        "fog_lift_time_utc": "2026-12-17T05:15:00+00:00",
        "fog_lift_visibility_m": 1200,
    }
    # Newest row has no recovery forecast keys at all. The older prediction is
    # stale and must not silently become part of the forward queue timeline.
    table.items[("AIRPORT#VIDP", "TS#2026-12-17T01:30:00+00:00")] = {
        "PK": "AIRPORT#VIDP",
        "SK": "TS#2026-12-17T01:30:00+00:00",
        "observation_time_utc": "2026-12-17T01:30:00+00:00",
        "rvr_m": 150,
        "operational_visibility_m": 150,
        "raw_metar": "VIDP 170130Z 00000KT 0050 R28/0150 FG",
    }

    timeline = live_weather_timeline("VIDP", table)

    assert len(timeline) == 2
    assert all(not point.forecast for point in timeline)


def test_live_weather_timeline_ignores_invalid_rows_and_ddb_failures() -> None:
    assert live_weather_timeline("VIDP", FakeTable(query_error=RuntimeError("ddb down"))) == []
    table = FakeTable()
    table.items[("AIRPORT#VIDP", "TS#bad")] = {"PK": "AIRPORT#VIDP", "SK": "TS#bad"}
    assert live_weather_timeline("VIDP", table) == []


def test_live_mode_query_failure_falls_back_to_replay() -> None:
    table = FakeTable(query_error=RuntimeError("ddb down"))
    airports, meta = list_airports("live", table=table)

    assert all(a["source"] == "REPLAY_ARCHIVE" for a in airports)
    assert meta["weather_source"] == "REPLAY_ARCHIVE"
    assert meta["live_count"] == 0


def test_invalid_live_row_is_ignored_and_labelled_replay() -> None:
    table = FakeTable()
    table.items[("AIRPORT#VIDP", "TS#2026-12-17T00:00:00Z")] = {
        "PK": "AIRPORT#VIDP",
        "SK": "TS#2026-12-17T00:00:00Z",
        "raw_metar": "",
        "rvr_m": "not-a-number",
    }
    airports, meta = list_airports("live", table=table)
    vidp = next(a for a in airports if a["icao"] == "VIDP")
    assert vidp["source"] == "REPLAY_ARCHIVE"
    assert meta["live_count"] == 0


def test_builtin_replay_profile_used_when_fixture_files_are_absent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(catalog, "_FIXTURE_CACHE", {})
    monkeypatch.setattr(catalog, "fixture_search_dirs", lambda: [tmp_path])

    assert load_fixture("delhi_meltdown_replay.json") == {}
    airports, meta = list_airports("delhi_meltdown")
    vidp = next(a for a in airports if a["icao"] == "VIDP")
    assert vidp["rvr_m"] == 150
    assert vidp["raw_metar"].startswith("VIDP 190000Z")
    assert vidp["fog_lift_ist"] == "11:30 IST"
    assert meta["weather_source"] == "REPLAY_ARCHIVE"


def test_fixture_loader_finds_repo_fixtures() -> None:
    assert fixture_search_dirs()
    fixture = load_fixture("delhi_meltdown_replay.json")
    assert fixture["replay_id"] == "delhi_meltdown"
    assert fixture["airports"]["VIDP"]["rvr_m"] == 150
    assert catalog.load_fixture("clear_morning_replay.json")["replay_id"] == (
        "clear_morning"
    )
    # Path traversal / non-json names are rejected.
    with pytest.raises(ValueError):
        load_fixture("../secrets.json")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("6e-214", "6E-214"), (" AI-504 ", "AI-504"), ("QP-1402", "QP-1402")],
)
def test_normalize_flight_accepts_curated_formats(raw: str, expected: str) -> None:
    assert normalize_flight(raw) == expected


@pytest.mark.parametrize(
    "bad", [None, "", "  ", "6E214", "!!", "6E-21A", 123, "A-1"]
)
def test_normalize_flight_rejects_bad_values(bad: Any) -> None:
    with pytest.raises(ValueError):
        normalize_flight(bad)


def test_normalize_mode_defaults_and_validation() -> None:
    assert normalize_mode(None) == "delhi_meltdown"
    assert normalize_mode("") == "delhi_meltdown"
    assert normalize_mode(" LIVE ") == "live"
    assert normalize_mode("clear_morning") == "clear_morning"
    with pytest.raises(ValueError):
        normalize_mode("replay")
    with pytest.raises(ValueError):
        normalize_mode(5)


def test_flight_catalog_matches_curated_routes() -> None:
    assert set(FLIGHTS) == {"6E-214", "AI-504", "UK-812"}
    assert FLIGHTS["6E-214"].route == "BLR -> GOI"
    assert FLIGHTS["6E-214"].tail_reg == "VT-IJB"
    assert [hop.airport for hop in FLIGHTS["6E-214"].hops] == [
        "VIDP",
        "VOHS",
        "VOBL",
    ]
    assert [hop.slack_min for hop in FLIGHTS["AI-504"].hops] == [0, 25, 0]
