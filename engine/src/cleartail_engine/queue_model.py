"""Deterministic time-varying runway queue model.

This is a transparent operational model, not an assertion of official ATC
throughput. Capacity multipliers and airport demand profiles are documented
engineering assumptions and are exposed through API provenance labels.
"""

from __future__ import annotations

import math
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from typing import Sequence
from zoneinfo import ZoneInfo

from .models import AirportOpsProfile, RunwayQueueAssessment, WeatherPoint

IST = ZoneInfo("Asia/Kolkata")
LVP_THRESHOLD_M = 550


def _utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def capacity_factor(visibility_m: int | float | None) -> float:
    """Piecewise effective-departure-capacity factor for reduced visibility."""
    if visibility_m is None:
        return 0.5
    if visibility_m < 50:
        return 0.0
    if visibility_m < 175:
        # Effective fleet-wide departure throughput in CAT-III conditions is
        # much lower than theoretical runway capacity because aircraft/crew
        # equipage, arrival priority, increased spacing, and taxi constraints
        # all bind at once. This is a conservative hackathon calibration.
        return 0.15
    if visibility_m < 300:
        return 0.45
    if visibility_m < 550:
        return 0.65
    if visibility_m < 1000:
        return 0.85
    return 1.0


def demand_multiplier_ist(time_utc: datetime) -> float:
    """Simple Indian departure-bank demand multiplier by local time of day."""
    local = _utc(time_utc).astimezone(IST)
    hour = local.hour + local.minute / 60
    if 5 <= hour < 10:
        return 1.0
    if 10 <= hour < 18:
        return 0.75
    if 18 <= hour < 23:
        return 0.55
    return 0.3


def demand_rate_per_hr(profile: AirportOpsProfile, time_utc: datetime) -> float:
    return profile.peak_departure_demand_per_hr * profile.demand_scale * demand_multiplier_ist(time_utc)


def effective_capacity_per_hr(profile: AirportOpsProfile, visibility_m: int | float | None) -> float:
    factor = capacity_factor(visibility_m)
    # Capacity uncertainty applies to the weather/degradation factor, not to the
    # airport's nominal clear-weather runway capacity. Without this distinction,
    # a pessimistic clear-weather scenario would imply impossible chronic
    # over-scheduling and manufacture queues on a clear baseline day.
    if factor < 1.0:
        factor *= profile.capacity_scale
    return profile.normal_departure_capacity_per_hr * factor


def sorted_timeline(timeline: Sequence[WeatherPoint]) -> list[WeatherPoint]:
    points = sorted(timeline, key=lambda point: _utc(point.time_utc))
    if not points:
        raise ValueError("weather timeline must contain at least one point")
    return points


def weather_point_at(timeline: Sequence[WeatherPoint], time_utc: datetime) -> WeatherPoint:
    """Return the latest observation/forecast active at `time_utc` (stepwise)."""
    points = sorted_timeline(timeline)
    target = _utc(time_utc)
    active = points[0]
    for point in points:
        if _utc(point.time_utc) <= target:
            active = point
        else:
            break
    return active


def visibility_at(timeline: Sequence[WeatherPoint], time_utc: datetime) -> int | None:
    return weather_point_at(timeline, time_utc).operational_visibility_m


def first_sustained_recovery(
    timeline: Sequence[WeatherPoint],
    threshold_m: int = LVP_THRESHOLD_M,
    sustained_minutes: int = 60,
    after: datetime | None = None,
    step_minutes: int = 15,
) -> datetime | None:
    """Find the first time visibility stays at/above threshold for a sustained period."""
    points = sorted_timeline(timeline)
    start = _utc(after) if after is not None else _utc(points[0].time_utc)
    end = _utc(points[-1].time_utc)
    if end - start < timedelta(minutes=sustained_minutes):
        return None

    duration = timedelta(minutes=sustained_minutes)
    point_times = [_utc(point.time_utc) for point in points]
    candidate_times = set(point_times)
    candidate = start
    while candidate + duration <= end:
        candidate_times.add(candidate)
        candidate += timedelta(minutes=step_minutes)

    for candidate in sorted(time for time in candidate_times if time >= start and time + duration <= end):
        window_end = candidate + duration
        # Visibility is stepwise between reported/forecast points. Checking the
        # candidate, every transition inside the window, and the end catches even
        # brief sub-step deteriorations without rounding the recovery time up to
        # the next 15-minute sample.
        critical_times = [candidate, window_end - timedelta(microseconds=1)]
        critical_times.extend(time for time in point_times if candidate < time < window_end)
        if all((visibility_at(points, time) or 0) >= threshold_m for time in critical_times):
            return candidate
    return None


