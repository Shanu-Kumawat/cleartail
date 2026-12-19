"""Scheduled NOAA METAR/TAF + Open-Meteo ingest Lambda.

Owner: Person 1 (Core Physics Engine & Live Ingest)
Triggered every 15 minutes by EventBridge Scheduler.

The Lambda is deliberately thin orchestration around the pure engine: fetch raw
aviation evidence, preserve provenance, write snapshots, and release Gate 1 only
when recovery evidence is explicit.
"""

from __future__ import annotations

import json
import os
import re
import urllib.request
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Callable, Iterable, Sequence
from zoneinfo import ZoneInfo

from cleartail_engine.fog import estimate_fog_lift, parse_open_meteo_hourly
from cleartail_engine.models import WeatherPoint
from cleartail_engine.noaa import (
    merge_observed_and_forecast,
    weather_points_from_noaa_metars,
    weather_points_from_noaa_taf,
)
from cleartail_engine.ops_profiles import TRACKED_AIRPORTS, airport_ops_profile
from cleartail_engine.queue_model import assess_runway_queue, weather_point_at

IST = ZoneInfo("Asia/Kolkata")
LVP_THRESHOLD_M = 550
TTL_HOURS = 48

AWC_BASE = "https://aviationweather.gov/api/data"
AWC_METAR_BATCH_SIZE = 4
OPENSKY_STATES_URL = "https://opensky-network.org/api/states/all?lamin=5&lomin=65&lamax=38&lomax=98"
USER_AGENT = "ClearTail/1.0 hackathon prototype (contact: cleartail-demo)"

# Approximate airport coordinates. NOAA response coordinates are preferred when
# present; these are only a fallback for the batched Open-Meteo request.
AIRPORT_COORDS = {
    "VIDP": (28.5665, 77.1031),
    "VILK": (26.7606, 80.8893),
    "VIAR": (31.7096, 74.7973),
    "VIJP": (26.8242, 75.8122),
    "VEPT": (25.5913, 85.0880),
    "VOBL": (13.1986, 77.7066),
    "VABB": (19.0896, 72.8656),
    "VOHS": (17.2403, 78.4294),
    "VOGO": (15.3808, 73.8314),
    "VOMM": (12.9941, 80.1709),
    "VECC": (22.6547, 88.4467),
}

IATA_TO_ICAO_AIRLINE = {
    "6E": "IGO",  # IndiGo
    "AI": "AIC",  # Air India
    "IX": "AXB",  # Air India Express
    "QP": "AKJ",  # Akasa Air
    "SG": "SEJ",  # SpiceJet
    "UK": "VTI",  # Vistara (legacy flight numbers may still appear in replays)
    "G8": "GOW",  # Go First / historical rotations
}


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _http_json(url: str) -> Any:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=12) as response:  # noqa: S310 - public HTTPS APIs
        return json.loads(response.read().decode("utf-8"))


def _default_table() -> Any:
    import boto3  # imported lazily so engine/local tests do not need boto3

    return boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])


def _default_sfn() -> Any:
    import boto3  # imported lazily so engine/local tests do not need boto3

    return boto3.client("stepfunctions")


def _ddb_safe(value: Any) -> Any:
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, list):
        return [_ddb_safe(item) for item in value]
    if isinstance(value, tuple):
        return [_ddb_safe(item) for item in value]
    if isinstance(value, dict):
        return {key: _ddb_safe(item) for key, item in value.items() if item is not None}
    return value


def _without_none(item: dict[str, Any]) -> dict[str, Any]:
    return {key: _ddb_safe(value) for key, value in item.items() if value is not None}


def _metar_url(hours: int | None = 24, airports: Sequence[str] = TRACKED_AIRPORTS) -> str:
    ids = ",".join(airports)
    suffix = f"&hours={hours}" if hours else ""
    return f"{AWC_BASE}/metar?ids={ids}&format=json&taf=false{suffix}"


def _taf_url() -> str:
    ids = ",".join(TRACKED_AIRPORTS)
    return f"{AWC_BASE}/taf?ids={ids}&format=json"


