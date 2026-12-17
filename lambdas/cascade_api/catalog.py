"""Deterministic ClearTail airport / flight catalog and replay fixtures.

Owner: Person 3 (Strands Agent, Cedar & Polly Voice)

This module is the offline, deterministic data layer behind `/v1/airports` and
`/v1/cascade`. It loads Person 1's replay fixtures from the shared Lambda layer
(`cleartail_fixtures`) or the local `contracts/fixtures/` directory, falls back
to built-in replay profiles only when a fixture file is unavailable, and marks
every record with an explicit provenance label (`LIVE_NOAA` or
`REPLAY_ARCHIVE`). It never invents a live reading: missing live data is
reported as replay fallback, never as live telemetry.

No AWS SDK imports live here; DynamoDB access is passed in as an optional
table object and every failure degrades to labelled replay data.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Mapping

from cleartail_engine.metar import is_lvp_active

MODES = ("live", "delhi_meltdown", "clear_morning")
DEFAULT_MODE = "delhi_meltdown"
DEFAULT_FLIGHT = "6E-214"
DEFAULT_MAX_BUDGET_INR = 4500
LVP_RVR_THRESHOLD_M = 550
DEFAULT_MELTDOWN_AGE_MIN = 12
DEFAULT_CLEAR_AGE_MIN = 8

_FLIGHT_RE = re.compile(r"^[A-Z0-9]{2,3}-[0-9]{1,4}$")
_ISO_Z_RE = re.compile(r"Z$")


@dataclass(frozen=True)
class AirportProfile:
    icao: str
    city: str
    region: str
    temp_c: int
    dewpoint_c: int
    clear_raw_metar: str
    clear_rvr_m: int
    meltdown_raw_metar: str
    meltdown_rvr_m: int
    meltdown_fog_lift_ist: str | None


@dataclass(frozen=True)
class HopSpec:
    airport: str
    scheduled_ist: str
    slack_min: int


@dataclass(frozen=True)
class FlightSpec:
    flight: str
    route: str
    tail_reg: str
    hops: tuple[HopSpec, ...]


@dataclass(frozen=True)
class AlternativeSpec:
    flight: str
    departure_ist: str
    fare_delta_inr: int
    upstream_origin: str


# Matches the 11 monitored Indian airports used by the web demo. The clear and
# meltdown values mirror the replay fixtures / contract fallback profiles and
# are always emitted with source=REPLAY_ARCHIVE unless mode=live reads a live
# row from DynamoDB.
AIRPORT_PROFILES: tuple[AirportProfile, ...] = (
    AirportProfile(
        icao="VIDP",
        city="Delhi IGI",
        region="North Fog Belt",
        temp_c=7,
        dewpoint_c=7,
        clear_raw_metar="VIDP 180330Z 29008KT 4000 HZ NSC 13/07 Q1017",
        clear_rvr_m=4000,
        meltdown_raw_metar="VIDP 180030Z 00000KT 0125 R28/0125N FG VV001 07/07 Q1018 NOSIG",
        meltdown_rvr_m=125,
        meltdown_fog_lift_ist="10:45 IST",
    ),
    AirportProfile(
        icao="VILK",
        city="Lucknow",
        region="North Fog Belt",
        temp_c=6,
        dewpoint_c=6,
        clear_raw_metar="VILK 180330Z 28006KT 3500 HZ NSC 12/07 Q1017",
        clear_rvr_m=3500,
        meltdown_raw_metar="VILK 180030Z 00000KT 0175 R27/0175N FG VV001 06/06 Q1018",
        meltdown_rvr_m=175,
        meltdown_fog_lift_ist="11:15 IST",
    ),
    AirportProfile(
        icao="VIAR",
        city="Amritsar",
        region="North Fog Belt",
        temp_c=5,
        dewpoint_c=5,
        clear_raw_metar="VIAR 180330Z 30005KT 3000 HZ NSC 11/06 Q1018",
        clear_rvr_m=3000,
        meltdown_raw_metar="VIAR 180030Z 00000KT 0150 R34/0150N FG VV001 05/05 Q1019",
        meltdown_rvr_m=150,
        meltdown_fog_lift_ist="11:30 IST",
    ),
    AirportProfile(
        icao="VIJP",
        city="Jaipur",
        region="North Fog Belt",
        temp_c=9,
        dewpoint_c=8,
        clear_raw_metar="VIJP 180330Z 29006KT 5000 NSC 16/08 Q1016",
        clear_rvr_m=5000,
        meltdown_raw_metar="VIJP 180030Z 02003KT 0450 R27/0450N FG 09/08 Q1017",
        meltdown_rvr_m=450,
        meltdown_fog_lift_ist="09:45 IST",
    ),
    AirportProfile(
        icao="VEPT",
        city="Patna",
        region="North Fog Belt",
        temp_c=8,
        dewpoint_c=8,
        clear_raw_metar="VEPT 180330Z 27005KT 3200 HZ NSC 14/08 Q1016",
        clear_rvr_m=3200,
        meltdown_raw_metar="VEPT 180030Z 00000KT 0300 R25/0300N FG VV001 08/08 Q1017",
        meltdown_rvr_m=300,
        meltdown_fog_lift_ist="10:30 IST",
    ),
    AirportProfile(
        icao="VABB",
        city="Mumbai",
        region="West / Central",
        temp_c=25,
        dewpoint_c=18,
        clear_raw_metar="VABB 180330Z 31008KT 6000 NSC 26/18 Q1014",
        clear_rvr_m=6000,
        meltdown_raw_metar="VABB 180030Z 32007KT 6000 NSC 25/18 Q1014",
        meltdown_rvr_m=6000,
        meltdown_fog_lift_ist=None,
    ),
    AirportProfile(
        icao="VOHS",
        city="Hyderabad",
        region="South / Coastal",
        temp_c=22,
        dewpoint_c=14,
        clear_raw_metar="VOHS 180330Z 09006KT 6000 NSC 22/14 Q1016",
        clear_rvr_m=6000,
        meltdown_raw_metar="VOHS 180030Z 09006KT 6000 NSC 22/14 Q1016",
        meltdown_rvr_m=6000,
        meltdown_fog_lift_ist=None,
    ),
    AirportProfile(
        icao="VOBL",
        city="Bangalore",
        region="South / Coastal",
        temp_c=24,
        dewpoint_c=13,
        clear_raw_metar="VOBL 180330Z 08005KT 9999 FEW025 24/13 Q1015",
        clear_rvr_m=10000,
        meltdown_raw_metar="VOBL 180030Z 08005KT 9999 FEW025 24/13 Q1015",
        meltdown_rvr_m=10000,
        meltdown_fog_lift_ist=None,
    ),
    AirportProfile(
        icao="VOGO",
        city="Goa Dabolim",
        region="South / Coastal",
        temp_c=27,
        dewpoint_c=19,
        clear_raw_metar="VOGO 180330Z 29008KT 9999 FEW020 28/19 Q1013",
        clear_rvr_m=9999,
        meltdown_raw_metar="VOGO 180030Z 29006KT 8000 FEW020 27/19 Q1013",
        meltdown_rvr_m=8000,
        meltdown_fog_lift_ist=None,
    ),
    AirportProfile(
        icao="VOMM",
        city="Chennai",
        region="South / Coastal",
        temp_c=26,
        dewpoint_c=20,
        clear_raw_metar="VOMM 180330Z 06009KT 8000 SCT025 27/20 Q1014",
        clear_rvr_m=8000,
        meltdown_raw_metar="VOMM 180030Z 06008KT 7000 SCT025 26/20 Q1014",
        meltdown_rvr_m=7000,
        meltdown_fog_lift_ist=None,
    ),
    AirportProfile(
        icao="VECC",
        city="Kolkata",
        region="West / Central",
        temp_c=14,
        dewpoint_c=12,
        clear_raw_metar="VECC 180330Z 34006KT 4500 HZ NSC 19/12 Q1015",
        clear_rvr_m=4500,
        meltdown_raw_metar="VECC 180030Z 34004KT 0700 BR NSC 14/12 Q1016",
        meltdown_rvr_m=700,
        meltdown_fog_lift_ist=None,
    ),
)

AIRPORT_BY_ICAO: dict[str, AirportProfile] = {
    profile.icao: profile for profile in AIRPORT_PROFILES
}

FLIGHTS: dict[str, FlightSpec] = {
    "6E-214": FlightSpec(
        flight="6E-214",
        route="BLR -> GOI",
        tail_reg="VT-IJB",
        hops=(
            HopSpec("VIDP", "06:00", 0),
            HopSpec("VOHS", "08:40", 20),
            HopSpec("VOBL", "11:00", 0),
        ),
    ),
    "AI-504": FlightSpec(
        flight="AI-504",
        route="MAA -> PNQ",
        tail_reg="VT-EXN",
        hops=(
            HopSpec("VILK", "06:15", 0),
            HopSpec("VABB", "08:50", 25),
            HopSpec("VOMM", "11:20", 0),
        ),
    ),
    "UK-812": FlightSpec(
        flight="UK-812",
        route="BOM -> GOI",
        tail_reg="VT-TNA",
        hops=(
            HopSpec("VABB", "07:10", 0),
            HopSpec("VOBL", "09:20", 25),
            HopSpec("VABB", "11:45", 0),
        ),
    ),
}

# Candidate replacement flights. Upstream RVR and LVP-hub status are NOT stored
# here; they are derived from the current airport snapshots at request time so
# Cedar always evaluates fresh facts.
ALTERNATIVES: tuple[AlternativeSpec, ...] = (
    AlternativeSpec(
        flight="6E-519",
        departure_ist="11:45",
        fare_delta_inr=1900,
        upstream_origin="VILK",
    ),
    AlternativeSpec(
        flight="QP-1402",
        departure_ist="12:15",
        fare_delta_inr=2800,
        upstream_origin="VABB",
    ),
)

_FIXTURE_CACHE: dict[str, dict[str, Any]] = {}


def normalize_flight(value: Any) -> str:
    if type(value) is not str:
        raise ValueError("flight must be a string")
    cleaned = value.strip().upper()
    if not _FLIGHT_RE.match(cleaned):
        raise ValueError("flight must look like 6E-214")
    return cleaned


def normalize_mode(value: Any) -> str:
    if value is None or value == "":
        return DEFAULT_MODE
    if type(value) is not str:
        raise ValueError("mode must be a string")
    mode = value.strip().lower()
    if mode not in MODES:
        raise ValueError(f"mode must be one of {', '.join(MODES)}")
    return mode


def fixture_search_dirs() -> list[Path]:
    dirs: list[Path] = []
    env_dir = os.environ.get("CLEARTAIL_FIXTURES_DIR")
    if env_dir:
        dirs.append(Path(env_dir))
    try:
        spec = importlib.util.find_spec("cleartail_fixtures")
        if spec is not None and spec.submodule_search_locations:
            dirs.extend(Path(loc) for loc in spec.submodule_search_locations)
    except (ImportError, ValueError):
        pass
    dirs.append(Path(__file__).resolve().parents[2] / "contracts" / "fixtures")
    dirs.append(Path(__file__).resolve().parent / "fixtures")
    return dirs


def load_fixture(filename: str) -> dict[str, Any]:
    """Load a replay JSON fixture, returning {} when unavailable or malformed."""

    if filename in _FIXTURE_CACHE:
        return _FIXTURE_CACHE[filename]
    if "/" in filename or "\\" in filename or not filename.endswith(".json"):
        raise ValueError("invalid fixture filename")
    result: dict[str, Any] = {}
    for directory in fixture_search_dirs():
        path = directory / filename
        try:
            if not path.is_file():
                continue
            parsed = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(parsed, dict):
            result = parsed
            break
    _FIXTURE_CACHE[filename] = result
    return result


def _as_non_negative_int(value: Any) -> int | None:
    if type(value) is bool:
        return None
    if type(value) is int:
        return value if value >= 0 else None
    if isinstance(value, Decimal):
        if value == value.to_integral_value() and value >= 0:
            return int(value)
        return None
    if type(value) is str and value.strip().isdigit():
        return int(value.strip())
    return None


def _as_int(value: Any) -> int | None:
    if type(value) is bool:
        return None
    if type(value) is int:
        return value
    if isinstance(value, Decimal):
        if value == value.to_integral_value():
            return int(value)
        return None
    if type(value) is str:
        text = value.strip()
        if text and (text.isdigit() or (text[0] in "+-" and text[1:].isdigit())):
            return int(text)
    return None


def _clean_text(value: Any, *, max_length: int = 200) -> str | None:
    if type(value) is not str:
        return None
    if not value.strip() or len(value) > max_length:
        return None
    if any(ord(ch) < 32 for ch in value):
        return None
    return value


def _iso_age_minutes(raw_timestamp: Any, now: datetime) -> int | None:
    if type(raw_timestamp) is not str:
        return None
    text = raw_timestamp.strip()
    if text.startswith("TS#"):
        text = text[3:]
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(_ISO_Z_RE.sub("+00:00", text))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    delta = now.astimezone(timezone.utc) - parsed.astimezone(timezone.utc)
    minutes = int(delta.total_seconds() // 60)
    return max(0, minutes)


def _fixture_entry(filename: str, icao: str) -> dict[str, Any]:
    fixture = load_fixture(filename)
    airports = fixture.get("airports")
    if not isinstance(airports, dict):
        return {}
    entry = airports.get(icao)
    return entry if isinstance(entry, dict) else {}


def _replay_airport(
    profile: AirportProfile,
    *,
    mode: str,
) -> dict[str, Any]:
    if mode == "delhi_meltdown":
        entry = _fixture_entry("delhi_meltdown_replay.json", profile.icao)
        fixture_rvr = _as_non_negative_int(entry.get("rvr_m"))
        rvr_m = fixture_rvr if fixture_rvr is not None else profile.meltdown_rvr_m
        raw_metar = _clean_text(entry.get("raw_metar")) or profile.meltdown_raw_metar
        visibility_m = _as_non_negative_int(entry.get("visibility_m")) or rvr_m
        temp_c = _as_int(entry.get("temp_c"))
        dewpoint_c = _as_int(entry.get("dewpoint_c"))
        if "fog_lift_ist" in entry:
            fog_lift = _clean_text(entry.get("fog_lift_ist"))
        else:
            fog_lift = profile.meltdown_fog_lift_ist
        age_min = DEFAULT_MELTDOWN_AGE_MIN
    else:
        entry = _fixture_entry("clear_morning_replay.json", profile.icao)
        fixture_rvr = _as_non_negative_int(entry.get("rvr_m"))
        rvr_m = fixture_rvr if fixture_rvr is not None else profile.clear_rvr_m
        raw_metar = _clean_text(entry.get("raw_metar")) or profile.clear_raw_metar
        visibility_m = _as_non_negative_int(entry.get("visibility_m")) or rvr_m
        temp_c = _as_int(entry.get("temp_c"))
        dewpoint_c = _as_int(entry.get("dewpoint_c"))
        fog_lift = None
        age_min = DEFAULT_CLEAR_AGE_MIN

    return {
        "icao": profile.icao,
        "city": profile.city,
        "region": profile.region,
        "raw_metar": raw_metar,
        "rvr_m": rvr_m,
        "visibility_m": visibility_m,
        "lvp_active": is_lvp_active(rvr_m),
        "temp_c": temp_c if temp_c is not None else profile.temp_c,
        "dewpoint_c": dewpoint_c if dewpoint_c is not None else profile.dewpoint_c,
        "fog_lift_ist": fog_lift,
        "metar_age_min": age_min,
        "source": "REPLAY_ARCHIVE",
    }


def _live_airport(
    profile: AirportProfile,
    *,
    table: Any | None,
    now: datetime,
) -> dict[str, Any] | None:
    if table is None:
        return None
    try:
        response = table.query(
            KeyConditionExpression="PK = :pk",
            ExpressionAttributeValues={":pk": f"AIRPORT#{profile.icao}"},
            ScanIndexForward=False,
            Limit=1,
        )
    except Exception:
        return None
    items = response.get("Items") if isinstance(response, Mapping) else None
    if not isinstance(items, list) or not items or not isinstance(items[0], Mapping):
        return None
    item = items[0]

    rvr_m = _as_non_negative_int(item.get("rvr_m"))
    raw_metar = _clean_text(item.get("raw_metar"), max_length=500)
    if rvr_m is None or raw_metar is None:
        # Incomplete live row: fail back to labelled replay rather than guess.
        return None
    visibility_m = _as_non_negative_int(item.get("visibility_m"))
    temp_c = _as_int(item.get("temp_c"))
    dewpoint_c = _as_int(item.get("dewpoint_c"))
    age_min = _as_non_negative_int(item.get("metar_age_min"))
    if age_min is None:
        age_min = _iso_age_minutes(item.get("SK"), now)
    if age_min is None:
        age_min = 0
    lvp_raw = item.get("lvp_active")
    lvp_active = lvp_raw if type(lvp_raw) is bool else is_lvp_active(rvr_m)
    fog_lift = _clean_text(item.get("fog_lift_ist"))
    source_raw = item.get("source")
    source = (
        source_raw
        if source_raw in ("LIVE_NOAA", "REPLAY_ARCHIVE")
        else "LIVE_NOAA"
    )
    return {
        "icao": profile.icao,
        "city": profile.city,
        "region": profile.region,
        "raw_metar": raw_metar,
        "rvr_m": rvr_m,
        "visibility_m": visibility_m if visibility_m is not None else rvr_m,
        "lvp_active": lvp_active,
        "temp_c": temp_c if temp_c is not None else profile.temp_c,
        "dewpoint_c": dewpoint_c if dewpoint_c is not None else profile.dewpoint_c,
        "fog_lift_ist": fog_lift,
        "metar_age_min": age_min,
        "source": source,
    }


def list_airports(
    mode: str,
    *,
    table: Any | None = None,
    now: datetime | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Return the 11-airport snapshot list and provenance metadata."""

    normalized_mode = normalize_mode(mode)
    current = now or datetime.now(timezone.utc)

    if normalized_mode == "live":
        airports: list[dict[str, Any]] = []
        live_count = 0
        for profile in AIRPORT_PROFILES:
            live = _live_airport(profile, table=table, now=current)
            if live is not None:
                live_count += 1
                airports.append(live)
            else:
                airports.append(_replay_airport(profile, mode="clear_morning"))
        if live_count == len(AIRPORT_PROFILES):
            weather_source = "LIVE_NOAA"
            label = "LIVE_NOAA DynamoDB METAR snapshots"
        elif live_count == 0:
            weather_source = "REPLAY_ARCHIVE"
            label = (
                "REPLAY_ARCHIVE fallback (no live METAR snapshots in DynamoDB; "
                "clear-morning replay profile)"
            )
        else:
            weather_source = "MIXED_LIVE_AND_REPLAY"
            label = (
                f"{live_count}/{len(AIRPORT_PROFILES)} LIVE_NOAA snapshots from "
                f"DynamoDB; remaining {len(AIRPORT_PROFILES) - live_count} use "
                "REPLAY_ARCHIVE fallback"
            )
        meta = {
            "mode": normalized_mode,
            "weather_source": weather_source,
            "live_count": live_count,
            "data_source_label": label,
        }
        return airports, meta

    airports = [
        _replay_airport(profile, mode=normalized_mode)
        for profile in AIRPORT_PROFILES
    ]
    fixture_name = (
        "delhi_meltdown_replay.json"
        if normalized_mode == "delhi_meltdown"
        else "clear_morning_replay.json"
    )
    meta = {
        "mode": normalized_mode,
        "weather_source": "REPLAY_ARCHIVE",
        "live_count": 0,
        "data_source_label": (
            f"REPLAY_ARCHIVE (contracts/fixtures/{fixture_name} + curated "
            "11-airport replay profile)"
        ),
    }
    return airports, meta
