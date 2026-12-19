#!/usr/bin/env python3
"""Convert adsb.lol reconstructed rotations into replay-fixture rotations.

The reconstruction identifies aircraft by registration/icao24 (the archive
carries no callsigns) and times are observed, not scheduled. Converted
rotations therefore key by registration and carry
`rotation_provenance: ADSB_LOL_ARCHIVE_RECONSTRUCTION` — never a flight
number. Turnaround slack is derived from observed ground dwell minus a
minimum turnaround, capped so overnight parking is not treated as slack.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
MIN_TURNAROUND_MIN = 25
MAX_SLACK_MIN = 90


def ground_slack_min(dwell_seconds: float) -> int:
    slack = int(dwell_seconds // 60) - MIN_TURNAROUND_MIN
    return max(0, min(MAX_SLACK_MIN, slack))


def ist_hhmm(epoch_utc: float) -> str:
    return datetime.fromtimestamp(epoch_utc, tz=timezone.utc).astimezone(IST).strftime("%H:%M")


def convert_rotation(rotation: dict) -> list[dict]:
    """Build fixture hops from observed legs: departure hops plus closing arrival."""
    legs = rotation.get("legs") or []
    if not legs:
        return []
    hops = []
    for idx, leg in enumerate(legs):
        dwell = leg["depart_epoch"] - (legs[idx - 1]["arrive_epoch"] if idx > 0 else leg["depart_epoch"])
        hops.append(
            {
                "airport": leg["from_airport"],
                "scheduled_ist": ist_hhmm(leg["depart_epoch"]),
                "turnaround_slack_min": ground_slack_min(dwell) if idx > 0 else 0,
            }
        )
    final = legs[-1]
    hops.append(
        {
            "airport": final["to_airport"],
            "scheduled_ist": ist_hhmm(final["arrive_epoch"]),
            "turnaround_slack_min": 0,
        }
    )
    return hops


FOGBELT = {"VIDP", "VILK", "VIAR", "VIJP", "VEPT"}
# fog window on the replay morning, in UTC hours (IST 22:00 previous day to 11:30 IST)
FOG_WINDOW_UTC = (16.5, 30.0)  # wraps past midnight: hours 16.5-24 plus 0-6 of the day


def fogbelt_score(rotation: dict) -> float:
    """Higher = more demo-relevant: legs into/out of fogbelt airports during the
    morning fog window score highest; any fogbelt touch scores; else zero."""
    score = 0.0
    for leg in rotation.get("legs") or []:
        touches = leg["from_airport"] in FOGBELT or leg["to_airport"] in FOGBELT
        if not touches:
            continue
        score += 1.0
        dep_hour = (leg["depart_epoch"] % 86400) / 3600
        if dep_hour <= 6.5 or dep_hour >= 16.5:
            score += 2.0
    return score


def select_rotations(rotations: dict, coverage: set[str], min_legs: int = 3) -> list[tuple[str, dict]]:
    """Pick rotations fully inside airport coverage, keyed by registration,
    ranked by fogbelt-morning relevance."""
    scored: list[tuple[float, str, dict]] = []
    for icao24, rotation in sorted(rotations.items()):
        legs = rotation.get("legs") or []
        if len(legs) < min_legs:
            continue
        airports = {leg["from_airport"] for leg in legs} | {leg["to_airport"] for leg in legs}
        if not airports <= coverage:
            continue
        key = rotation.get("registration") or icao24
        hops = convert_rotation(rotation)
        if len(hops) < min_legs + 1:
            continue
        chain = [legs[0]["from_airport"]] + [leg["to_airport"] for leg in legs]
        callsigns = [leg.get("callsign") for leg in legs if leg.get("callsign")]
        scored.append(
            (
                fogbelt_score(rotation),
                key,
                {
                    "flight": None,
                    "route": "→".join(chain),
                    "tail_reg": rotation.get("registration"),
                    "rotation_provenance": "ADSB_LOL_ARCHIVE_RECONSTRUCTION",
                    "observed_not_scheduled": True,
                    "observed_callsigns": callsigns,
                    "leg_callsigns": [leg.get("callsign") for leg in legs],
                    "hops": hops,
                },
            )
        )
    scored.sort(key=lambda item: item[0], reverse=True)
    return [(key, rotation) for _, key, rotation in scored]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reconstruction", required=True, type=Path)
    parser.add_argument("--fixture-in", required=True, type=Path)
    parser.add_argument("--fixture-out", required=True, type=Path)
    parser.add_argument("--min-legs", type=int, default=3)
    parser.add_argument("--max-rotations", type=int, default=24)
    args = parser.parse_args()

    recon = json.loads(args.reconstruction.read_text())
    fixture = json.loads(args.fixture_in.read_text())
    coverage = set(fixture.get("ops_profiles", {})) & set(fixture.get("airports", {}))
    selected = select_rotations(recon.get("rotations", {}), coverage, min_legs=args.min_legs)

    merged = dict(fixture)
    rotations = dict(merged.get("rotations", {}))
    for key, rotation in selected[: args.max_rotations]:
        rotations[key] = rotation
    merged["rotations"] = rotations
    provenance = set((merged.get("assumptions") or {}).get("rotation_sources", []))
    provenance.add("ADSB_LOL_ARCHIVE_RECONSTRUCTION")
    merged.setdefault("assumptions", {})["rotation_sources"] = sorted(provenance)
    args.fixture_out.parent.mkdir(parents=True, exist_ok=True)
    args.fixture_out.write_text(json.dumps(merged, indent=1) + "\n")
    print(f"coverage airports: {len(coverage)}")
    print(f"selected rotations: {len(selected)} (merged {min(len(selected), args.max_rotations)})")
    print(f"written: {args.fixture_out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
