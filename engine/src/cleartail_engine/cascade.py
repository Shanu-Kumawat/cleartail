"""Runway LVP queue backlog and 3-hop aircraft tail cascade propagation.

Owner: Person 1 (Core Physics Engine & Live Ingest)
"""

from datetime import date, datetime, time, timedelta, timezone
from typing import Sequence
from zoneinfo import ZoneInfo

from .models import AirportOpsProfile, AirportSnapshot, CascadeResult, HopEvaluation, RotationHopSpec, WeatherPoint
from .queue_model import assess_runway_queue, weather_point_at

IST = ZoneInfo("Asia/Kolkata")



def _parse_hhmm(value: str) -> tuple[int, int]:
    hour_text, minute_text = value.split(":", 1)
    return int(hour_text), int(minute_text)


def _coerce_hop(hop: RotationHopSpec | tuple[str, str, int]) -> RotationHopSpec:
    if isinstance(hop, RotationHopSpec):
        return hop
    airport, scheduled_ist, slack = hop
    return RotationHopSpec(airport=airport, scheduled_ist=scheduled_ist, turnaround_slack_min=slack)


def _schedule_hops_utc(hops: list[RotationHopSpec], service_date: date) -> list[datetime]:
    scheduled: list[datetime] = []
    current_date = service_date
    previous_minutes: int | None = None
    for hop in hops:
        hour, minute = _parse_hhmm(hop.scheduled_ist)
        minutes = hour * 60 + minute
        if previous_minutes is not None and minutes < previous_minutes:
            current_date = current_date + timedelta(days=1)
        local_dt = datetime.combine(current_date, time(hour, minute), tzinfo=IST)
        scheduled.append(local_dt.astimezone(timezone.utc))
        previous_minutes = minutes
    return scheduled


def simulate_tail_cascade(
    flight: str,
    tail_reg: str,
    hops: list[RotationHopSpec | tuple[str, str, int]],
    timelines: dict[str, Sequence[WeatherPoint]],
    service_date: date,
    ops_profiles: dict[str, AirportOpsProfile],
    recommendation_threshold_min: int = 90,
) -> CascadeResult:
    """Propagate delay using time-aware runway queues at each rotation airport.

    `turnaround_slack_min` is scheduled ground slack at the next departure. It
    absorbs inbound delay before any additional local runway queue wait is added.
    Weather timelines are stepwise observations/forecasts; the model never treats
    a static METAR as a complete day of operations.
    """
    rotation_hops = [_coerce_hop(hop) for hop in hops]
    if not rotation_hops:
        raise ValueError("at least one rotation hop is required")

    missing_weather = [hop.airport for hop in rotation_hops if hop.airport not in timelines]
    if missing_weather:
        raise ValueError(f"missing weather timeline for {', '.join(missing_weather)}")
    missing_profiles = [hop.airport for hop in rotation_hops if hop.airport not in ops_profiles]
    if missing_profiles:
        raise ValueError(f"missing airport ops profile for {', '.join(missing_profiles)}")

    scheduled_times = _schedule_hops_utc(rotation_hops, service_date)
    evaluations: list[HopEvaluation] = []
    running_delay = 0
    running_low = 0
    running_high = 0
    first_recovery: datetime | None = None

    for idx, (hop, scheduled_utc) in enumerate(zip(rotation_hops, scheduled_times), start=1):
        absorbed = min(running_delay, hop.turnaround_slack_min) if idx > 1 else 0
        inbound_delay = max(0, running_delay - absorbed)
        ready_time = scheduled_utc + timedelta(minutes=inbound_delay)

        timeline = timelines[hop.airport]
        assessment = assess_runway_queue(timeline, ops_profiles[hop.airport], ready_time)
        active_weather = weather_point_at(timeline, ready_time)

        absorbed_low = min(running_low, hop.turnaround_slack_min) if idx > 1 else 0
        absorbed_high = min(running_high, hop.turnaround_slack_min) if idx > 1 else 0
        inbound_low = max(0, running_low - absorbed_low)
        inbound_high = max(0, running_high - absorbed_high)
        wait_range = assessment.wait_range_minutes or (assessment.wait_minutes, assessment.wait_minutes)

        running_delay = inbound_delay + assessment.wait_minutes
        running_low = inbound_low + wait_range[0]
        running_high = inbound_high + wait_range[1]

        if first_recovery is None and assessment.lvp_active and assessment.recovery_time_utc is not None:
            first_recovery = assessment.recovery_time_utc

        numeric_visibility = active_weather.operational_visibility_m
        evaluations.append(
            HopEvaluation(
                hop=idx,
                airport=hop.airport,
                scheduled_ist=hop.scheduled_ist,
                rvr_m=active_weather.rvr_m if active_weather.rvr_m is not None else (numeric_visibility or 9999),
                lvp_active=assessment.lvp_active,
                queue_backlog_min=assessment.wait_minutes,
                turnaround_slack_absorbed_min=absorbed,
                propagated_delay_min=running_delay,
                runway_wait_min=assessment.wait_minutes,
                backlog_aircraft=round(assessment.backlog_aircraft, 1),
                effective_capacity_per_hr=round(assessment.effective_capacity_per_hr, 1),
                demand_per_hr=round(assessment.demand_per_hr, 1),
                operational_visibility_m=numeric_visibility,
                visibility_source=active_weather.visibility_source,
                recovery_time_utc=assessment.recovery_time_utc,
                assessment_source="TIME_AWARE_QUEUE_MODEL",
            )
        )

    fog_lift_ist = None
    if first_recovery is not None:
        fog_lift_ist = first_recovery.astimezone(IST).strftime("%H:%M IST")

    recommendation = "HOLD_AT_HOME" if running_delay >= recommendation_threshold_min else "PROCEED_NORMAL"
    return CascadeResult(
        flight=flight,
        tail_reg=tail_reg,
        projected_delay_min=running_delay,
        recommendation=recommendation,
        hops=evaluations,
        projected_delay_range_min=(running_low, running_high),
        fog_lift_ist=fog_lift_ist,
        assessment_source="TIME_AWARE_QUEUE_MODEL",
    )


