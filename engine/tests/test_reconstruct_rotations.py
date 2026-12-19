"""Tests for adsb.lol archive rotation reconstruction."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from reconstruct_rotations import (  # noqa: E402
    AircraftRotation,
    build_rotation,
    demand_profile,
    hex_is_indian,
    is_ground_point,
    nearest_airport,
    segment_visits,
)

AIRPORTS = {
    "VIDP": {"lat": 28.5665, "lon": 77.1031},
    "VOHS": {"lat": 17.2403, "lon": 78.4294},
    "VOBL": {"lat": 13.1986, "lon": 77.7066},
}

DAY_START = 1766102400.0  # 2025-12-19T00:00:00Z


def ground_point(offset: float, lat: float, lon: float, speed: float = 5.0) -> list:
    return [offset, lat, lon, "ground", speed, 90.0, 0, None, None, "adsb_icao", None, None, None, None]


def air_point(offset: float, lat: float, lon: float, alt: int = 25000, speed: float = 420.0) -> list:
    return [offset, lat, lon, alt, speed, 180.0, 0, None, None, "adsb_icao", alt, None, None, None]


def test_hex_is_indian_bounds() -> None:
    assert hex_is_indian("800000") is True
    assert hex_is_indian("83ffff") is True
    assert hex_is_indian("7fffff") is False
    assert hex_is_indian("840000") is False
    assert hex_is_indian("zzzz") is False


def test_is_ground_point_accepts_literal_ground_and_slow_low() -> None:
    assert is_ground_point(ground_point(0, 28.5, 77.1)) is True
    assert is_ground_point([0, 28.5, 77.1, 800, 12.0, 0, 0, None, None, "x", None, None, None, None]) is True
    assert is_ground_point(air_point(0, 28.5, 77.1)) is False


def test_nearest_airport_matches_within_radius() -> None:
    assert nearest_airport(AIRPORTS, 28.57, 77.10) == "VIDP"
    assert nearest_airport(AIRPORTS, 17.24, 78.43) == "VOHS"
    assert nearest_airport(AIRPORTS, 28.0, 77.5) is None


def make_two_leg_trace() -> list:
    """Delhi ground, flight, Hyderabad ground, flight, Bangalore ground."""
    points: list = []
    # VIDP ground 00:10-00:40 (600s..2400s)
    for t in range(600, 2401, 300):
        points.append(ground_point(float(t), 28.5665, 77.1031))
    # airborne transition + cruise
    points.append(air_point(2500.0, 28.4, 77.2, alt=3000, speed=250))
    for t in range(2700, 7000, 600):
        frac = (t - 2700) / 4300
        lat = 28.5 - frac * 11.3
        lon = 77.1 + frac * 1.3
        points.append(air_point(float(t), lat, lon))
    # VOHS ground 02:00-03:00 (7200..10800)
    for t in range(7200, 10801, 600):
        points.append(ground_point(float(t), 17.2403, 78.4294))
    points.append(air_point(10900.0, 17.4, 78.3, alt=4000, speed=280))
    for t in range(11100, 13000, 600):
        frac = (t - 11100) / 1900
        lat = 17.3 - frac * 4.1
        lon = 78.4 - frac * 0.7
        points.append(air_point(float(t), lat, lon))
    # VOBL ground onwards
    for t in range(13200, 15001, 600):
        points.append(ground_point(float(t), 13.1986, 77.7066))
    return points


def test_segment_visits_finds_three_airport_stays() -> None:
    visits = segment_visits(make_two_leg_trace(), DAY_START, AIRPORTS)
    airports_seen = [v.airport for v in visits]
    assert airports_seen == ["VIDP", "VOHS", "VOBL"]
    assert visits[0].arrive_utc == DAY_START + 600
    assert visits[0].depart_utc == DAY_START + 2400


def test_build_rotation_chains_legs_in_order() -> None:
    payload = {
        "icao": "801234",
        "r": "VT-ABC",
        "t": "A21N",
        "timestamp": DAY_START,
        "trace": make_two_leg_trace(),
    }
    rotation = build_rotation("801234", payload, AIRPORTS)
    assert rotation is not None
    assert rotation.registration == "VT-ABC"
    assert len(rotation.legs) == 2
    assert rotation.legs[0].from_airport == "VIDP"
    assert rotation.legs[0].to_airport == "VOHS"
    assert rotation.legs[1].from_airport == "VOHS"
    assert rotation.legs[1].to_airport == "VOBL"
    # event semantics: departure before arrival, legs chain in time order,
    # and times stay within the service day
    for leg in rotation.legs:
        assert leg.depart_utc < leg.arrive_utc
    assert rotation.legs[0].depart_utc >= DAY_START
    assert rotation.legs[1].depart_utc >= rotation.legs[0].arrive_utc


def test_build_rotation_rejects_short_or_airborne_only_traces() -> None:
    payload = {"timestamp": DAY_START, "trace": make_two_leg_trace()[:3]}
    assert build_rotation("801234", payload, AIRPORTS) is None
    airborne_only = {
        "timestamp": DAY_START,
        "trace": [air_point(float(t), 25.0, 77.0) for t in range(1000, 6000, 400)],
    }
    assert build_rotation("801234", airborne_only, AIRPORTS) is None


def test_demand_profile_counts_departures_by_hour() -> None:
    payload = {
        "icao": "801234",
        "r": "VT-ABC",
        "t": "A21N",
        "timestamp": DAY_START,
        "trace": make_two_leg_trace(),
    }
    rotation = build_rotation("801234", payload, AIRPORTS)
    assert rotation is not None
    profile = demand_profile({"801234": rotation})
    # VIDP departure at 00:40 utc
    assert profile["VIDP"]["00"] == 1
    # VOHS departure at 03:00 utc
    assert profile["VOHS"]["03"] == 1
