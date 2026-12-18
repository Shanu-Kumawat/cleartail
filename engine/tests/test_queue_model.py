from datetime import datetime, timedelta, timezone

import pytest

from cleartail_engine.models import AirportOpsProfile, WeatherPoint
from cleartail_engine.queue_model import (
    assess_runway_queue,
    capacity_factor,
    demand_multiplier_ist,
    first_sustained_recovery,
)

UTC = timezone.utc


def point(minutes: int, visibility_m: int, source: str = "TEST") -> WeatherPoint:
    return WeatherPoint(
        time_utc=datetime(2025, 12, 19, 0, 0, tzinfo=UTC) + timedelta(minutes=minutes),
        operational_visibility_m=visibility_m,
        visibility_source="MEASURED_RVR",
        source=source,
    )


def profile(capacity: float = 20, demand: float = 10) -> AirportOpsProfile:
    return AirportOpsProfile(
        icao="TEST",
        normal_departure_capacity_per_hr=capacity,
        peak_departure_demand_per_hr=demand,
    )


def test_capacity_factor_steps_down_with_operational_visibility() -> None:
    assert capacity_factor(1200) == 1.0
    assert capacity_factor(800) == 0.85
    assert capacity_factor(500) == 0.65
    assert capacity_factor(250) == 0.45
    assert capacity_factor(125) == 0.15
    assert capacity_factor(25) == 0.0


def test_demand_multiplier_models_ist_departure_banks() -> None:
    # 06:30 IST is 01:00 UTC; 15:30 IST is 10:00 UTC; 22:30 IST is 17:00 UTC.
    assert demand_multiplier_ist(datetime(2025, 12, 19, 1, 0, tzinfo=UTC)) == 1.0
    assert demand_multiplier_ist(datetime(2025, 12, 19, 10, 0, tzinfo=UTC)) == 0.75
    assert demand_multiplier_ist(datetime(2025, 12, 19, 17, 0, tzinfo=UTC)) == 0.55
    assert demand_multiplier_ist(datetime(2025, 12, 19, 18, 0, tzinfo=UTC)) == 0.3


def test_zero_backlog_has_zero_runway_wait() -> None:
    timeline = [point(-120, 5000), point(120, 5000)]
    result = assess_runway_queue(timeline, profile(), datetime(2025, 12, 19, 0, 0, tzinfo=UTC))

    assert result.backlog_aircraft == pytest.approx(0)
    assert result.wait_minutes == 0
    assert result.wait_range_minutes == (0, 0)


def test_fluid_queue_accumulates_and_delays_departure_until_capacity_catches_up() -> None:
    # At 500m the effective rate is 20 * 0.65 = 13/hr while the synthetic
    # 30/hr demand profile adds 17 aircraft/hr for two hours. At 00:00 the
    # airport clears to normal 20/hr capacity, so the resulting wait is finite
    # rather than a hard-coded LVP constant.
    base = datetime(2025, 12, 19, 1, 0, tzinfo=UTC)  # 06:30 IST, inside the morning bank
    timeline = [
        WeatherPoint(base, 500, "MEASURED_RVR", source="TEST"),
        WeatherPoint(base + timedelta(minutes=120), 5000, "MEASURED_RVR", source="TEST"),
        WeatherPoint(base + timedelta(minutes=360), 5000, "MEASURED_RVR", source="TEST"),
    ]
    heavy = profile(capacity=20, demand=30)
    result = assess_runway_queue(timeline, heavy, base + timedelta(minutes=120))

    assert result.backlog_aircraft == pytest.approx(34, abs=0.6)
    assert result.effective_capacity_per_hr == pytest.approx(20)
    assert result.wait_minutes == pytest.approx(105, abs=2)
    assert result.wait_range_minutes[0] < result.wait_minutes < result.wait_range_minutes[1]


def test_zero_capacity_waits_for_visibility_recovery() -> None:
    timeline = [point(-120, 25), point(120, 25), point(121, 1000), point(360, 1000)]
    result = assess_runway_queue(timeline, profile(capacity=20, demand=20), datetime(2025, 12, 19, 0, 0, tzinfo=UTC))

    assert result.current_capacity_per_hr == 0
    assert result.wait_minutes > 120
    assert result.recovery_time_utc == datetime(2025, 12, 19, 2, 1, tzinfo=UTC)


def test_first_sustained_recovery_requires_threshold_to_persist() -> None:
    timeline = [
        point(0, 100),
        point(30, 700),   # brief improvement only
        point(45, 100),
        point(120, 700),  # sustained recovery begins here
        point(240, 900),
    ]

    recovery = first_sustained_recovery(
        timeline,
        threshold_m=550,
        sustained_minutes=60,
        after=datetime(2025, 12, 19, 0, 0, tzinfo=UTC),
    )

    assert recovery == datetime(2025, 12, 19, 2, 0, tzinfo=UTC)


def test_unknown_visibility_uses_conservative_half_capacity_factor() -> None:
    unknown = WeatherPoint(
        time_utc=datetime(2025, 12, 19, 0, 0, tzinfo=UTC),
        operational_visibility_m=None,
        visibility_source="MISSING_UNKNOWN",
        source="TEST",
    )
    result = assess_runway_queue(
        [unknown, point(120, 5000)],
        profile(),
        datetime(2025, 12, 19, 0, 0, tzinfo=UTC),
    )

    assert result.capacity_factor == 0.5
    assert result.visibility_source == "MISSING_UNKNOWN"


def test_clear_weather_capacity_uncertainty_does_not_manufacture_a_queue() -> None:
    timeline = [point(-120, 5000), point(240, 5000)]
    result = assess_runway_queue(
        timeline,
        profile(capacity=24, demand=12),
        datetime(2025, 12, 19, 0, 0, tzinfo=UTC),
    )

    assert result.backlog_aircraft == pytest.approx(0)
    assert result.wait_minutes == 0
    assert result.wait_range_minutes == (0, 0)
