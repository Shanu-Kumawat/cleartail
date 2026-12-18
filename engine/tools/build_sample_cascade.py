#!/usr/bin/env python3
"""Regenerate contracts/fixtures/sample_cascade.json from the real replay archive."""

from __future__ import annotations

import json
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from cleartail_engine.replay import simulate_replay_flight  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "contracts" / "fixtures"
CITY_NAMES = {
    "VIDP": "Delhi IGI",
    "VILK": "Lucknow",
    "VIAR": "Amritsar",
    "VIJP": "Jaipur",
    "VEPT": "Patna",
    "VOBL": "Bangalore",
    "VABB": "Mumbai",
    "VOHS": "Hyderabad",
    "VOGO": "Goa",
    "VOMM": "Chennai",
    "VECC": "Kolkata",
}
STATIC_AGES = {"VIDP": 12, "VOHS": 14, "VOBL": 11}


def main() -> None:
    replay = json.loads((FIXTURES / "delhi_meltdown_replay.json").read_text(encoding="utf-8"))
    result = simulate_replay_flight(replay, "6E-214")
    rotation = replay["rotations"]["6E-214"]

    hops = []
    for hop in result.hops:
        airport = replay["airports"][hop.airport]
        hops.append(
            {
                "hop": hop.hop,
                "airport": hop.airport,
                "city": airport.get("city", CITY_NAMES.get(hop.airport, hop.airport)),
                "scheduled_ist": hop.scheduled_ist,
                "rvr_m": hop.rvr_m,
                "lvp_active": hop.lvp_active,
                "runway_rate_per_hr": round(hop.effective_capacity_per_hr or 0),
                "queue_backlog_min": hop.queue_backlog_min,
                "turnaround_slack_absorbed_min": hop.turnaround_slack_absorbed_min,
                "propagated_delay_min": hop.propagated_delay_min,
                "metar_age_min": STATIC_AGES.get(hop.airport, 12),
                "runway_wait_min": hop.runway_wait_min,
                "backlog_aircraft": hop.backlog_aircraft,
                "effective_capacity_per_hr": hop.effective_capacity_per_hr,
                "demand_per_hr": hop.demand_per_hr,
                "operational_visibility_m": hop.operational_visibility_m,
                "visibility_source": hop.visibility_source,
                "assessment_source": hop.assessment_source,
            }
        )

    vilk = replay["airports"]["VILK"]
    vabb = replay["airports"]["VABB"]
    sample = {
        "flight": "6E-214",
        "route": rotation["route"],
        "tail_reg": rotation["tail_reg"],
        "mode": "delhi_meltdown",
        "provenance": {
            "weather": "REPLAY_ARCHIVE",
            "rotation": "PUBLISHED_ROTATION_MODEL",
        },
        "airline_board_status": "ON_TIME",
        "cleartail_status": "CASCADE_DELAY_LIKELY" if result.projected_delay_min >= 90 else "ON_SCHEDULE",
        "projected_delay_min": result.projected_delay_min,
        "projected_delay_range_min": list(result.projected_delay_range_min or (result.projected_delay_min, result.projected_delay_min)),
        "recommendation": result.recommendation,
        "assessment_source": result.assessment_source,
        "fog_lift_eta_ist": result.fog_lift_ist,
        "hops": hops,
        "alternatives": [
            {
                "flight": "6E-519",
                "departure_ist": "11:45",
                "fare_delta_inr": 1900,
                "upstream_origin": "VILK",
                "upstream_min_rvr_m": vilk["rvr_m"],
                "touches_lvp_hub": bool(vilk["lvp_active"]),
                "cedar_decision": "DENY",
                "cedar_policy_id": "forbid-fog-tainted-rebook",
                "cedar_reason": f"Incoming aircraft originates from VILK (Lucknow) under RVR {vilk['rvr_m']}m LVP.",
            },
            {
                "flight": "QP-1402",
                "departure_ist": "12:15",
                "fare_delta_inr": 2800,
                "upstream_origin": "VABB",
                "upstream_min_rvr_m": vabb["rvr_m"],
                "touches_lvp_hub": bool(vabb["lvp_active"]),
                "cedar_decision": "ALLOW",
                "cedar_policy_id": "permit-clean-rebook",
                "cedar_reason": "Coastal Mumbai origin with zero North-India fog hops; within fare cap.",
            },
        ],
    }
    output = FIXTURES / "sample_cascade.json"
    output.write_text(json.dumps(sample, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {output}")


if __name__ == "__main__":
    main()
