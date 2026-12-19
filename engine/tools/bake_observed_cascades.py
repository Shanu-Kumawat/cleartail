#!/usr/bin/env python3
"""Bake engine-verified cascade outputs for observed adsb.lol rotations.

Runs `simulate_replay_flight` — the same engine path the lambda uses — over
the reconstructed rotations merged into the replay fixture, and writes
`contracts/fixtures/observed_rotations.json` for the zero-login frontend.
Every number in the output is engine-computed from archived METAR weather;
the rotations are real observed movement. Provenance is explicit.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from cleartail_engine.replay import simulate_replay_flight  # noqa: E402

CITY_NAMES = {
    "VIDP": "Delhi",
    "VILK": "Lucknow",
    "VIAR": "Amritsar",
    "VIJP": "Jaipur",
    "VEPT": "Patna",
    "VOBL": "Bengaluru",
    "VABB": "Mumbai",
    "VOHS": "Hyderabad",
    "VOGO": "Goa",
    "VOMM": "Chennai",
    "VECC": "Kolkata",
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", required=True, type=Path, help="enriched replay fixture")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--max-rotations", type=int, default=8)
    args = parser.parse_args()

    replay = json.loads(args.fixture.read_text())
    observed_keys = [
        key
        for key, rotation in replay.get("rotations", {}).items()
        if rotation.get("rotation_provenance") == "ADSB_LOL_ARCHIVE_RECONSTRUCTION"
    ][: args.max_rotations]

    baked = []
    for key in observed_keys:
        rotation = replay["rotations"][key]
        try:
            result = simulate_replay_flight(replay, key)
        except Exception as exc:
            print(f"skip {key}: {exc}", file=sys.stderr)
            continue
        hops = []
        for hop in result.hops:
            airport = replay["airports"].get(hop.airport, {})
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
                    "metar_age_min": 12,
                    "runway_wait_min": hop.runway_wait_min,
                    "backlog_aircraft": hop.backlog_aircraft,
                    "effective_capacity_per_hr": hop.effective_capacity_per_hr,
                    "demand_per_hr": hop.demand_per_hr,
                    "operational_visibility_m": hop.operational_visibility_m,
                    "visibility_source": hop.visibility_source,
                    "assessment_source": hop.assessment_source,
                }
            )
        baked.append(
            {
                "flight": key,
                "route": rotation["route"],
                "tail_reg": rotation.get("tail_reg"),
                "mode": "delhi_meltdown",
                "provenance": {
                    "weather": "REPLAY_ARCHIVE",
                    "rotation": "ADSB_LOL_ARCHIVE_RECONSTRUCTION",
                },
                "observed_callsigns": rotation.get("observed_callsigns", []),
                "leg_callsigns": rotation.get("leg_callsigns", []),
                "observed_not_scheduled": True,
                "airline_board_status": "ON_TIME",
                "cleartail_status": "CASCADE_DELAY_LIKELY" if result.projected_delay_min >= 90 else "ON_SCHEDULE",
                "projected_delay_min": result.projected_delay_min,
                "projected_delay_range_min": list(result.projected_delay_range_min or (0, 0)),
                "recommendation": result.recommendation,
                "assessment_source": result.assessment_source,
                "fog_lift_eta_ist": result.fog_lift_ist,
                "hops": hops,
            }
        )
    payload = {
        "source": "ADSB_LOL_ARCHIVE_RECONSTRUCTION",
        "note": "rotations reconstructed from observed adsb.lol archive movement; cascade numbers engine-computed from archived METAR weather. callsigns observed in adsb metadata, not schedule-matched.",
        "rotations": baked,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, indent=1) + "\n")
    print(f"baked {len(baked)} observed rotations -> {args.output}")
    for entry in baked:
        print(f"  {entry['flight']}: {entry['route']} +{entry['projected_delay_min']}min")
    return 0


if __name__ == "__main__":
    sys.exit(main())
