#!/usr/bin/env python3
"""Build ClearTail replay fixtures from archived IEM ASOS raw METAR CSV data.

The generated JSON is data, but all weather interpretation is delegated to the
unit-tested `cleartail_engine` parser and queue model. The script uses only the
Python standard library so it can run in the hackathon Lambda/build environment.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import urllib.parse
import urllib.request
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

# Allow direct execution from the repository without installing the package.
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from cleartail_engine.metar import parse_metar  # noqa: E402
from cleartail_engine.models import WeatherPoint  # noqa: E402
from cleartail_engine.ops_profiles import DEFAULT_AIRPORT_OPS  # noqa: E402
from cleartail_engine.queue_model import first_sustained_recovery  # noqa: E402

IST = ZoneInfo("Asia/Kolkata")
IEM_ENDPOINT = "https://mesonet.agron.iastate.edu/cgi-bin/request/asos.py"
TRACKED_AIRPORTS = list(DEFAULT_AIRPORT_OPS)
CITY_NAMES = {
    "VIDP": "Delhi IGI",
    "VILK": "Lucknow",
    "VIAR": "Amritsar",
    "VIJP": "Jaipur",
    "VEPT": "Patna",
    "VOBL": "Bengaluru",
    "VABB": "Mumbai",
    "VOHS": "Hyderabad",
    "VOGO": "Goa",
    "VOMM": "Chennai",
    "VECC": "Kolkata",
}


def fetch_iem_csv(stations: list[str], start_utc: str, end_utc: str) -> str:
    params = [
        ("station", ",".join(stations)),
        ("data", "all"),
        ("sts", start_utc),
        ("ets", end_utc),
        ("tz", "Etc/UTC"),
        ("format", "comma"),
        ("latlon", "yes"),
        ("elev", "no"),
        ("missing", "empty"),
        ("trace", "empty"),
        ("direct", "no"),
        ("report_type", "3"),
    ]
    url = IEM_ENDPOINT + "?" + urllib.parse.urlencode(params)
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "ClearTail hackathon prototype (archived METAR fixture generation)"},
    )
    return urllib.request.urlopen(request, timeout=180).read().decode("utf-8", "replace")


def read_iem_csv(text: str) -> list[dict[str, str]]:
    lines = [line for line in text.splitlines() if line and not line.startswith("#DEBUG")]
    return list(csv.DictReader(io.StringIO("\n".join(lines))))


def iso_z(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def build_airport_entry(rows: list[dict[str, str]], icao: str, scenario_time: datetime) -> dict:
    timeline: list[dict] = []
    points: list[WeatherPoint] = []
    lat = lon = None

    for row in sorted(rows, key=lambda item: item["valid"]):
        raw_metar = (row.get("metar") or "").strip()
        if not raw_metar:
            continue
        observed_at = datetime.strptime(row["valid"], "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)
        obs = parse_metar(raw_metar, reference_time=observed_at, source="REPLAY_ARCHIVE")
        if lat is None and row.get("lat"):
            lat = float(row["lat"])
            lon = float(row["lon"])
        point = WeatherPoint(
            time_utc=observed_at,
            operational_visibility_m=obs.operational_visibility_m,
            visibility_source=obs.operational_visibility_source,
            raw_metar=obs.raw_metar,
            rvr_m=obs.min_rvr_m,
            visibility_m=obs.visibility_m,
            weather_codes=obs.weather_codes,
            temp_c=obs.temp_c,
            dewpoint_c=obs.dewpoint_c,
            wind_speed_kt=obs.wind_speed_kt,
            source="REPLAY_ARCHIVE",
        )
        points.append(point)
        timeline.append(
            {
                "time_utc": iso_z(observed_at),
                "raw_metar": obs.raw_metar,
                "visibility_m": obs.visibility_m,
                "rvr_m": obs.min_rvr_m,
                "operational_visibility_m": obs.operational_visibility_m,
                "visibility_source": obs.operational_visibility_source,
                "weather_codes": list(obs.weather_codes),
                "temp_c": obs.temp_c,
                "dewpoint_c": obs.dewpoint_c,
                "wind_speed_kt": obs.wind_speed_kt,
                "source": "REPLAY_ARCHIVE",
            }
        )

    if not points:
        raise ValueError(f"no archived METAR rows for {icao}")

    current = points[0]
    for point in points:
        if point.time_utc <= scenario_time:
            current = point
        else:
            break

    operational = current.operational_visibility_m
    recovery = None
    if operational is not None and operational < 550:
        recovery_dt = first_sustained_recovery(points, after=scenario_time)
        if recovery_dt is not None:
            recovery = recovery_dt.astimezone(IST).strftime("%H:%M IST")

    return {
        "city": CITY_NAMES.get(icao, icao),
        "lat": lat,
        "lon": lon,
        # Backwards-compatible scalar snapshot fields used by the existing UI/API.
        "raw_metar": current.raw_metar,
        "rvr_m": operational if operational is not None else 9999,
        "visibility_m": current.visibility_m if current.visibility_m is not None else operational,
        "operational_visibility_m": operational,
        "rvr_source": current.visibility_source,
        "lvp_active": operational is not None and operational < 550,
        "temp_c": current.temp_c,
        "dewpoint_c": current.dewpoint_c,
        "wind_speed_kt": current.wind_speed_kt,
        "weather_codes": list(current.weather_codes),
        "snapshot_time_utc": iso_z(current.time_utc),
        "fog_lift_ist": recovery,
        "timeline": timeline,
    }


def rotations() -> dict:
    return {
        "6E-214": {
            "flight": "6E-214",
            "route": "BLR -> GOI",
            "tail_reg": "VT-IJB",
            "rotation_provenance": "PUBLISHED_ROTATION_MODEL",
            "hops": [
                {"airport": "VIDP", "scheduled_ist": "06:00", "turnaround_slack_min": 0},
                {"airport": "VOHS", "scheduled_ist": "08:40", "turnaround_slack_min": 20},
                {"airport": "VOBL", "scheduled_ist": "11:00", "turnaround_slack_min": 0},
            ],
        },
        "AI-504": {
            "flight": "AI-504",
            "route": "MAA -> PNQ",
            "tail_reg": "VT-EXN",
            "rotation_provenance": "PUBLISHED_ROTATION_MODEL",
            "hops": [
                {"airport": "VILK", "scheduled_ist": "06:15", "turnaround_slack_min": 0},
                {"airport": "VABB", "scheduled_ist": "08:50", "turnaround_slack_min": 25},
                {"airport": "VOMM", "scheduled_ist": "11:20", "turnaround_slack_min": 0},
            ],
        },
        "UK-812": {
            "flight": "UK-812",
            "route": "BOM -> GOI",
            "tail_reg": "VT-TNA",
            "rotation_provenance": "PUBLISHED_ROTATION_MODEL",
            "hops": [
                {"airport": "VABB", "scheduled_ist": "07:10", "turnaround_slack_min": 0},
                {"airport": "VOBL", "scheduled_ist": "09:20", "turnaround_slack_min": 25},
                {"airport": "VABB", "scheduled_ist": "11:45", "turnaround_slack_min": 0},
            ],
        },
        "QP-1402": {
            "flight": "QP-1402",
            "route": "BLR -> GOI",
            "tail_reg": "VT-QPJ",
            "rotation_provenance": "PUBLISHED_ROTATION_MODEL",
            "hops": [
                {"airport": "VABB", "scheduled_ist": "08:15", "turnaround_slack_min": 0},
                {"airport": "VOBL", "scheduled_ist": "12:15", "turnaround_slack_min": 0},
            ],
        },
    }


def build_fixture(rows: list[dict[str, str]], replay_id: str, label: str, service_date: str, scenario_time_utc: str) -> dict:
    scenario_time = datetime.fromisoformat(scenario_time_utc.replace("Z", "+00:00")).astimezone(timezone.utc)
    grouped = {icao: [] for icao in TRACKED_AIRPORTS}
    for row in rows:
        if row.get("station") in grouped:
            grouped[row["station"]].append(row)

    airports = {
        icao: build_airport_entry(grouped[icao], icao, scenario_time)
        for icao in TRACKED_AIRPORTS
    }
    return {
        "replay_id": replay_id,
        "label": label,
        "source": "REPLAY_ARCHIVE",
        "archive_source": "IEM_ASOS_GLOBAL_METAR_ARCHIVE",
        "service_date_ist": service_date,
        "scenario_time_utc": iso_z(scenario_time),
        "generated_at_utc": iso_z(datetime.now(timezone.utc)),
        "assumptions": {
            "queue_model": "deterministic fluid departure queue using archived stepwise METAR observations",
            "capacity_curve": {
                "lt_50m": 0.0,
                "lt_175m": 0.15,
                "lt_300m": 0.45,
                "lt_550m": 0.65,
                "lt_1000m": 0.85,
                "gte_1000m": 1.0,
            },
            "demand_banks_ist": {
                "05_00_to_09_59": 1.0,
                "10_00_to_17_59": 0.75,
                "18_00_to_22_59": 0.55,
                "23_00_to_04_59": 0.3,
            },
            "uncertainty_method": "capacity +/-20 percent with inverse demand sensitivity",
            "honesty_note": "Airport capacities/demand are calibration assumptions, not official ATC capacities. Rotations are published-model fixtures, not live airline assignments.",
        },
        "ops_profiles": {
            icao: asdict(profile)
            for icao, profile in DEFAULT_AIRPORT_OPS.items()
        },
        "airports": airports,
        "rotations": rotations(),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input-csv", type=Path, help="cached IEM CSV; fetched when omitted")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--replay-id", required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--service-date", required=True)
    parser.add_argument("--scenario-time", required=True)
    parser.add_argument("--start", help="IEM start timestamp, required when fetching")
    parser.add_argument("--end", help="IEM end timestamp, required when fetching")
    args = parser.parse_args()

    if args.input_csv:
        csv_text = args.input_csv.read_text(encoding="utf-8")
    else:
        if not args.start or not args.end:
            raise SystemExit("--start and --end are required when --input-csv is omitted")
        csv_text = fetch_iem_csv(TRACKED_AIRPORTS, args.start, args.end)

    fixture = build_fixture(
        read_iem_csv(csv_text),
        replay_id=args.replay_id,
        label=args.label,
        service_date=args.service_date,
        scenario_time_utc=args.scenario_time,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(fixture, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {args.output} ({len(json.dumps(fixture))} bytes)")


if __name__ == "__main__":
    main()
