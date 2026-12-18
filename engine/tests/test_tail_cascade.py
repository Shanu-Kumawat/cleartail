from datetime import date, datetime, timedelta, timezone

from cleartail_engine.cascade import simulate_tail_cascade
from cleartail_engine.models import AirportOpsProfile, RotationHopSpec, WeatherPoint

UTC = timezone.utc
SERVICE_DATE = date(2025, 12, 19)


def wp(day: int, hour: int, minute: int, visibility: int, source: str = "TEST") -> WeatherPoint:
    return WeatherPoint(
        time_utc=datetime(2025, 12, day, hour, minute, tzinfo=UTC),
        operational_visibility_m=visibility,
        visibility_source="MEASURED_RVR",
        rvr_m=visibility,
        visibility_m=visibility,
        source=source,
    )


def clear_timeline() -> list[WeatherPoint]:
    return [wp(18, 0, 0, 5000), wp(20, 0, 0, 5000)]


def make_profile(icao: str) -> AirportOpsProfile:
    return AirportOpsProfile(
        icao=icao,
        normal_departure_capacity_per_hr=24,
        peak_departure_demand_per_hr=12,
    )


def hops() -> list[RotationHopSpec]:
    return [
        RotationHopSpec("VIDP", "06:00", 0),
        RotationHopSpec("VOHS", "08:40", 20),
        RotationHopSpec("VOBL", "11:00", 0),
    ]


def profiles() -> dict[str, AirportOpsProfile]:
    return {icao: make_profile(icao) for icao in ("VIDP", "VOHS", "VOBL")}


def test_clear_tail_chain_has_no_queue_delay() -> None:
    timelines = {icao: clear_timeline() for icao in ("VIDP", "VOHS", "VOBL")}

    result = simulate_tail_cascade(
        flight="6E-214",
        tail_reg="VT-IJB",
        hops=hops(),
        timelines=timelines,
        service_date=SERVICE_DATE,
        ops_profiles=profiles(),
    )

    assert result.projected_delay_min == 0
    assert result.projected_delay_range_min == (0, 0)
    assert result.recommendation == "PROCEED_NORMAL"
    assert all(hop.runway_wait_min == 0 for hop in result.hops)
    assert result.assessment_source == "TIME_AWARE_QUEUE_MODEL"


def test_vidp_fog_delay_is_absorbed_by_hyderabad_turnaround_slack() -> None:
    vidp_timeline = [
        wp(18, 22, 0, 100),
        wp(19, 5, 30, 100),
        wp(19, 5, 31, 1200),
        wp(20, 0, 0, 1200),
    ]
    timelines = {
        "VIDP": vidp_timeline,
        "VOHS": clear_timeline(),
        "VOBL": clear_timeline(),
    }

    result = simulate_tail_cascade(
        flight="6E-214",
        tail_reg="VT-IJB",
        hops=hops(),
        timelines=timelines,
        service_date=SERVICE_DATE,
        ops_profiles=profiles(),
    )

    first_delay = result.hops[0].propagated_delay_min
    assert result.hops[0].runway_wait_min > 0
    assert result.hops[0].operational_visibility_m == 100
    assert result.hops[1].turnaround_slack_absorbed_min == min(first_delay, 20)
    assert result.hops[1].propagated_delay_min == max(0, first_delay - 20)
    assert result.hops[2].propagated_delay_min == result.hops[1].propagated_delay_min
    assert result.projected_delay_min == result.hops[2].propagated_delay_min
    assert result.projected_delay_range_min is not None
    assert result.projected_delay_range_min[0] <= result.projected_delay_min <= result.projected_delay_range_min[1]
    assert result.fog_lift_ist is not None


def test_scheduled_ist_is_converted_to_utc_before_assessing_weather() -> None:
    # Dense only around 00:30Z (06:00 IST). If the implementation incorrectly
    # treats "06:00" as UTC, it sees clear weather and produces no delay.
    vidp_timeline = [
        wp(18, 22, 0, 5000),
        wp(18, 23, 30, 100),
        wp(19, 2, 0, 100),
        wp(19, 2, 1, 5000),
        wp(20, 0, 0, 5000),
    ]
    timelines = {
        "VIDP": vidp_timeline,
        "VOHS": clear_timeline(),
        "VOBL": clear_timeline(),
    }

    result = simulate_tail_cascade(
        flight="6E-214",
        tail_reg="VT-IJB",
        hops=hops(),
        timelines=timelines,
        service_date=SERVICE_DATE,
        ops_profiles=profiles(),
    )

    assert result.hops[0].runway_wait_min > 0


def test_missing_airport_timeline_fails_fast_with_airport_name() -> None:
    try:
        simulate_tail_cascade(
            flight="6E-214",
            tail_reg="VT-IJB",
            hops=hops(),
            timelines={"VIDP": clear_timeline()},
            service_date=SERVICE_DATE,
            ops_profiles=profiles(),
        )
    except ValueError as exc:
        assert "VOHS" in str(exc)
    else:
        raise AssertionError("expected ValueError for missing weather timeline")


def test_missing_ops_profile_fails_fast_with_airport_name() -> None:
    timelines = {icao: clear_timeline() for icao in ("VIDP", "VOHS", "VOBL")}
    incomplete = profiles()
    del incomplete["VOBL"]

    try:
        simulate_tail_cascade(
            flight="6E-214",
            tail_reg="VT-IJB",
            hops=hops(),
            timelines=timelines,
            service_date=SERVICE_DATE,
            ops_profiles=incomplete,
        )
    except ValueError as exc:
        assert "VOBL" in str(exc)
    else:
        raise AssertionError("expected ValueError for missing ops profile")


def test_empty_rotation_fails_fast() -> None:
    try:
        simulate_tail_cascade(
            flight="6E-214",
            tail_reg="VT-IJB",
            hops=[],
            timelines={},
            service_date=SERVICE_DATE,
            ops_profiles={},
        )
    except ValueError as exc:
        assert "at least one" in str(exc)
    else:
        raise AssertionError("expected ValueError for empty rotation")


def test_overnight_rotation_rolls_local_service_date_forward() -> None:
    overnight_hops = [
        RotationHopSpec("VIDP", "23:30", 0),
        RotationHopSpec("VOHS", "00:30", 0),
    ]
    # 23:30 IST is 18:00 UTC on the service date. The following 00:30 IST is
    # 19:00 UTC on the same UTC date but the next local service date. Visibility
    # is dense only at the second assessment so a missing date rollover shows up
    # as the wrong weather state.
    vidp_timeline = [wp(19, 17, 0, 5000), wp(20, 1, 0, 5000)]
    vohs_timeline = [wp(19, 18, 30, 5000), wp(19, 19, 0, 100), wp(20, 1, 0, 100)]
    two_profiles = {icao: make_profile(icao) for icao in ("VIDP", "VOHS")}

    result = simulate_tail_cascade(
        flight="UK-999",
        tail_reg="VT-TST",
        hops=overnight_hops,
        timelines={"VIDP": vidp_timeline, "VOHS": vohs_timeline},
        service_date=SERVICE_DATE,
        ops_profiles=two_profiles,
    )

    assert result.hops[0].operational_visibility_m == 5000
    assert result.hops[1].operational_visibility_m == 100
    assert result.hops[1].lvp_active is True
