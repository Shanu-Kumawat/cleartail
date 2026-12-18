"""Deterministic cascade computation + Cedar alternative evaluation.

Owner: Person 3 (Strands Agent, Cedar & Polly Voice)

Uses Person 1's pure-Python `cleartail_engine.simulate_tail_cascade` for
time-aware 3-hop delay math and evaluates every candidate alternative through
the fail-closed `PolicyGate` (`recommend_switch`), so the Cedar ALLOW/DENY
shown in `/v1/cascade` is a real Verified Permissions decision with an audit
row. Sparse live data degrades to the labelled scalar compatibility adapter.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo
from typing import Any

from cleartail_engine.cascade import propagate_tail_cascade, simulate_tail_cascade
from cleartail_engine.models import AirportSnapshot
from cleartail_engine.ops_profiles import airport_ops_profile
from cleartail_engine.replay import airport_timeline_from_fixture, ops_profiles_from_fixture, rotation_specs_from_fixture

from catalog import (
    AIRPORT_BY_ICAO,
    ALTERNATIVES,
    DEFAULT_MAX_BUDGET_INR,
    FLIGHTS,
    LVP_RVR_THRESHOLD_M,
    AlternativeSpec,
    FlightSpec,
    list_airports,
    live_weather_timeline,
    load_fixture,
    normalize_flight,
    normalize_mode,
)
from gate import AuthorizationOutcome, PolicyGate

STALE_METAR_LIMIT_MIN = 90
HOLD_AT_HOME_THRESHOLD_MIN = 90
LIVE_HISTORY_MINIMUM_HOURS = 3
IST = ZoneInfo("Asia/Kolkata")


class UnknownFlightError(ValueError):
    """Raised when a syntactically valid flight is not in the curated catalog."""


def _cedar_reason(
    outcome: AuthorizationOutcome,
    alt: AlternativeSpec,
    *,
    rvr_m: int,
    budget_inr: int,
    metar_age_min: int,
) -> str:
    decision = outcome.decision
    code = decision.reason_code
    if decision.decision == "ALLOW" and code == "permit-clean-rebook":
        return (
            f"Fog-isolated upstream origin {alt.upstream_origin} (RVR {rvr_m}m "
            f">= {LVP_RVR_THRESHOLD_M}m, no LVP hub) and fare delta "
            f"₹{alt.fare_delta_inr} within budget ₹{budget_inr}."
        )
    if code == "forbid-fog-tainted-rebook":
        return (
            f"Policy 1: {alt.flight} upstream origin {alt.upstream_origin} has "
            f"RVR {rvr_m}m under CAT-III LVP (or touches an LVP hub); "
            "fog-tainted rebook blocked."
        )
    if code == "forbid-over-budget-switch":
        return (
            f"Policy 2: Fare delta ₹{alt.fare_delta_inr} exceeds traveler "
            f"budget ₹{budget_inr}."
        )
    if code == "forbid-stale-metar-advice":
        return (
            f"Policy 6: Upstream METAR age {metar_age_min} min exceeds "
            f"{STALE_METAR_LIMIT_MIN} min freshness limit."
        )
    if code == "AUDIT_WRITE_FAILED":
        return (
            "Cedar allowed this recommendation but the audit row could not be "
            "written; downgraded to DENY (fail-closed)."
        )
    if code == "POLICY_STORE_NOT_CONFIGURED":
        return "Cedar policy store is not configured; denied fail-closed."
    if code == "POLICY_ENGINE_ERROR":
        return "Cedar policy engine call failed; denied fail-closed."
    if code == "POLICY_ENGINE_RESPONSE_INVALID":
        return "Cedar policy engine returned an invalid response; denied fail-closed."
    if code in ("DEFAULT_DENY", "INVALID_INPUT"):
        return f"No safe Cedar permit matched {alt.flight} ({code}); denied fail-closed."
    return f"Cedar {decision.decision} ({code}) for {alt.flight}."


def _replay_simulation_result(mode: str, spec: FlightSpec):
    """Run Person 1's time-aware model against the archived fixture for a replay mode."""
    if mode not in ("delhi_meltdown", "clear_morning"):
        return None
    fixture = load_fixture(f"{mode}_replay.json")
    service_date_text = fixture.get("service_date_ist")
    airports = fixture.get("airports")
    if type(service_date_text) is not str or not isinstance(airports, dict):
        return None
    try:
        service_date = date.fromisoformat(service_date_text)
        timelines = {
            icao: airport_timeline_from_fixture(entry, source=fixture.get("source", "REPLAY_ARCHIVE"))
            for icao, entry in airports.items()
            if isinstance(entry, dict)
        }
        rotation = rotation_specs_from_fixture(fixture).get(spec.flight)
        if rotation is None or not rotation.hops:
            return None
        required = {hop.airport for hop in rotation.hops}
        if not required.issubset(timelines) or any(not timelines[icao] for icao in required):
            return None
        return simulate_tail_cascade(
            flight=rotation.flight,
            tail_reg=rotation.tail_reg,
            hops=list(rotation.hops),
            timelines=timelines,
            service_date=service_date,
            ops_profiles=ops_profiles_from_fixture(fixture),
        )
    except (KeyError, TypeError, ValueError):
        # Replay data must fail closed to the labelled compatibility path rather
        # than crash the public zero-login demo.
        return None