def _open_meteo_url(airports: Sequence[str], coords: dict[str, tuple[float, float]]) -> str:
    latitudes = ",".join(str(coords[icao][0]) for icao in airports)
    longitudes = ",".join(str(coords[icao][1]) for icao in airports)
    return (
        "https://api.open-meteo.com/v1/forecast"
        f"?latitude={latitudes}&longitude={longitudes}"
        "&hourly=temperature_2m,dew_point_2m,relative_humidity_2m,wind_speed_10m,"
        "shortwave_radiation,direct_radiation"
        "&wind_speed_unit=kn&timeformat=unixtime&forecast_days=2"
    )


def _fetch_metar_records(fetch_json: Callable[[str], Any]) -> list[dict[str, Any]]:
    last_error: Exception | None = None
    for hours in (24, 12, None):
        try:
            records: list[dict[str, Any]] = []
            malformed = False
            for start in range(0, len(TRACKED_AIRPORTS), AWC_METAR_BATCH_SIZE):
                airports = TRACKED_AIRPORTS[start : start + AWC_METAR_BATCH_SIZE]
                payload = fetch_json(_metar_url(hours, airports))
                if not isinstance(payload, list):
                    malformed = True
                    break
                records.extend(item for item in payload if isinstance(item, dict))
            if malformed:
                return []
            deduped: dict[tuple[Any, Any, Any, Any], dict[str, Any]] = {}
            for item in records:
                key = (item.get("icaoId"), item.get("obsTime"), item.get("reportTime"), item.get("rawOb"))
                deduped.setdefault(key, item)
            return list(deduped.values())
        except Exception as exc:  # AWC intermittently returns 5xx for broad 24h history requests
            last_error = exc
    raise RuntimeError(f"AWC METAR unavailable after fallback attempts: {last_error}")


def _safe_fetch(fetch_json: Callable[[str], Any], url: str, fallback: Any) -> Any:
    try:
        return fetch_json(url)
    except Exception:
        return fallback


def _coords_from_metars(records: Iterable[dict[str, Any]]) -> dict[str, tuple[float, float]]:
    coords: dict[str, tuple[float, float]] = {}
    for record in records:
        icao = str(record.get("icaoId", "")).upper()
        lat = record.get("lat")
        lon = record.get("lon")
        if icao and isinstance(lat, (int, float)) and isinstance(lon, (int, float)):
            coords[icao] = (float(lat), float(lon))
    for icao, fallback in AIRPORT_COORDS.items():
        coords.setdefault(icao, fallback)
    return coords


def _open_meteo_rows_by_airport(payload: Any, airports: Sequence[str]) -> dict[str, list[dict[str, Any]]]:
    if isinstance(payload, list):
        return {
            airport: parse_open_meteo_hourly(item)
            for airport, item in zip(airports, payload, strict=False)
            if isinstance(item, dict)
        }
    if isinstance(payload, dict) and airports:
        return {airports[0]: parse_open_meteo_hourly(payload)}
    return {}


def _nearest_open_meteo_fields(rows: Sequence[dict[str, Any]], now: datetime) -> dict[str, Any]:
    if not rows:
        return {}
    now_ts = now.timestamp()
    future = [row for row in rows if isinstance(row.get("time"), (int, float)) and row["time"] >= now_ts]
    row = future[0] if future else rows[-1]
    temp = row.get("temperature_2m")
    dewpoint = row.get("dew_point_2m")
    spread = temp - dewpoint if isinstance(temp, (int, float)) and isinstance(dewpoint, (int, float)) else None
    return {
        "open_meteo_direct_radiation_wm2": row.get("direct_radiation"),
        "open_meteo_shortwave_radiation_wm2": row.get("shortwave_radiation"),
        "open_meteo_dewpoint_spread_c": spread,
        "open_meteo_wind_speed_kt": row.get("wind_speed_10m"),
    }


