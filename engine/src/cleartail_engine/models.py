from dataclasses import dataclass, field
from datetime import datetime


@dataclass(frozen=True)
class RvrReading:
    runway: str
    meters: int | None
    modifier: str | None = None
    variable_high_m: int | None = None
    trend: str | None = None
    missing: bool = False


@dataclass(frozen=True)
class MetarObservation:
    icao: str
    raw_metar: str
    observed_at: datetime | None
    visibility_m: int | None
    rvr_readings: tuple[RvrReading, ...]
    min_rvr_m: int | None
    operational_visibility_m: int | None
    operational_visibility_source: str
    weather_codes: tuple[str, ...] = ()
    wind_direction_deg: int | None = None
    wind_speed_kt: int | None = None
    wind_gust_kt: int | None = None
    temp_c: float | None = None
    dewpoint_c: float | None = None
    dewpoint_depression_c: float | None = None
    ceiling_m: int | None = None
    qnh_hpa: float | None = None
    cavok: bool = False
    source: str = "LIVE_NOAA"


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
    rvr_source: str = "MEASURED_RVR"
    operational_visibility_m: int | None = None
    weather_codes: tuple[str, ...] = ()
    temp_c: float | None = None
    dewpoint_c: float | None = None
    dewpoint_depression_c: float | None = None
    wind_speed_kt: int | None = None
    observed_at: datetime | None = None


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
    runway_wait_min: int = 0
    backlog_aircraft: float | None = None
    effective_capacity_per_hr: float | None = None
    demand_per_hr: float | None = None
    operational_visibility_m: int | None = None
    visibility_source: str | None = None
    recovery_time_utc: datetime | None = None
    assessment_source: str = "STATIC_COMPATIBILITY_FALLBACK"


@dataclass(frozen=True)
class CascadeResult:
    flight: str
    tail_reg: str
    projected_delay_min: int
    recommendation: str
    hops: list[HopEvaluation] = field(default_factory=list)
    projected_delay_range_min: tuple[int, int] | None = None
    fog_lift_ist: str | None = None
    assessment_source: str = "STATIC_COMPATIBILITY_FALLBACK"


@dataclass(frozen=True)
class WeatherPoint:
    time_utc: datetime
    operational_visibility_m: int | None
    visibility_source: str
    raw_metar: str = ""
    rvr_m: int | None = None
    visibility_m: int | None = None
    weather_codes: tuple[str, ...] = ()
    temp_c: float | None = None
    dewpoint_c: float | None = None
    wind_speed_kt: int | None = None
    forecast: bool = False
    source: str = "LIVE_NOAA"


@dataclass(frozen=True)
class AirportOpsProfile:
    icao: str
    normal_departure_capacity_per_hr: float
    peak_departure_demand_per_hr: float
    capacity_scale: float = 1.0
    demand_scale: float = 1.0
    minimum_operating_visibility_m: int = 50


@dataclass(frozen=True)
class RunwayQueueAssessment:
    icao: str
    assessed_at_utc: datetime
    operational_visibility_m: int | None
    visibility_source: str
    lvp_active: bool
    capacity_factor: float
    current_capacity_per_hr: float
    demand_per_hr: float
    backlog_aircraft: float
    wait_minutes: int
    wait_range_minutes: tuple[int, int] | None
    effective_capacity_per_hr: float
    recovery_time_utc: datetime | None
    source: str


@dataclass(frozen=True)
class RotationHopSpec:
    airport: str
    scheduled_ist: str
    turnaround_slack_min: int = 0


@dataclass(frozen=True)
class RotationSpec:
    flight: str
    tail_reg: str
    hops: tuple[RotationHopSpec, ...]