def _first_rotation_departure_utc(spec: FlightSpec, service_date: date) -> datetime:
    first = spec.hops[0]
    hour_text, minute_text = first.scheduled_ist.split(":", 1)
    local = datetime.combine(
        service_date,
        time(int(hour_text), int(minute_text)),
        tzinfo=IST,
    )
    return local.astimezone(timezone.utc)


def _live_simulation_result(
    mode: str,
    spec: FlightSpec,
    *,
    table: Any | None,
    now: datetime | None,
):
    """Run the queue model from live DynamoDB METAR history when coverage suffices.

    A single latest METAR cannot reconstruct a runway backlog. If the ingest
    history does not reach at least a few hours before the first rotation
    departure, fail back to the explicitly labelled compatibility model rather
    than fabricating a precise queue.
    """
    if mode != "live" or table is None or not spec.hops:
        return None
    current = now or datetime.now(timezone.utc)
    service_date = current.astimezone(IST).date()
    first_departure = _first_rotation_departure_utc(spec, service_date)
    coverage_required_before = first_departure - timedelta(hours=LIVE_HISTORY_MINIMUM_HOURS)

    required = []
    for hop in spec.hops:
        if hop.airport not in required:
            required.append(hop.airport)
    timelines = {}
    for icao in required:
        points = live_weather_timeline(icao, table)
        observed = [point for point in points if not point.forecast]
        if not observed:
            return None
        if min(point.time_utc for point in observed) > coverage_required_before:
            return None
        timelines[icao] = points

    try:
        return simulate_tail_cascade(
            flight=spec.flight,
            tail_reg=spec.tail_reg,
            hops=[(hop.airport, hop.scheduled_ist, hop.slack_min) for hop in spec.hops],
            timelines=timelines,
            service_date=service_date,
            ops_profiles={icao: airport_ops_profile(icao) for icao in required},
        )
    except (KeyError, TypeError, ValueError):
        return None


def _snapshot_from_airport(airport: dict[str, Any]) -> AirportSnapshot:
    return AirportSnapshot(
        icao=airport["icao"],
        raw_metar=airport["raw_metar"],
        rvr_m=airport["rvr_m"],
        visibility_m=airport["visibility_m"],
        lvp_active=airport["lvp_active"],
        metar_age_min=airport["metar_age_min"],
        fog_lift_ist=airport["fog_lift_ist"],
        source=airport["source"],
    )


def _evaluate_alternative(
    alt: AlternativeSpec,
    *,
    airport_by_icao: dict[str, dict[str, Any]],
    gate: PolicyGate,
    budget_inr: int,
    hold_id: str | None = None,
) -> dict[str, Any]:
    upstream = airport_by_icao.get(alt.upstream_origin)
    if upstream is None:
        # Defensive: unknown upstream airport means no safe facts -> Cedar
        # receives deliberately unsafe facts (RVR 0, LVP hub) so it DENYs.
        upstream_rvr = 0
        touches_lvp_hub = True
        metar_age_min = STALE_METAR_LIMIT_MIN + 1
    else:
        upstream_rvr = upstream["rvr_m"]
        touches_lvp_hub = bool(upstream["lvp_active"])
        metar_age_min = upstream["metar_age_min"]

    outcome = gate.recommend_switch(
        alt.flight,
        hold_id=hold_id,
        upstream_min_rvr_m=upstream_rvr,
        touches_lvp_hub=touches_lvp_hub,
        fare_delta_inr=alt.fare_delta_inr,
        max_budget_inr=budget_inr,
        metar_age_min=metar_age_min,
    )
    decision = outcome.decision
    policy_id = decision.policy_id or decision.reason_code
    return {
        "flight": alt.flight,
        "departure_ist": alt.departure_ist,
        "fare_delta_inr": alt.fare_delta_inr,
        "upstream_origin": alt.upstream_origin,
        "upstream_min_rvr_m": upstream_rvr,
        "touches_lvp_hub": touches_lvp_hub,
        "cedar_decision": "ALLOW" if outcome.allowed else "DENY",
        "cedar_policy_id": policy_id,
        "cedar_reason": _cedar_reason(
            outcome,
            alt,
            rvr_m=upstream_rvr,
            budget_inr=budget_inr,
            metar_age_min=metar_age_min,
        ),
        "cedar_audit_written": outcome.audit_written,
    }