def _snapshot_item(
    icao: str,
    point: WeatherPoint,
    now: datetime,
    *,
    fog_lift_time: datetime | None,
    fog_lift_basis: str | None,
    fog_lift_confidence: str | None,
    fog_lift_visibility_m: int | None,
    open_meteo_fields: dict[str, Any],
) -> dict[str, Any] | None:
    visibility = point.operational_visibility_m
    if visibility is None:
        return None
    age_min = max(0, round((now - point.time_utc).total_seconds() / 60))
    fog_lift_ist = fog_lift_time.astimezone(IST).strftime("%H:%M IST") if fog_lift_time else None
    item = {
        "PK": f"AIRPORT#{icao}",
        "SK": f"TS#{point.time_utc.isoformat()}",
        "observation_time_utc": point.time_utc.isoformat(),
        "ingested_at": now.isoformat(),
        "ttl": int((now + timedelta(hours=TTL_HOURS)).timestamp()),
        "raw_metar": point.raw_metar,
        "rvr_m": visibility,
        "measured_rvr_m": point.rvr_m,
        "visibility_m": point.visibility_m,
        "operational_visibility_m": visibility,
        "rvr_source": point.visibility_source,
        "lvp_active": visibility < LVP_THRESHOLD_M,
        "metar_age_min": age_min,
        "weather_codes": list(point.weather_codes),
        "temp_c": point.temp_c,
        "dewpoint_c": point.dewpoint_c,
        "wind_speed_kt": point.wind_speed_kt,
        "fog_lift_ist": fog_lift_ist,
        "fog_lift_basis": fog_lift_basis,
        "fog_lift_confidence": fog_lift_confidence,
        "fog_lift_time_utc": fog_lift_time.isoformat() if fog_lift_time else None,
        "fog_lift_visibility_m": fog_lift_visibility_m,
        "source": point.source,
        **open_meteo_fields,
    }
    return _without_none(item)


def opensky_callsign_for_flight(flight: str) -> str | None:
    """Map an IATA flight number to an ICAO ATC callsign proxy.

    This is a callsign proxy, not tail telemetry: airline operations systems do
    not expose actual tail assignments publicly, and OpenSky does not provide a
    callsign query filter in its anonymous API.
    """
    match = re.fullmatch(r"\s*([A-Z0-9]{2})[-\s]?(\d+[A-Z]?)\s*", flight.upper())
    if not match:
        return None
    airline = IATA_TO_ICAO_AIRLINE.get(match.group(1))
    if not airline:
        return None
    return f"{airline}{match.group(2)}"


def opensky_airborne_callsigns(payload: dict[str, Any]) -> set[str]:
    airborne: set[str] = set()
    for row in payload.get("states") or []:
        if not isinstance(row, list) or len(row) < 9:
            continue
        callsign = str(row[1] or "").strip().upper()
        on_ground = row[8]
        if callsign and on_ground is False:
            airborne.add(callsign)
    return airborne


def _active_watches(table: Any, airports: Sequence[str]) -> list[dict[str, Any]]:
    watches: list[dict[str, Any]] = []
    for icao in airports:
        try:
            response = table.query(
                IndexName="GSI1",
                KeyConditionExpression="GSI1PK = :pk",
                ExpressionAttributeValues={":pk": f"WATCH#{icao}"},
            )
        except Exception:
            continue
        for item in response.get("Items", []):
            if item.get("demo_mode") is True:
                continue
            if item.get("gate1_token") and item.get("status") == "WAITING_FOR_WHEEL_UP":
                item = dict(item)
                item.setdefault("upstream_airport", icao)
                watches.append(item)
    return watches


def _observed_recovery_confirmed(
    observed: Sequence[WeatherPoint],
    now: datetime,
    *,
    threshold_m: int = LVP_THRESHOLD_M,
    minimum_spacing_min: int = 20,
    maximum_age_min: int = 90,
) -> bool:
    points = [
        point
        for point in sorted(observed, key=lambda item: item.time_utc)
        if point.operational_visibility_m is not None and point.time_utc <= now
    ]
    if len(points) < 2:
        return False
    latest = points[-1]
    previous = points[-2]
    if (now - latest.time_utc).total_seconds() > maximum_age_min * 60:
        return False
    if (latest.time_utc - previous.time_utc).total_seconds() < minimum_spacing_min * 60:
        return False
    return (
        latest.operational_visibility_m >= threshold_m
        and previous.operational_visibility_m >= threshold_m
    )


