from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

from handler import AIRPORT_COORDS, OPENSKY_STATES_URL, handler, opensky_airborne_callsigns, opensky_callsign_for_flight

UTC = timezone.utc
NOW = datetime(2026, 12, 18, 6, 30, tzinfo=UTC)


def ts(dt: datetime) -> int:
    return int(dt.timestamp())


def iso(dt: datetime) -> str:
    return dt.isoformat()


def metar_record(icao: str, dt: datetime, raw: str) -> dict[str, Any]:
    return {
        "icaoId": icao,
        "obsTime": ts(dt),
        "reportTime": dt.strftime("%Y-%m-%dT%H:%M:00.000Z"),
        "rawOb": raw,
        "lat": 28.567,
        "lon": 77.117,
    }


class FakeTable:
    def __init__(self, watches: list[dict[str, Any]] | None = None) -> None:
        self.items: dict[tuple[str, str], dict[str, Any]] = {}
        self.watches = watches or []

    def put_item(self, Item: dict[str, Any]) -> None:  # noqa: N803 - boto3 shape
        self.items[(Item["PK"], Item["SK"])] = Item

    def query(self, **kwargs: Any) -> dict[str, Any]:
        if kwargs.get("IndexName") == "GSI1":
            pk = kwargs["ExpressionAttributeValues"][":pk"]
            return {"Items": [item for item in self.watches if item.get("GSI1PK") == pk]}
        return {"Items": []}


class FakeSfn:
    def __init__(self, fail: bool = False) -> None:
        self.calls: list[dict[str, Any]] = []
        self.fail = fail

    def send_task_success(self, taskToken: str, output: str) -> None:  # noqa: N803 - boto3 shape
        if self.fail:
            raise RuntimeError("task token expired")
        self.calls.append({"taskToken": taskToken, "output": json.loads(output)})


def fetcher_factory(
    metars: list[dict[str, Any]],
    tafs: list[dict[str, Any]] | None = None,
    open_meteo: Any | None = None,
    opensky: dict[str, Any] | None = None,
):
    calls: list[str] = []

    def fetch_json(url: str) -> Any:
        calls.append(url)
        if "aviationweather.gov/api/data/metar" in url:
            return metars
        if "aviationweather.gov/api/data/taf" in url:
            return tafs or []
        if "open-meteo.com" in url:
            return open_meteo if open_meteo is not None else []
        if "opensky-network.org" in url:
            return opensky or {"time": ts(NOW), "states": []}
        raise AssertionError(f"unexpected URL {url}")

    fetch_json.calls = calls  # type: ignore[attr-defined]
    return fetch_json


def test_writes_real_noaa_history_and_taf_fog_lift_to_dynamodb_schema() -> None:
    low1 = metar_record(
        "VIDP",
        NOW - timedelta(hours=1),
        "METAR VIDP 180530Z 00000KT 0200 R28/0300 FG VV/// 11/11 Q1018 NOSIG",
    )
    low2 = metar_record(
        "VIDP",
        NOW,
        "METAR VIDP 180630Z 00000KT 0150 R28/0250 FG VV/// 11/11 Q1018 NOSIG",
    )
    recovery_time = NOW + timedelta(hours=3)
    end_time = NOW + timedelta(hours=6)
    taf = {
        "icaoId": "VIDP",
        "fcsts": [
            {"timeFrom": ts(recovery_time), "timeBec": None, "visib": 1.0, "wxString": "BR", "wspd": 5},
            {"timeFrom": ts(end_time), "timeBec": None, "visib": 2.0, "wxString": "HZ", "wspd": 6},
        ],
    }
    open_meteo = [
        {
            "hourly": {
                "time": [ts(NOW + timedelta(hours=2))],
                "temperature_2m": [14.0],
                "dew_point_2m": [11.0],
                "relative_humidity_2m": [82],
                "wind_speed_10m": [4.0],
                "shortwave_radiation": [150.0],
                "direct_radiation": [120.0],
            }
        }
    ]
    table = FakeTable()
    fetch_json = fetcher_factory([low1, low2], [taf], open_meteo)

    result = handler({}, None, fetch_json=fetch_json, table=table, sfn=FakeSfn(), now_fn=lambda: NOW)

    assert result["status"] == "ok"
    assert result["snapshots_written"] == 2
    key = ("AIRPORT#VIDP", f"TS#{iso(NOW)}")
    assert key in table.items
    item = table.items[key]
    assert item["raw_metar"].startswith("METAR VIDP 180630Z")
    assert item["rvr_m"] == 250
    assert item["measured_rvr_m"] == 250
    assert item["visibility_m"] == 150
    assert item["operational_visibility_m"] == 250
    assert item["rvr_source"] == "MEASURED_RVR"
    assert item["lvp_active"] is True
    assert item["source"] == "LIVE_NOAA"
    assert item["metar_age_min"] == 0
    assert item["temp_c"] == 11
    assert item["dewpoint_c"] == 11
    assert item["fog_lift_ist"] == "15:00 IST"
    assert item["fog_lift_basis"] == "TAF_BECMG_PERSISTENCE_MODEL"
    assert item["fog_lift_confidence"] == "MEDIUM"
    assert item["fog_lift_time_utc"] == (NOW + timedelta(hours=3)).isoformat()
    assert item["fog_lift_visibility_m"] == 1609
    assert item["ttl"] > ts(NOW)