def _integrate_backlog(
    timeline: Sequence[WeatherPoint],
    profile: AirportOpsProfile,
    at_time: datetime,
    step_minutes: int,
) -> float:
    points = sorted_timeline(timeline)
    target = _utc(at_time)
    start = min(_utc(points[0].time_utc), target)
    if start == target:
        return 0.0

    step = timedelta(minutes=step_minutes)
    backlog = 0.0
    cursor = start
    while cursor < target:
        segment_end = min(cursor + step, target)
        midpoint = cursor + (segment_end - cursor) / 2
        hours = (segment_end - cursor).total_seconds() / 3600
        visibility = visibility_at(points, midpoint)
        demand = demand_rate_per_hr(profile, midpoint)
        capacity = effective_capacity_per_hr(profile, visibility)
        backlog = max(0.0, backlog + (demand - capacity) * hours)
        cursor = segment_end
    return backlog


def _wait_for_backlog(
    timeline: Sequence[WeatherPoint],
    profile: AirportOpsProfile,
    ready_time: datetime,
    backlog_aircraft: float,
    step_minutes: int,
    horizon_hours: float,
) -> float:
    if backlog_aircraft <= 0.01:
        return 0.0

    points = sorted_timeline(timeline)
    required = backlog_aircraft + 1.0
    accumulated = 0.0
    elapsed = 0.0
    step_seconds = step_minutes * 60.0
    max_minutes = horizon_hours * 60.0

    while elapsed < max_minutes:
        midpoint = _utc(ready_time) + timedelta(minutes=elapsed + step_minutes / 2)
        capacity = effective_capacity_per_hr(profile, visibility_at(points, midpoint))
        capacity_per_minute = capacity / 60.0
        if capacity_per_minute > 0:
            remaining = required - accumulated
            step_capacity = capacity_per_minute * step_minutes
            if step_capacity >= remaining:
                return elapsed + remaining / capacity_per_minute
            accumulated += step_capacity
        elapsed += step_minutes
    return max_minutes


def _single_assessment(
    timeline: Sequence[WeatherPoint],
    profile: AirportOpsProfile,
    at_time: datetime,
    step_minutes: int,
    horizon_hours: float,
) -> tuple[float, float, datetime, WeatherPoint, float, float, float]:
    target = _utc(at_time)
    active_point = weather_point_at(timeline, target)
    backlog = _integrate_backlog(timeline, profile, target, step_minutes)
    wait = _wait_for_backlog(timeline, profile, target, backlog, step_minutes, horizon_hours)
    factor = capacity_factor(active_point.operational_visibility_m)
    capacity = effective_capacity_per_hr(profile, active_point.operational_visibility_m)
    demand = demand_rate_per_hr(profile, target)
    recovery = first_sustained_recovery(timeline, after=target)
    return backlog, wait, target, active_point, factor, capacity, demand, recovery


def assess_runway_queue(
    timeline: Sequence[WeatherPoint],
    profile: AirportOpsProfile,
    at_time: datetime,
    step_minutes: int = 15,
    horizon_hours: float = 12,
    include_uncertainty: bool = True,
) -> RunwayQueueAssessment:
    """Assess backlog and expected departure wait at one airport/time.

    The fluid queue integrates demand minus effective capacity across the known
    weather timeline. Uncertainty is a sensitivity band, not a probabilistic
    forecast: capacity is varied ±20% and demand ∓20%.
    """
    backlog, wait, target, active_point, factor, capacity, demand, recovery = _single_assessment(
        timeline, profile, at_time, step_minutes, horizon_hours
    )
    wait_minutes = int(math.ceil(wait))

    wait_range = None
    if include_uncertainty:
        optimistic = replace(
            profile,
            capacity_scale=profile.capacity_scale * 1.2,
            demand_scale=profile.demand_scale * 0.8,
        )
        pessimistic = replace(
            profile,
            capacity_scale=profile.capacity_scale * 0.8,
            demand_scale=profile.demand_scale * 1.2,
        )
        low = _single_assessment(timeline, optimistic, target, step_minutes, horizon_hours)[1]
        high = _single_assessment(timeline, pessimistic, target, step_minutes, horizon_hours)[1]
        low_i = int(math.floor(low))
        high_i = int(math.ceil(high))
        wait_range = (min(low_i, wait_minutes), max(high_i, wait_minutes))

    visibility = active_point.operational_visibility_m
    return RunwayQueueAssessment(
        icao=profile.icao,
        assessed_at_utc=target,
        operational_visibility_m=visibility,
        visibility_source=active_point.visibility_source,
        lvp_active=visibility is not None and visibility < LVP_THRESHOLD_M,
        capacity_factor=factor,
        current_capacity_per_hr=capacity,
        demand_per_hr=demand,
        backlog_aircraft=backlog,
        wait_minutes=wait_minutes,
        wait_range_minutes=wait_range,
        effective_capacity_per_hr=capacity,
        recovery_time_utc=recovery,
        source=active_point.source,
    )