def _residual_wait_minutes(icao: str, timeline: Sequence[WeatherPoint], now: datetime) -> int:
    try:
        assessment = assess_runway_queue(
            timeline,
            airport_ops_profile(icao),
            now,
            step_minutes=15,
            horizon_hours=8,
            include_uncertainty=False,
        )
        return assessment.wait_minutes
    except Exception:
        return 0


def _release_active_watches(
    *,
    table: Any,
    sfn: Any,
    fetch_json: Callable[[str], Any],
    airports: Sequence[str],
    timelines: dict[str, list[WeatherPoint]],
    observed_by_airport: dict[str, list[WeatherPoint]],
    now: datetime,
) -> tuple[int, list[dict[str, Any]]]:
    watches = _active_watches(table, airports)
    if not watches:
        return 0, []

    callsigns = {
        callsign
        for watch in watches
        for callsign in [opensky_callsign_for_flight(str(watch.get("flight", "")))]
        if callsign
    }
    airborne: set[str] = set()
    if callsigns and os.environ.get("ENABLE_OPENSKY_PROXY", "true").lower() != "false":
        payload = _safe_fetch(fetch_json, OPENSKY_STATES_URL, {"states": []})
        if isinstance(payload, dict):
            airborne = opensky_airborne_callsigns(payload)

    released = 0
    failures: list[dict[str, Any]] = []
    for watch in watches:
        icao = str(watch.get("upstream_airport") or "VIDP").upper()
        observed = observed_by_airport.get(icao, [])
        timeline = timelines.get(icao, observed)
        active = weather_point_at(timeline, now) if timeline else None
        current_visibility = active.operational_visibility_m if active else None

        telemetry_source = None
        recovery_basis = None
        callsign_proxy = None
        if _observed_recovery_confirmed(observed, now):
            telemetry_source = "LIVE_METAR_RECOVERY"
            recovery_basis = "TWO_SUCCESSIVE_OPERATIONAL_REPORTS"
        else:
            candidate = opensky_callsign_for_flight(str(watch.get("flight", "")))
            if candidate and candidate in airborne:
                telemetry_source = "LIVE_OPENSKY_CALLSIGN_PROXY"
                recovery_basis = "CALLSIGN_AIRBORNE_PROXY_NOT_TAIL_CONFIRMED"
                callsign_proxy = candidate

        if telemetry_source is None:
            continue

        output = {
            "projected_delay_min": _residual_wait_minutes(icao, timeline, now),
            "rvr_m": current_visibility,
            "telemetry_source": telemetry_source,
            "recovery_basis": recovery_basis,
            "upstream_airport": icao,
            "observed_at_utc": active.time_utc.isoformat() if active else None,
            "hold_id": watch.get("hold_id"),
            "flight": watch.get("flight"),
        }
        if callsign_proxy:
            output["callsign_proxy"] = callsign_proxy
        try:
            sfn.send_task_success(taskToken=watch["gate1_token"], output=json.dumps(_without_none(output), default=str))
            released += 1
        except Exception as exc:
            failures.append({"hold_id": watch.get("hold_id"), "error": str(exc)})
    return released, failures