def test_gate1_releases_only_after_two_recovered_observations() -> None:
    recovered1 = metar_record(
        "VIDP", NOW - timedelta(hours=1), "METAR VIDP 180530Z 24004KT 0800 BR 14/12 Q1018"
    )
    recovered2 = metar_record(
        "VIDP", NOW, "METAR VIDP 180630Z 24004KT 0900 BR 15/12 Q1018"
    )
    watch = {
        "PK": "HOLD#gh-test",
        "SK": "META",
        "GSI1PK": "WATCH#VIDP",
        "hold_id": "gh-test",
        "flight": "6E-214",
        "status": "WAITING_FOR_WHEEL_UP",
        "gate1_token": "token-1",
    }
    table = FakeTable([watch])
    sfn = FakeSfn()

    result = handler(
        {},
        None,
        fetch_json=fetcher_factory([recovered1, recovered2], [], []),
        table=table,
        sfn=sfn,
        now_fn=lambda: NOW,
    )

    assert result["gate1_released"] == 1
    assert len(sfn.calls) == 1
    output = sfn.calls[0]["output"]
    assert sfn.calls[0]["taskToken"] == "token-1"
    assert output["telemetry_source"] == "LIVE_METAR_RECOVERY"
    assert output["rvr_m"] == 900
    assert output["recovery_basis"] == "TWO_SUCCESSIVE_OPERATIONAL_REPORTS"


def test_gate1_does_not_release_during_continued_fog() -> None:
    fog1 = metar_record(
        "VIDP", NOW - timedelta(hours=1), "METAR VIDP 180530Z 00000KT 0200 R28/0300 FG 11/11 Q1018"
    )
    fog2 = metar_record(
        "VIDP", NOW, "METAR VIDP 180630Z 00000KT 0150 R28/0250 FG 11/11 Q1018"
    )
    watch = {
        "GSI1PK": "WATCH#VIDP",
        "hold_id": "gh-test",
        "flight": "6E-214",
        "status": "WAITING_FOR_WHEEL_UP",
        "gate1_token": "token-1",
    }
    sfn = FakeSfn()

    result = handler(
        {},
        None,
        fetch_json=fetcher_factory([fog1, fog2], [], []),
        table=FakeTable([watch]),
        sfn=sfn,
        now_fn=lambda: NOW,
    )

    assert result["gate1_released"] == 0
    assert sfn.calls == []


def test_opensky_callsign_proxy_can_release_gate1_with_explicit_provenance() -> None:
    fog1 = metar_record(
        "VIDP", NOW - timedelta(hours=1), "METAR VIDP 180530Z 00000KT 0200 R28/0300 FG 11/11 Q1018"
    )
    fog2 = metar_record(
        "VIDP", NOW, "METAR VIDP 180630Z 00000KT 0150 R28/0250 FG 11/11 Q1018"
    )
    watch = {
        "GSI1PK": "WATCH#VIDP",
        "hold_id": "gh-test",
        "flight": "6E-214",
        "status": "WAITING_FOR_WHEEL_UP",
        "gate1_token": "token-1",
    }
    opensky = {
        "time": ts(NOW),
        "states": [["abc123", "IGO214  ", "India", 0, 0, 77.1, 28.5, 500, False, 200, 90, 0, None, 600, "1000", False, 0]],
    }
    sfn = FakeSfn()

    result = handler(
        {},
        None,
        fetch_json=fetcher_factory([fog1, fog2], [], [], opensky),
        table=FakeTable([watch]),
        sfn=sfn,
        now_fn=lambda: NOW,
    )

    assert result["gate1_released"] == 1
    output = sfn.calls[0]["output"]
    assert output["telemetry_source"] == "LIVE_OPENSKY_CALLSIGN_PROXY"
    assert output["callsign_proxy"] == "IGO214"


def test_opensky_callsign_mapping_and_state_parsing() -> None:
    assert opensky_callsign_for_flight("6E-214") == "IGO214"
    assert opensky_callsign_for_flight("AI-504") == "AIC504"
    assert opensky_callsign_for_flight("ZZ-999") is None
    states = {
        "states": [
            ["x", "IGO214 ", "India", 0, 0, 0, 0, 0, False, 0, 0, 0, None, 0, "", False, 0],
            ["y", "AIC504 ", "India", 0, 0, 0, 0, 0, True, 0, 0, 0, None, 0, "", False, 0],
        ]
    }
    assert opensky_airborne_callsigns(states) == {"IGO214"}


