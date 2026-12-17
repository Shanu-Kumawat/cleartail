from dataclasses import dataclass, field


@dataclass(frozen=True)
class AirportSnapshot:
    icao: str
    raw_metar: str
    rvr_m: int
    visibility_m: int
    lvp_active: bool
    metar_age_min: int = 0
    fog_lift_ist: str | None = None
    source: str = "LIVE_NOAA"


@dataclass(frozen=True)
class HopEvaluation:
    hop: int
    airport: str
    scheduled_ist: str
    rvr_m: int
    lvp_active: bool
    queue_backlog_min: int
    turnaround_slack_absorbed_min: int
    propagated_delay_min: int


@dataclass(frozen=True)
class CascadeResult:
    flight: str
    tail_reg: str
    projected_delay_min: int
    recommendation: str
    hops: list[HopEvaluation] = field(default_factory=list)
