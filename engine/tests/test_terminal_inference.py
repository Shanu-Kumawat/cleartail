"""tests for terminal-proximity arrival/departure inference.

Indian archive reality: major airports like VIDP have no ground receivers, so
aircraft vanish on short final and reappear after climb-out. inference uses
the physical signature: within terminal radius and slow, decelerating while
converging = arrival, accelerating while diverging = departure.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from reconstruct_rotations import segment_events  # noqa: E402

AIRPORTS = {
    "VIDP": {"lat": 28.5665, "lon": 77.1031},
    "VOBL": {"lat": 13.1986, "lon": 77.7066},
}

DAY = 1766102400.0


def mkpoint(offset, lat, lon, alt, speed):
    return [offset, lat, lon, alt, speed, 90.0, 0, 0]


def cruise(offsets, start_lat, start_lon, dlat, dlon):
    """high/fast cruise points well away from airports"""
    return [mkpoint(t, start_lat + dlat * i, start_lon + dlon * i, 35000, 450) for i, t in enumerate(offsets)]


def test_arrival_inference_decelerating_converging():
    # final approach into VIDP: within 10km ring, decelerating 180 -> 130 kt
    # while converging onto the field, one point every few seconds
    points = []
    points += cruise(range(0, 300, 60), 29.5, 76.2, 0.0, 0.0)
    t = 400
    speeds = [182, 175, 168, 160, 152, 145, 138, 131]
    for step, speed in enumerate(speeds):
        frac = (step + 1) / len(speeds)  # 9km -> 1.1km out, converging
        dist_km = 9.0 - frac * 7.9
        # approach along a west-to-east line toward the field
        plat = 28.5665
        plon = 77.1031 - dist_km / 111.0
        points.append(mkpoint(t + step * 8, plat, plon, 3000 - step * 300, speed))
    events = segment_events(points, DAY, AIRPORTS)
    assert len(events) == 1
    assert events[0]["airport"] == "VIDP"
    assert events[0]["kind"] == "arrival_inferred"


def test_departure_inference_accelerating_diverging():
    points = []
    t = 100
    speeds = [148, 158, 170, 183, 196, 208]
    for step, speed in enumerate(speeds):
        dist_km = 1.2 + step * 1.6  # rolling away east, diverging
        plat = 28.5665
        plon = 77.1031 + dist_km / 111.0
        points.append(mkpoint(t + step * 9, plat, plon, 900 + step * 700, speed))
    points += cruise(range(500, 800, 60), 27.5, 75.0, 0.0, 0.0)
    events = segment_events(points, DAY, AIRPORTS)
    assert len(events) == 1
    assert events[0]["airport"] == "VIDP"
    assert events[0]["kind"] == "departure_inferred"


def test_ground_points_still_produce_observed_events():
    points = []
    base_lat, base_lon = 28.5665, 77.1031
    for i, t in enumerate(range(100, 400, 20)):
        points.append([t, base_lat + 0.001 * (i % 2), base_lon + 0.001 * (i % 3), "ground", 12.0, 0, 0, 0])
    events = segment_events(points, DAY, AIRPORTS)
    assert len(events) == 1
    assert events[0]["airport"] == "VIDP"
    assert events[0]["kind"] == "ground_observed"


def test_transit_overflight_yields_no_event():
    # fast high transit straight over VIDP — never in terminal speed range
    points = []
    for i, t in enumerate(range(0, 400, 30)):
        points.append(mkpoint(t, 28.2 + i * 0.08, 76.9 + i * 0.1, 34000, 430))
    events = segment_events(points, DAY, AIRPORTS)
    assert events == []
