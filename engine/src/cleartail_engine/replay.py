"""Replay-fixture loading and deterministic replay simulation helpers."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

from .cascade import simulate_tail_cascade
from .models import AirportOpsProfile, CascadeResult, RotationHopSpec, RotationSpec, WeatherPoint
from .ops_profiles import airport_ops_profile


def _parse_utc(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def airport_timeline_from_fixture(airport_fixture: dict[str, Any], source: str = "REPLAY_ARCHIVE") -> list[WeatherPoint]:
    """Convert one archived airport entry into immutable WeatherPoint objects."""
    points: list[WeatherPoint] = []
    for row in airport_fixture.get("timeline", []):
        rvr = row.get("rvr_m")
        visibility = row.get("visibility_m")
        operational = row.get("operational_visibility_m", rvr if rvr is not None else visibility)
        visibility_source = row.get("visibility_source")
        if visibility_source is None:
            visibility_source = "MEASURED_RVR" if rvr is not None else "PREVAILING_VISIBILITY_PROXY"
        points.append(
            WeatherPoint(
                time_utc=_parse_utc(row["time_utc"]),
                operational_visibility_m=operational,
                visibility_source=visibility_source,
                raw_metar=row.get("raw_metar", ""),
                rvr_m=rvr,
                visibility_m=visibility,
                weather_codes=tuple(row.get("weather_codes", ())),
                temp_c=row.get("temp_c"),
                dewpoint_c=row.get("dewpoint_c"),
                wind_speed_kt=row.get("wind_speed_kt"),
                forecast=bool(row.get("forecast", False)),
                source=row.get("source", source),
            )
        )
    return sorted(points, key=lambda point: point.time_utc)


def rotation_specs_from_fixture(fixture: dict[str, Any]) -> dict[str, RotationSpec]:
    rotations: dict[str, RotationSpec] = {}
    for flight, row in fixture.get("rotations", {}).items():
        hops = tuple(
            RotationHopSpec(
                airport=hop["airport"],
                scheduled_ist=hop["scheduled_ist"],
                turnaround_slack_min=int(hop.get("turnaround_slack_min", 0)),
            )
            for hop in row.get("hops", [])
        )
        rotations[flight] = RotationSpec(
            flight=row.get("flight") or flight,
            tail_reg=row.get("tail_reg", "UNKNOWN"),
            hops=hops,
        )
    return rotations


def ops_profiles_from_fixture(fixture: dict[str, Any]) -> dict[str, AirportOpsProfile]:
    profiles: dict[str, AirportOpsProfile] = {}
    for icao in fixture.get("airports", {}):
        base = airport_ops_profile(icao)
        override = fixture.get("ops_profiles", {}).get(icao, {})
        profiles[icao] = AirportOpsProfile(
            icao=icao,
            normal_departure_capacity_per_hr=float(override.get("normal_departure_capacity_per_hr", base.normal_departure_capacity_per_hr)),
            peak_departure_demand_per_hr=float(override.get("peak_departure_demand_per_hr", base.peak_departure_demand_per_hr)),
            capacity_scale=float(override.get("capacity_scale", base.capacity_scale)),
            demand_scale=float(override.get("demand_scale", base.demand_scale)),
            minimum_operating_visibility_m=int(override.get("minimum_operating_visibility_m", base.minimum_operating_visibility_m)),
        )
    return profiles


def simulate_replay_flight(fixture: dict[str, Any], flight: str) -> CascadeResult:
    rotations = rotation_specs_from_fixture(fixture)
    if flight not in rotations:
        raise KeyError(f"unknown replay flight {flight}")
    rotation = rotations[flight]
    service_date = date.fromisoformat(fixture["service_date_ist"])
    timelines = {
        icao: airport_timeline_from_fixture(airport, source=fixture.get("source", "REPLAY_ARCHIVE"))
        for icao, airport in fixture.get("airports", {}).items()
    }
    return simulate_tail_cascade(
        flight=rotation.flight,
        tail_reg=rotation.tail_reg,
        hops=list(rotation.hops),
        timelines=timelines,
        service_date=service_date,
        ops_profiles=ops_profiles_from_fixture(fixture),
    )
