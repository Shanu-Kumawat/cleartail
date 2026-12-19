"""tests for converting adsb.lol reconstructed rotations into replay fixture rotations."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from rotations_to_fixture import (  # noqa: E402
    convert_rotation,
    ground_slack_min,
    select_rotations,
)


def recon_rotation(legs):
    return {
        "registration": "VT-TST",
        "aircraft_type": "A20N",
        "legs": [
            {
                "from_airport": a,
                "to_airport": b,
                "depart_epoch": dep,
                "arrive_epoch": arr,
            }
            for a, b, dep, arr in legs
        ],
    }


# 2025-12-19 in UTC epoch seconds; IST = UTC + 5:30
def utc_epoch(hour, minute=0):
    from datetime import datetime, timezone

    return datetime(2025, 12, 19, hour, minute, tzinfo=timezone.utc).timestamp()


def test_ground_slack_is_observed_dwell_minus_minimum_turnaround():
    # 55 minutes on the ground minus 25 minimum turnaround = 30 slack
    assert ground_slack_min(55 * 60) == 30
    # short turn dwells give zero slack, never negative
    assert ground_slack_min(20 * 60) == 0
    # long dwells are capped — overnight parking is not turnaround slack
    assert ground_slack_min(6 * 3600) <= 90


def test_convert_rotation_builds_fixture_hops_with_real_times():
    rotation = recon_rotation(
        [
            ("VIDP", "VOBL", utc_epoch(1, 0), utc_epoch(3, 30)),  # dep VIDP 06:30 IST
            ("VOBL", "VIDP", utc_epoch(4, 25), utc_epoch(6, 55)),  # dep VOBL 09:55 IST after 55min dwell
        ]
    )
    hops = convert_rotation(rotation)
    assert hops[0]["airport"] == "VIDP"
    assert hops[0]["scheduled_ist"] == "06:30"
    assert hops[0]["turnaround_slack_min"] == 0
    assert hops[1]["airport"] == "VOBL"
    assert hops[1]["scheduled_ist"] == "09:55"
    assert hops[1]["turnaround_slack_min"] == 30
    # final arrival airport closes the chain
    assert hops[-1]["airport"] == "VIDP"


def test_convert_rotation_skips_sparse_aircraft():
    assert convert_rotation(recon_rotation([])) == []
    assert convert_rotation({"registration": "VT-X", "legs": []}) == []


def test_select_rotations_requires_coverage_and_size():
    coverage = {"VIDP", "VOBL", "VOHS"}
    good = {
        "registration": "VT-GD",
        "legs": [
            {"from_airport": "VIDP", "to_airport": "VOBL", "depart_epoch": utc_epoch(1), "arrive_epoch": utc_epoch(3)},
            {"from_airport": "VOBL", "to_airport": "VOHS", "depart_epoch": utc_epoch(4), "arrive_epoch": utc_epoch(5)},
            {"from_airport": "VOHS", "to_airport": "VIDP", "depart_epoch": utc_epoch(6), "arrive_epoch": utc_epoch(7)},
        ],
    }
    uncovered = {
        "registration": "VT-NC",
        "legs": [
            {"from_airport": "VIDP", "to_airport": "VOTV", "depart_epoch": utc_epoch(1), "arrive_epoch": utc_epoch(3)},
            {"from_airport": "VOTV", "to_airport": "VIDP", "depart_epoch": utc_epoch(4), "arrive_epoch": utc_epoch(5)},
            {"from_airport": "VIDP", "to_airport": "VOTV", "depart_epoch": utc_epoch(6), "arrive_epoch": utc_epoch(8)},
        ],
    }
    tiny = {
        "registration": "VT-TY",
        "legs": [
            {"from_airport": "VIDP", "to_airport": "VOBL", "depart_epoch": utc_epoch(1), "arrive_epoch": utc_epoch(3)},
        ],
    }
    selected = select_rotations({"a": good, "b": uncovered, "c": tiny}, coverage, min_legs=3)
    keys = [key for key, _ in selected]
    assert keys == ["VT-GD"]
