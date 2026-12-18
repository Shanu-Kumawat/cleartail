from datetime import datetime, timedelta, timezone

from cleartail_engine.fog import estimate_fog_lift, parse_open_meteo_hourly
from cleartail_engine.models import WeatherPoint

UTC = timezone.utc
NOW = datetime(2026, 12, 18, 0, 0, tzinfo=UTC)


def wp(hour: int, visibility: int, source: str = "LIVE_NOAA") -> WeatherPoint:
    return WeatherPoint(
        time_utc=NOW + timedelta(hours=hour),
        operational_visibility_m=visibility,
        visibility_source="MEASURED_RVR" if source == "LIVE_NOAA" else "TAF_PREVAILING_VISIBILITY_PROXY",
        source=source,
        forecast=source != "LIVE_NOAA",
    )


def test_fog_lift_uses_first_sustained_taf_recovery_when_available() -> None:
    timeline = [wp(0, 200), wp(3, 700, "LIVE_NOAA_TAF"), wp(5, 900, "LIVE_NOAA_TAF")]

    estimate = estimate_fog_lift(timeline, NOW)

    assert estimate is not None
    assert estimate.time_utc == NOW + timedelta(hours=3)
    assert estimate.basis == "TAF_BECMG_PERSISTENCE_MODEL"
    assert estimate.confidence == "MEDIUM"


def test_fog_lift_returns_none_when_already_recovered() -> None:
    assert estimate_fog_lift([wp(0, 900), wp(2, 1000)], NOW) is None


def test_open_meteo_solar_mixing_heuristic_is_low_confidence_fallback() -> None:
    timeline = [wp(0, 150)]
    hourly = [
        {
            "time": int((NOW + timedelta(hours=1)).timestamp()),
            "temperature_2m": 9.0,
            "dew_point_2m": 8.5,
            "wind_speed_10m": 2.0,
            "direct_radiation": 20.0,
        },
        {
            "time": int((NOW + timedelta(hours=4)).timestamp()),
            "temperature_2m": 15.0,
            "dew_point_2m": 12.0,
            "wind_speed_10m": 3.0,
            "direct_radiation": 180.0,
        },
    ]

    estimate = estimate_fog_lift(timeline, NOW, open_meteo_hourly=hourly)

    assert estimate is not None
    assert estimate.time_utc == NOW + timedelta(hours=4)
    assert estimate.basis == "OPEN_METEO_SOLAR_MIXING_HEURISTIC"
    assert estimate.confidence == "LOW"
    assert any(factor.startswith("direct_radiation=") for factor in estimate.supporting_factors)


def test_parse_open_meteo_hourly_uses_unixtime_and_knots() -> None:
    rows = parse_open_meteo_hourly(
        {
            "hourly": {
                "time": [1797573600],
                "temperature_2m": [12.5],
                "dew_point_2m": [10.0],
                "relative_humidity_2m": [87],
                "wind_speed_10m": [6.0],
                "shortwave_radiation": [120.0],
                "direct_radiation": [90.0],
            }
        }
    )

    assert rows[0]["time"] == 1797573600
    assert rows[0]["temperature_2m"] == 12.5
    assert rows[0]["wind_speed_10m"] == 6.0
    assert rows[0]["direct_radiation"] == 90.0
