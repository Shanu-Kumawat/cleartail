"""Fog-recovery estimation helpers.

TAF persistence is the primary aviation evidence. Open-Meteo solar/dewpoint/wind
is used only as a clearly-labelled low-confidence fallback heuristic, never as
an exact fog-lift promise.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Sequence

from .models import WeatherPoint
from .queue_model import first_sustained_recovery, weather_point_at


@dataclass(frozen=True)
class FogLiftEstimate:
    time_utc: datetime
    basis: str
    confidence: str
    supporting_factors: tuple[str, ...] = ()
    operational_visibility_m: int | None = None


def _utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def parse_open_meteo_hourly(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Normalize Open-Meteo hourly arrays into row dictionaries."""
    hourly = payload.get("hourly", {}) if isinstance(payload, dict) else {}
    times = hourly.get("time", []) if isinstance(hourly, dict) else []
    rows: list[dict[str, Any]] = []
    keys = [
        "temperature_2m",
        "dew_point_2m",
        "relative_humidity_2m",
        "wind_speed_10m",
        "shortwave_radiation",
        "direct_radiation",
        "diffuse_radiation",
    ]
    for index, timestamp in enumerate(times):
        row: dict[str, Any] = {"time": timestamp}
        for key in keys:
            values = hourly.get(key)
            if isinstance(values, list) and index < len(values):
                row[key] = values[index]
        rows.append(row)
    return rows


def _open_meteo_recovery(rows: Sequence[dict[str, Any]], now: datetime) -> FogLiftEstimate | None:
    now_ts = _utc(now).timestamp()
    for row in rows:
        timestamp = row.get("time")
        if not isinstance(timestamp, (int, float)) or timestamp <= now_ts:
            continue
        direct = row.get("direct_radiation")
        if not isinstance(direct, (int, float)) or direct < 100:
            continue
        temp = row.get("temperature_2m")
        dewpoint = row.get("dew_point_2m")
        dewpoint_spread = temp - dewpoint if isinstance(temp, (int, float)) and isinstance(dewpoint, (int, float)) else 0
        wind = row.get("wind_speed_10m")
        wind_support = isinstance(wind, (int, float)) and wind >= 4
        if dewpoint_spread >= 1.5 or wind_support:
            factors = [f"direct_radiation={round(direct)}W/m2"]
            if dewpoint_spread:
                factors.append(f"dewpoint_spread={dewpoint_spread:.1f}C")
            if isinstance(wind, (int, float)):
                factors.append(f"wind={wind:.1f}kt")
            return FogLiftEstimate(
                time_utc=datetime.fromtimestamp(timestamp, timezone.utc),
                basis="OPEN_METEO_SOLAR_MIXING_HEURISTIC",
                confidence="LOW",
                supporting_factors=tuple(factors),
            )
    return None


def estimate_fog_lift(
    timeline: Sequence[WeatherPoint],
    now: datetime,
    *,
    open_meteo_hourly: Sequence[dict[str, Any]] | None = None,
    threshold_m: int = 550,
) -> FogLiftEstimate | None:
    """Estimate sustained operational recovery with explicit basis/confidence."""
    if not timeline:
        return None
    current = weather_point_at(timeline, now)
    if current.operational_visibility_m is None or current.operational_visibility_m >= threshold_m:
        return None

    recovery = first_sustained_recovery(timeline, threshold_m=threshold_m, after=now)
    if recovery is not None:
        return FogLiftEstimate(
            time_utc=recovery,
            basis="TAF_BECMG_PERSISTENCE_MODEL",
            confidence="MEDIUM",
            supporting_factors=("sustained_visibility_recovery",),
            operational_visibility_m=weather_point_at(timeline, recovery).operational_visibility_m,
        )
    if open_meteo_hourly:
        return _open_meteo_recovery(open_meteo_hourly, now)
    return None