def test_ingest_returns_error_summary_without_writing_when_noaa_unavailable() -> None:
    def failing_fetch(url: str) -> Any:
        if "aviationweather.gov/api/data/metar" in url:
            raise TimeoutError("AWC timeout")
        return []

    result = handler({}, None, fetch_json=failing_fetch, table=FakeTable(), sfn=FakeSfn(), now_fn=lambda: NOW)

    assert result["status"] == "error"
    assert result["snapshots_written"] == 0
    assert "AWC" in result["error"]


def test_open_meteo_airport_coordinates_are_correct_for_patna_and_kolkata() -> None:
    assert AIRPORT_COORDS["VEPT"][0] == pytest.approx(25.5913, abs=0.05)
    assert AIRPORT_COORDS["VECC"][0] == pytest.approx(22.6547, abs=0.05)


def test_opensky_query_is_bounded_to_indian_airspace() -> None:
    assert "lamin=" in OPENSKY_STATES_URL
    assert "lomin=" in OPENSKY_STATES_URL
    assert "lamax=" in OPENSKY_STATES_URL
    assert "lomax=" in OPENSKY_STATES_URL

def test_metar_history_fetch_splits_batches_to_avoid_awc_result_cap() -> None:
    from handler import TRACKED_AIRPORTS, _fetch_metar_records

    all_records = []
    for airport_index, icao in enumerate(TRACKED_AIRPORTS):
        for obs_index in range(48):
            all_records.append(
                {
                    "icaoId": icao,
                    "obsTime": 1_000_000 + airport_index * 10_000 + obs_index,
                    "rawOb": f"METAR {icao} 180000Z 00000KT 2000 BR 10/08 Q1018",
                }
            )

    requested_batch_sizes: list[int] = []

    def capped_fetch(url: str) -> list[dict[str, Any]]:
        from urllib.parse import parse_qs, urlparse

        ids = parse_qs(urlparse(url).query)["ids"][0].split(",")
        requested_batch_sizes.append(len(ids))
        matching = [record for record in all_records if record["icaoId"] in ids]
        return matching[:400]

    records = _fetch_metar_records(capped_fetch)

    assert len(records) == len(all_records)
    assert {record["icaoId"] for record in records} == set(TRACKED_AIRPORTS)
    assert requested_batch_sizes
    assert max(requested_batch_sizes) <= 4


def test_gate1_skips_demo_mode_watches() -> None:
    recovered1 = metar_record(
        "VIDP", NOW - timedelta(hours=1), "METAR VIDP 180530Z 24004KT 0800 BR 14/12 Q1018"
    )
    recovered2 = metar_record(
        "VIDP", NOW, "METAR VIDP 180630Z 24004KT 0900 BR 15/12 Q1018"
    )
    demo_watch = {
        "PK": "HOLD#gh-demo",
        "SK": "META",
        "GSI1PK": "WATCH#VIDP",
        "hold_id": "gh-demo",
        "flight": "6E-214",
        "status": "WAITING_FOR_WHEEL_UP",
        "gate1_token": "demo-token",
        "demo_mode": True,
    }
    live_watch = {
        "PK": "HOLD#gh-live",
        "SK": "META",
        "GSI1PK": "WATCH#VIDP",
        "hold_id": "gh-live",
        "flight": "6E-214",
        "status": "WAITING_FOR_WHEEL_UP",
        "gate1_token": "live-token",
        "demo_mode": False,
    }
    sfn = FakeSfn()

    result = handler(
        {},
        None,
        fetch_json=fetcher_factory([recovered1, recovered2], [], []),
        table=FakeTable([demo_watch, live_watch]),
        sfn=sfn,
        now_fn=lambda: NOW,
    )

    assert result["gate1_released"] == 1
    assert [call["taskToken"] for call in sfn.calls] == ["live-token"]


def test_run_ingest_uses_batch_writer_when_available() -> None:
    class BatchTable(FakeTable):
        def __init__(self) -> None:
            super().__init__()
            self.batch_used = False
            self.overwrite_pkeys: list[str] | None = None

        def batch_writer(self, overwrite_by_pkeys: list[str] | None = None):
            table = self
            table.batch_used = True
            table.overwrite_pkeys = overwrite_by_pkeys

            class _Ctx:
                def __enter__(self_inner):
                    return table

                def __exit__(self_inner, *exc: Any) -> bool:
                    return False

            return _Ctx()

    rec = metar_record("VIDP", NOW, "METAR VIDP 180630Z 24004KT 0900 BR 15/12 Q1018")
    table = BatchTable()

    result = handler({}, None, fetch_json=fetcher_factory([rec], [], []), table=table, sfn=FakeSfn(), now_fn=lambda: NOW)

    assert result["status"] == "ok"
    assert result["snapshots_written"] == 1
    assert table.batch_used is True
    assert table.overwrite_pkeys == ["PK", "SK"]


