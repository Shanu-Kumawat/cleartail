"""NOAA/AWC METAR and TAF adapters.

NOAA decoded JSON visibility is in statute miles. These adapters therefore use
raw METAR text for observations and explicitly convert decoded TAF visibility
into meters. No AWS or third-party dependencies are used.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Iterable

from .metar import parse_metar
from .models import WeatherPoint

STATUTE_MILE_M = 1609.344


def _parse_time(value: Any) -> datetime:
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, timezone.utc)
    if isinstance(value, str):
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)
    raise ValueError(f"unsupported NOAA timestamp: {value!r}")


def weather_point_from_noaa_metar(record: dict[str, Any]) -> WeatherPoint:
    raw = record.get("rawOb") or record.get("raw_metar")
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("NOAA METAR record missing rawOb")
    raw_time = record.get("obsTime")
    if raw_time is None:
        raw_time = record.get("reportTime")
    observed_at = _parse_time(raw_time)
    obs = parse_metar(raw, reference_time=observed_at, source="LIVE_NOAA")
    return WeatherPoint(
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
        forecast=False,
        source="LIVE_NOAA",
    )


def weather_points_from_noaa_metars(records: Iterable[dict[str, Any]]) -> dict[str, list[WeatherPoint]]:
    grouped: dict[str, list[WeatherPoint]] = {}
    for record in records:
        icao = record.get("icaoId") or record.get("icao")
        if not isinstance(icao, str) or not icao.strip():
            continue
        try:
            point = weather_point_from_noaa_metar(record)
        except (TypeError, ValueError):
            continue
        grouped.setdefault(icao.upper(), []).append(point)
    for points in grouped.values():
        points.sort(key=lambda point: point.time_utc)
    return grouped


def _taf_visibility_m(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return round(float(value) * STATUTE_MILE_M)
    if isinstance(value, str):
        text = value.strip().rstrip("+")
        try:
            return round(float(text) * STATUTE_MILE_M)
        except ValueError:
            return None
    return None


def weather_points_from_noaa_taf(record: dict[str, Any]) -> list[WeatherPoint]:
    points: list[WeatherPoint] = []
    for forecast in record.get("fcsts", []):
        if not isinstance(forecast, dict):
            continue
        visibility = _taf_visibility_m(forecast.get("visib"))
        if visibility is None:
            continue
        effective_time = forecast.get("timeBec")
        if effective_time is None:
            effective_time = forecast.get("timeFrom")
        if effective_time is None:
            continue
        try:
            time_utc = _parse_time(effective_time)
        except ValueError:
            continue
        wx = forecast.get("wxString")
        weather_codes = tuple(wx.split()) if isinstance(wx, str) and wx.strip() else ()
        wind = forecast.get("wspd")
        points.append(
            WeatherPoint(
                time_utc=time_utc,
                operational_visibility_m=visibility,
                visibility_source="TAF_PREVAILING_VISIBILITY_PROXY",
                raw_metar="",
                rvr_m=None,
                visibility_m=visibility,
                weather_codes=weather_codes,
                wind_speed_kt=int(wind) if isinstance(wind, (int, float)) else None,
                forecast=True,
                source="LIVE_NOAA_TAF",
            )
        )
    return sorted(points, key=lambda point: point.time_utc)


def merge_observed_and_forecast(
    observed: list[WeatherPoint],
    forecast: list[WeatherPoint],
) -> list[WeatherPoint]:
    """Merge observed history with future TAF points without letting TAF overwrite observations."""
    observed_sorted = sorted(observed, key=lambda point: point.time_utc)
    if not observed_sorted:
        return sorted(forecast, key=lambda point: point.time_utc)
    latest_observed = observed_sorted[-1].time_utc
    future_forecast = [point for point in forecast if point.time_utc > latest_observed]
    return sorted([*observed_sorted, *future_forecast], key=lambda point: point.time_utc)
