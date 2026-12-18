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
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Mapping

from cleartail_engine.metar import is_lvp_active
from cleartail_engine.models import WeatherPoint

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
        temp_c=6,
        dewpoint_c=4,
        clear_raw_metar="VIDP 250000Z 24005KT 4000 BR SCT100 06/04 Q1019 NOSIG",
        clear_rvr_m=4000,
        meltdown_raw_metar="VIDP 190000Z 25003KT 0050 R28/0275 R27/0175 R29R/0150 R29L/0150 FG VV/// 11/11 Q1016 NOSIG",
        meltdown_rvr_m=150,
        meltdown_fog_lift_ist="11:30 IST",
    ),
    AirportProfile(
        icao="VILK",
        city="Lucknow",
        region="North Fog Belt",
        temp_c=13,
        dewpoint_c=12,
        clear_raw_metar="VILK 250000Z 30005KT 2000 BR FEW020 SCT100 13/12 Q1017 NOSIG",
        clear_rvr_m=2000,
        meltdown_raw_metar="VILK 182000Z 29008KT 0050 R27/0200 FG VV/// 11/11 Q1017 NOSIG",
        meltdown_rvr_m=200,
        meltdown_fog_lift_ist="06:30 IST",
    ),
    AirportProfile(
        icao="VIAR",
        city="Amritsar",
        region="North Fog Belt",
        temp_c=6,
        dewpoint_c=4,
        clear_raw_metar="VIAR 250000Z 27008KT 1700 R34/P2000 BR FEW030 SCT100 06/04 Q1019 BECMG 1500 BR",
        clear_rvr_m=2000,
        meltdown_raw_metar="VIAR 190000Z 00000KT 0000 R34/0100 R16/0075 FG VV/// 10/10 Q1017 NOSIG",
        meltdown_rvr_m=75,
        meltdown_fog_lift_ist="13:30 IST",
    ),
    AirportProfile(
        icao="VIJP",
        city="Jaipur",
        region="North Fog Belt",
        temp_c=8,
        dewpoint_c=1,
        clear_raw_metar="VIJP 250000Z VRB03KT 3500 HZ NSC 08/01 Q1020 NOSIG",
        clear_rvr_m=3500,
        meltdown_raw_metar="VIJP 190000Z 00000KT 3000 HZ NSC 12/07 Q1018 NOSIG",
        meltdown_rvr_m=3000,
        meltdown_fog_lift_ist=None,
    ),
    AirportProfile(
        icao="VEPT",
        city="Patna",
        region="North Fog Belt",
        temp_c=15,
        dewpoint_c=14,
        clear_raw_metar="VEPT 250000Z 00000KT 1500 R25/1900 R07/1700 BR FEW020 SCT100 15 /14 Q1016 NOSIG",
        clear_rvr_m=1700,
        meltdown_raw_metar="VEPT 190000Z 27006KT 0300 R25/1700 R07/1700 FG VV/// 13/12 Q101 6 BECMG 350 FG",
        meltdown_rvr_m=1700,
        meltdown_fog_lift_ist=None,
    ),
    AirportProfile(
        icao="VABB",
        city="Mumbai",
        region="West / Central",
        temp_c=22,
        dewpoint_c=16,
        clear_raw_metar="VABB 250000Z 05003KT 3000 HZ NSC 22/16 Q1014 NOSIG",
        clear_rvr_m=3000,
        meltdown_raw_metar="VABB 190000Z 13008KT 3000 FU NSC 23/09 Q1013 NOSIG",
        meltdown_rvr_m=3000,
        meltdown_fog_lift_ist=None,
    ),
    AirportProfile(
        icao="VOHS",
        city="Hyderabad",
        region="South / Coastal",
        temp_c=16,
        dewpoint_c=14,
        clear_raw_metar="VOHS 250000Z 16004KT 4000 BR FEW020 SCT100 16/14 Q1017 TEMPO 3000 BR",
        clear_rvr_m=4000,
        meltdown_raw_metar="VOHS 190000Z VRB02KT 3000 BR NSC 14/07 Q1017 NOSIG",
        meltdown_rvr_m=3000,
        meltdown_fog_lift_ist=None,
    ),
    AirportProfile(
        icao="VOBL",
        city="Bangalore",
        region="South / Coastal",
        temp_c=18,
        dewpoint_c=15,
        clear_raw_metar="VOBL 250000Z 06006KT 4000 BR FEW008 BKN080 18/15 Q1018 NOSIG",
        clear_rvr_m=4000,
        meltdown_raw_metar="VOBL 190000Z VRB02KT 1500 R09R/2000 R09L/2000 BR FEW008 13/13 Q1018 NOSIG",
        meltdown_rvr_m=2000,
        meltdown_fog_lift_ist=None,
    ),
    AirportProfile(
        icao="VOGO",
        city="Goa Dabolim",
        region="South / Coastal",
        temp_c=22,
        dewpoint_c=16,
        clear_raw_metar="VOGO 250000Z 07008KT 4000 HZ NSC 22/16 Q1012 NOSIG",
        clear_rvr_m=4000,
        meltdown_raw_metar="VOGO 190000Z 06004KT 3000 HZ NSC 20/12 Q1012 NOSIG",
        meltdown_rvr_m=3000,
        meltdown_fog_lift_ist=None,
    ),
    AirportProfile(
        icao="VOMM",
        city="Chennai",
        region="South / Coastal",
        temp_c=24,
        dewpoint_c=22,
        clear_raw_metar="VOMM 250000Z VRB02KT 2500 -RA BR SCT020 BKN080 24/22 Q1013 BECMG 1500 BR",
        clear_rvr_m=2500,
        meltdown_raw_metar="VOMM 190000Z VRB02KT 1500 BR FEW020 SCT100 23/21 Q1013 TEMPO 0800 FG",
        meltdown_rvr_m=1500,
        meltdown_fog_lift_ist=None,
    ),
    AirportProfile(
        icao="VECC",
        city="Kolkata",
        region="West / Central",
        temp_c=14,
        dewpoint_c=13,
        clear_raw_metar="VECC 250000Z 00000KT 1800 BR NSC 14/13 Q1016 BECMG 1500 BR",
        clear_rvr_m=1800,
        meltdown_raw_metar="VECC 190000Z 33003KT 2200 BR FEW100 17/15 Q1014 NOSIG",
        meltdown_rvr_m=2200,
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


def _parse_iso_utc(value: Any) -> datetime | None:
    if type(value) is not str or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _as_float(value: Any) -> float | None:
    if type(value) is bool:
        return None
    if type(value) in (int, float):
        return float(value)
    if isinstance(value, Decimal):
        return float(value)
    return None


def _weather_point_from_live_item(item: Mapping[str, Any]) -> WeatherPoint | None:
    stamp = _clean_text(item.get("observation_time_utc"), max_length=80)
    if stamp is None:
        sk = _clean_text(item.get("SK"), max_length=100)
        stamp = sk[3:] if sk and sk.startswith("TS#") else None
    observed_at = _parse_iso_utc(stamp)
    if observed_at is None:
        return None

    operational = _as_non_negative_int(item.get("operational_visibility_m"))
    scalar_rvr = _as_non_negative_int(item.get("rvr_m"))
    if operational is None:
        operational = scalar_rvr
    if operational is None:
        return None

    measured_rvr = _as_non_negative_int(item.get("measured_rvr_m"))
    visibility_source = _clean_text(item.get("rvr_source"), max_length=80)
    if visibility_source not in ("MEASURED_RVR", "PREVAILING_VISIBILITY_PROXY"):
        visibility_source = "MEASURED_RVR" if scalar_rvr is not None else "PREVAILING_VISIBILITY_PROXY"
    if measured_rvr is None and visibility_source == "MEASURED_RVR":
        measured_rvr = scalar_rvr

    visibility = _as_non_negative_int(item.get("visibility_m"))
    codes_raw = item.get("weather_codes")
    weather_codes = (
        tuple(str(code) for code in codes_raw if type(code) is str)
        if isinstance(codes_raw, list)
        else ()
    )
    source = _clean_text(item.get("source"), max_length=80) or "LIVE_NOAA"
    return WeatherPoint(
        time_utc=observed_at,
        operational_visibility_m=operational,
        visibility_source=visibility_source,
        raw_metar=_clean_text(item.get("raw_metar"), max_length=500) or "",
        rvr_m=measured_rvr,
        visibility_m=visibility,
        weather_codes=weather_codes,
        temp_c=_as_float(item.get("temp_c")),
        dewpoint_c=_as_float(item.get("dewpoint_c")),
        wind_speed_kt=_as_non_negative_int(item.get("wind_speed_kt")),
        forecast=bool(item.get("forecast", False)),
        source=source,
    )


def live_weather_timeline(icao: str, table: Any | None) -> list[WeatherPoint]:
    """Read recent live observations and append the latest TAF recovery point.

    DynamoDB stores observed METAR rows as `TS#...`; each row may carry the
    current TAF-derived recovery metadata written by `metar_ingest`. The queue
    model needs a future transition, so the newest valid recovery time is
    represented explicitly as a labelled forecast point (plus a persistence
    point) rather than silently treating the current METAR as a full-day forecast.
    """
    if table is None:
        return []
    try:
        response = table.query(
            KeyConditionExpression="PK = :pk",
            ExpressionAttributeValues={":pk": f"AIRPORT#{icao.upper()}"},
            ScanIndexForward=False,
            Limit=100,
        )
    except Exception:
        return []
    rows = response.get("Items") if isinstance(response, Mapping) else None
    if not isinstance(rows, list):
        return []

    lift_time: datetime | None = None
    lift_visibility: int | None = None
    lift_basis: str | None = None
    points: list[WeatherPoint] = []
    for item in reversed(rows):  # query is newest-first; model needs ascending time
        if not isinstance(item, Mapping) or not str(item.get("SK", "")).startswith("TS#"):
            continue
        point = _weather_point_from_live_item(item)
        if point is not None:
            points.append(point)
            # Recovery metadata describes the forecast as of that observation.
            # Reset it for every valid row so an older TAF recovery cannot leak
            # forward when the newest METAR/TAF cycle no longer supports it.
            lift_time = _parse_iso_utc(item.get("fog_lift_time_utc"))
            lift_visibility = (
                _as_non_negative_int(item.get("fog_lift_visibility_m"))
                if lift_time is not None
                else None
            )
            lift_basis = _clean_text(item.get("fog_lift_basis"), max_length=120)

    points.sort(key=lambda point: point.time_utc)
    if not points:
        return []
    if lift_time is not None and lift_time > points[-1].time_utc:
        visibility = lift_visibility if lift_visibility is not None and lift_visibility >= 550 else 800
        if lift_basis == "OPEN_METEO_SOLAR_MIXING_HEURISTIC":
            visibility_source = "OPEN_METEO_RECOVERY_PROXY"
            forecast_source = "OPEN_METEO_HEURISTIC"
        else:
            visibility_source = "TAF_RECOVERY_PROXY"
            forecast_source = "LIVE_NOAA_TAF"
        for offset_hours in (0, 2):
            points.append(
                WeatherPoint(
                    time_utc=lift_time + timedelta(hours=offset_hours),
                    operational_visibility_m=visibility,
                    visibility_source=visibility_source,
                    rvr_m=None,
                    visibility_m=visibility,
                    forecast=True,
                    source=forecast_source,
                )
            )
    return points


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
    # `metar_age_min` written by ingest is only accurate at ingest time. Prefer
    # the immutable observation timestamp so freshness never drifts between
    # scheduler invocations; use the stored field only for malformed rows.
    age_min = _iso_age_minutes(item.get("observation_time_utc") or item.get("SK"), now)
    if age_min is None:
        age_min = _as_non_negative_int(item.get("metar_age_min"))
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