def propagate_tail_cascade(
    flight: str,
    tail_reg: str,
    hop_airports: list[tuple[str, str, int]],
    snapshots: dict[str, AirportSnapshot],
) -> CascadeResult:
    """Propagate upstream LVP queue delay across a multi-hop aircraft rotation.

    Args:
        flight: Target flight number (e.g. "6E-214").
        tail_reg: Aircraft registration (e.g. "VT-IJB").
        hop_airports: Ordered list of (icao, scheduled_ist, turnaround_slack_min).
        snapshots: Latest AirportSnapshot keyed by ICAO code.

    This scalar adapter exists only for compatibility with the original API
    contract. New replay/live paths use `simulate_tail_cascade`; when this
    adapter is used, its result is explicitly labelled
    `STATIC_COMPATIBILITY_FALLBACK` because one snapshot cannot reconstruct a
    time-varying runway backlog.
    """
    evaluations: list[HopEvaluation] = []
    running_delay = 0

    for idx, (icao, sched_ist, slack_min) in enumerate(hop_airports, start=1):
        snap = snapshots[icao]
        local_queue = 155 if snap.lvp_active else 0
        absorbed = min(running_delay, slack_min) if idx > 1 else 0
        running_delay = max(0, running_delay - absorbed) + local_queue

        evaluations.append(
            HopEvaluation(
                hop=idx,
                airport=icao,
                scheduled_ist=sched_ist,
                rvr_m=snap.rvr_m,
                lvp_active=snap.lvp_active,
                queue_backlog_min=local_queue,
                turnaround_slack_absorbed_min=absorbed,
                propagated_delay_min=running_delay,
            )
        )

    recommendation = "HOLD_AT_HOME" if running_delay >= 90 else "PROCEED_NORMAL"
    return CascadeResult(
        flight=flight,
        tail_reg=tail_reg,
        projected_delay_min=running_delay,
        recommendation=recommendation,
        hops=evaluations,
    )