def build_cascade(
    flight: str,
    mode: str,
    *,
    gate: PolicyGate,
    table: Any | None = None,
    now: datetime | None = None,
    max_budget_inr: int = DEFAULT_MAX_BUDGET_INR,
    hold_id: str | None = None,
) -> dict[str, Any]:
    """Compute the 3-hop tail cascade and Cedar-checked alternatives."""

    normalized_flight = normalize_flight(flight)
    normalized_mode = normalize_mode(mode)
    spec: FlightSpec | None = FLIGHTS.get(normalized_flight)
    if spec is None:
        raise UnknownFlightError(f"Unknown curated flight: {normalized_flight}")

    airports, meta = list_airports(normalized_mode, table=table, now=now)
    airport_by_icao = {airport["icao"]: airport for airport in airports}
    snapshots = {
        airport["icao"]: _snapshot_from_airport(airport) for airport in airports
    }

    hop_specs = [(hop.airport, hop.scheduled_ist, hop.slack_min) for hop in spec.hops]
    for icao, _, _ in hop_specs:
        if icao not in snapshots:
            raise ValueError(f"Missing airport snapshot for {icao}")

    result = _replay_simulation_result(normalized_mode, spec)
    if result is None:
        result = _live_simulation_result(normalized_mode, spec, table=table, now=now)
    if result is None:
        result = propagate_tail_cascade(
            flight=spec.flight,
            tail_reg=spec.tail_reg,
            hop_airports=hop_specs,
            snapshots=snapshots,
        )

    hops: list[dict[str, Any]] = []
    hop_sources: list[str] = []
    for hop in result.hops:
        airport = airport_by_icao.get(hop.airport)
        if airport is None:
            raise ValueError(f"Missing airport metadata for {hop.airport}")
        hop_sources.append(airport["source"])
        hops.append(
            {
                "hop": hop.hop,
                "airport": hop.airport,
                "city": airport["city"],
                "scheduled_ist": hop.scheduled_ist,
                "rvr_m": hop.rvr_m,
                "lvp_active": hop.lvp_active,
                "runway_rate_per_hr": (
                    round(hop.effective_capacity_per_hr)
                    if hop.effective_capacity_per_hr is not None
                    else (15 if hop.lvp_active else 40)
                ),
                "queue_backlog_min": hop.queue_backlog_min,
                "turnaround_slack_absorbed_min": hop.turnaround_slack_absorbed_min,
                "propagated_delay_min": hop.propagated_delay_min,
                "metar_age_min": airport["metar_age_min"],
                "runway_wait_min": hop.runway_wait_min,
                "backlog_aircraft": hop.backlog_aircraft,
                "effective_capacity_per_hr": hop.effective_capacity_per_hr,
                "demand_per_hr": hop.demand_per_hr,
                "operational_visibility_m": hop.operational_visibility_m,
                "visibility_source": hop.visibility_source,
                "assessment_source": hop.assessment_source,
            }
        )

    delay = result.projected_delay_min
    has_delay = delay >= HOLD_AT_HOME_THRESHOLD_MIN
    fog_lift = result.fog_lift_ist
    if fog_lift is None:
        for hop in hops:
            if hop["lvp_active"]:
                fog_lift = airport_by_icao[hop["airport"]]["fog_lift_ist"]
                break

    alternatives = [
        _evaluate_alternative(
            alt,
            airport_by_icao=airport_by_icao,
            gate=gate,
            budget_inr=max_budget_inr,
            hold_id=hold_id,
        )
        for alt in ALTERNATIVES
    ]

    if hop_sources and all(source == "LIVE_NOAA" for source in hop_sources):
        weather_provenance = "LIVE_NOAA"
    elif any(source == "LIVE_NOAA" for source in hop_sources):
        weather_provenance = "MIXED_LIVE_AND_REPLAY"
    else:
        weather_provenance = "REPLAY_ARCHIVE"
    if result.projected_delay_range_min is not None:
        range_low, range_high = result.projected_delay_range_min
    else:
        range_low = max(0, delay - 15)
        range_high = delay + 15

    return {
        "flight": spec.flight,
        "route": spec.route,
        "tail_reg": result.tail_reg,
        "mode": normalized_mode,
        "provenance": {
            "weather": weather_provenance,
            "rotation": "PUBLISHED_ROTATION_MODEL",
        },
        "airline_board_status": "ON_TIME",
        "cleartail_status": "CASCADE_DELAY_LIKELY" if has_delay else "ON_SCHEDULE",
        "projected_delay_min": delay,
        "projected_delay_range_min": [range_low, range_high],
        "recommendation": result.recommendation,
        "assessment_source": result.assessment_source,
        "fog_lift_eta_ist": fog_lift,
        "hops": hops,
        "alternatives": alternatives,
        "data_source_label": (
            f"{meta['data_source_label']}; tail rotation PUBLISHED_ROTATION_MODEL"
        ),
    }
