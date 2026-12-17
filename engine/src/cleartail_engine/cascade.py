"""Runway LVP queue backlog and 3-hop aircraft tail cascade propagation.

Owner: Person 1 (Core Physics Engine & Live Ingest)
"""

from .models import AirportSnapshot, CascadeResult, HopEvaluation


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

    TODO (Person 1):
      - Replace placeholder local_lvp_delay with time-varying runway queue backlog
        model (40 arr/hr normal -> 15 arr/hr under LVP, <175m CAT-III-B further drop).
      - Integrate Open-Meteo sunrise solar & dew-point depression fog-lift estimator.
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