def run_ingest(
    *,
    fetch_json: Callable[[str], Any],
    table: Any,
    sfn: Any,
    now: datetime,
) -> dict[str, Any]:
    metar_records = _fetch_metar_records(fetch_json)
    observed_by_airport = weather_points_from_noaa_metars(metar_records)

    taf_records = _safe_fetch(fetch_json, _taf_url(), [])
    forecast_by_airport: dict[str, list[WeatherPoint]] = {}
    if isinstance(taf_records, list):
        for record in taf_records:
            if not isinstance(record, dict):
                continue
            icao = str(record.get("icaoId", "")).upper()
            if icao:
                forecast_by_airport[icao] = weather_points_from_noaa_taf(record)

    observed_airports = [icao for icao in TRACKED_AIRPORTS if icao in observed_by_airport]
    coords = _coords_from_metars(metar_records)
    open_meteo_payload: Any = []
    if observed_airports:
        open_meteo_payload = _safe_fetch(fetch_json, _open_meteo_url(observed_airports, coords), [])
    open_meteo_by_airport = _open_meteo_rows_by_airport(open_meteo_payload, observed_airports)

    timelines: dict[str, list[WeatherPoint]] = {}
    items_to_write: list[dict[str, Any]] = []
    airports_written: list[str] = []
    for icao in observed_airports:
        observed = observed_by_airport[icao]
        forecast = forecast_by_airport.get(icao, [])
        timeline = merge_observed_and_forecast(observed, forecast)
        timelines[icao] = timeline
        open_rows = open_meteo_by_airport.get(icao, [])
        lift = estimate_fog_lift(timeline, now, open_meteo_hourly=open_rows)
        open_fields = _nearest_open_meteo_fields(open_rows, now)
        for point in observed:
            item = _snapshot_item(
                icao,
                point,
                now,
                fog_lift_time=lift.time_utc if lift else None,
                fog_lift_basis=lift.basis if lift else None,
                fog_lift_confidence=lift.confidence if lift else None,
                fog_lift_visibility_m=lift.operational_visibility_m if lift else None,
                open_meteo_fields=open_fields,
            )
            if item is None:
                continue
            items_to_write.append(item)
        airports_written.append(icao)

    snapshots_written = 0
    if items_to_write:
        if hasattr(table, "batch_writer"):
            with table.batch_writer(overwrite_by_pkeys=["PK", "SK"]) as batch:
                for item in items_to_write:
                    batch.put_item(Item=item)
                    snapshots_written += 1
        else:
            for item in items_to_write:
                table.put_item(Item=item)
                snapshots_written += 1

    gate1_released, gate1_failures = _release_active_watches(
        table=table,
        sfn=sfn,
        fetch_json=fetch_json,
        airports=observed_airports,
        timelines=timelines,
        observed_by_airport=observed_by_airport,
        now=now,
    )

    return {
        "status": "ok",
        "timestamp_utc": now.isoformat(),
        "airports_written": airports_written,
        "snapshots_written": snapshots_written,
        "gate1_released": gate1_released,
        "gate1_failures": gate1_failures,
        "sources": ["LIVE_NOAA", "LIVE_NOAA_TAF", "OPEN_METEO_HEURISTIC"],
    }


def _emit_ingest_log(result: dict[str, Any], now: datetime) -> None:
    """Emit structured JSON summary + CloudWatch EMF metrics for ingest observability."""
    ok = result.get("status") == "ok"
    payload = {
        "_aws": {
            "Timestamp": int(now.timestamp() * 1000),
            "CloudWatchMetrics": [
                {
                    "Namespace": "ClearTail",
                    "Dimensions": [["Service"]],
                    "Metrics": [
                        {"Name": "MetarIngestSuccessCount", "Unit": "Count"},
                        {"Name": "MetarIngestErrorCount", "Unit": "Count"},
                        {"Name": "MetarSnapshotsWritten", "Unit": "Count"},
                    ],
                }
            ],
        },
        "Service": "ClearTailMetarIngest",
        "MetarIngestSuccessCount": 1 if ok else 0,
        "MetarIngestErrorCount": 0 if ok else 1,
        "MetarSnapshotsWritten": int(result.get("snapshots_written", 0)),
        "status": result.get("status"),
        "airports_count": len(result.get("airports_written", [])),
        "gate1_released": int(result.get("gate1_released", 0)),
        "error": result.get("error"),
    }
    print(json.dumps(payload, default=str))


def handler(
    event: dict,
    context: object,
    *,
    fetch_json: Callable[[str], Any] | None = None,
    table: Any | None = None,
    sfn: Any | None = None,
    now_fn: Callable[[], datetime] | None = None,
) -> dict:
    del event, context
    fetch = fetch_json or _http_json
    now = (now_fn or _utc_now)()
    try:
        result = run_ingest(
            fetch_json=fetch,
            table=table or _default_table(),
            sfn=sfn or _default_sfn(),
            now=now,
        )
    except Exception as exc:
        result = {
            "status": "error",
            "timestamp_utc": now.isoformat(),
            "snapshots_written": 0,
            "gate1_released": 0,
            "error": str(exc),
        }
    _emit_ingest_log(result, now)
    return result
