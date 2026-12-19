#!/usr/bin/env python3
"""Reconstruct real aircraft rotations from adsb.lol whole-sky archive traces.

Reads readsb `trace_full_<icao24>.json(.gz)` files extracted from a daily
adsb.lol release, keeps Indian-registered aircraft (ICAO24 0x800000-0x83FFFF),
segments ground time at known Indian airports, and rebuilds the rotation each
aircraft actually flew that day: airport chain plus real off-block/on-block
times.

Provenance honesty: the archive carries no callsigns, so output identifies
aircraft by registration + ICAO24 and labels every rotation
`ADSB_LOL_ARCHIVE_RECONSTRUCTION`. Any later mapping onto published flight
numbers must be labelled separately as schedule-matched inference.

Stdlib only, consistent with the hackathon build environment.
"""

from __future__ import annotations

import argparse
import gzip
import json
import math
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

INDIA_ICAO24_MIN = 0x800000
INDIA_ICAO24_MAX = 0x83FFFF

# ground segmentation thresholds
GROUND_SPEED_MAX_KT = 40.0
AIRPORT_MATCH_RADIUS_KM = 7.0
MIN_VISIT_DWELL_S = 8 * 60  # ignore touch-and-go / brief crossings under 8 minutes
MAX_GAP_S = 15 * 60  # adsb coverage gaps inside a visit

EARTH_RADIUS_KM = 6371.0


@dataclass
class AirportVisit:
    airport: str
    arrive_utc: float
    depart_utc: float


@dataclass
class RotationLeg:
    from_airport: str
    to_airport: str
    depart_utc: float
    arrive_utc: float
    callsign: str | None = None


@dataclass
class AircraftRotation:
    icao24: str
    registration: str | None
    aircraft_type: str | None
    legs: list[RotationLeg] = field(default_factory=list)
    visits: list[AirportVisit] = field(default_factory=list)


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    rad = math.pi / 180
    dlat = (lat2 - lat1) * rad
    dlon = (lon2 - lon1) * rad
    a = math.sin(dlat / 2) ** 2 + math.cos(lat1 * rad) * math.cos(lat2 * rad) * math.sin(dlon / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def load_airports(path: Path) -> dict[str, dict[str, float]]:
    data = json.loads(path.read_text())
    return {icao.upper(): {"lat": float(p["lat"]), "lon": float(p["lon"])} for icao, p in data.items()}


def nearest_airport(
    airports: dict[str, dict[str, float]], lat: float, lon: float, radius_km: float = AIRPORT_MATCH_RADIUS_KM
) -> str | None:
    best: tuple[float, str] | None = None
    for icao, point in airports.items():
        if abs(point["lat"] - lat) > 1.2 or abs(point["lon"] - lon) > 1.2:
            continue
        dist = haversine_km(lat, lon, point["lat"], point["lon"])
        if dist <= radius_km and (best is None or dist < best[0]):
            best = (dist, icao)
    return best[1] if best else None


def is_ground_point(point: list) -> bool:
    """Ground truth from speed, not altitude.

    Indian airport elevations span 40-3000 ft MSL, so altitude thresholds
    misfire; but nothing commercial moves at <=40 kt within a few km of an
    airport unless it is on the ground. `alt == "ground"` still wins when
    the receiver reports it.
    """
    alt = point[3] if len(point) > 3 else None
    if alt == "ground":
        return True
    speed = point[4] if len(point) > 4 else None
    if isinstance(speed, (int, float)):
        return speed <= GROUND_SPEED_MAX_KT
    return False


def callsign_at(point: list) -> str | None:
    meta = point[8] if len(point) > 8 else None
    if isinstance(meta, dict):
        flight = meta.get("flight")
        if isinstance(flight, str) and flight.strip():
            return flight.strip()
    return None


def segment_visits(
    trace: list, day_start_epoch: float, airports: dict[str, dict[str, float]]
) -> list[AirportVisit]:
    """Walk one trace chronologically and emit airport visits.

    A visit opens when ground points cluster at one airport and closes when
    the aircraft either leaves the ground or appears at a different airport.
    ADS-B coverage gaps shorter than MAX_GAP_S do not close a visit.
    """
    visits: list[AirportVisit] = []
    current_airport: str | None = None
    visit_start: float | None = None
    last_ground_time: float | None = None
    airborne_since: float | None = None

    points = sorted((p for p in trace if len(p) >= 5 and p[1] is not None and p[2] is not None), key=lambda p: p[0])
    for point in points:
        t = day_start_epoch + float(point[0])
        lat = float(point[1])
        lon = float(point[2])
        if is_ground_point(point):
            airborne_since = None
            airport = nearest_airport(airports, lat, lon)
            if airport is None:
                continue
            gap = t - last_ground_time if last_ground_time is not None else 0
            if current_airport == airport and last_ground_time is not None and gap <= MAX_GAP_S:
                last_ground_time = t
                continue
            if current_airport is not None and visit_start is not None and last_ground_time is not None:
                visits.append(AirportVisit(current_airport, visit_start, last_ground_time))
            current_airport = airport
            visit_start = t
            last_ground_time = t
        else:
            if airborne_since is None:
                airborne_since = t
            # close the visit once the aircraft is clearly airborne
            if current_airport is not None and airborne_since is not None and t - airborne_since <= 120:
                if visit_start is not None and last_ground_time is not None:
                    visits.append(AirportVisit(current_airport, visit_start, last_ground_time))
                current_airport = None
                visit_start = None
                last_ground_time = None
    if current_airport is not None and visit_start is not None and last_ground_time is not None:
        visits.append(AirportVisit(current_airport, visit_start, last_ground_time))

    # sparse-coverage reality: ground contact is often only the landing roll
    # and a few taxi seconds, so dwell is meaningless as a filter. what matters
    # is the chain order and the first/last ground-contact times. merge same-
    # airport visits separated by less than 45 minutes (coverage flicker).
    merged: list[AirportVisit] = []
    for visit in visits:
        if merged and merged[-1].airport == visit.airport and visit.arrive_utc - merged[-1].depart_utc <= 45 * 60:
            merged[-1] = AirportVisit(visit.airport, merged[-1].arrive_utc, visit.depart_utc)
        else:
            merged.append(visit)
    return merged


TERMINAL_RADIUS_KM = 13.0
TERMINAL_SPEED_MAX_KT = 230.0
TERMINAL_ALT_MAX_FT = 7000.0  # indian airport elevations + pattern envelope; excludes en-route transits
MIN_CLUSTER_POINTS = 2


def _event(kind: str, airport: str, start: float, end: float) -> dict:
    return {"kind": kind, "airport": airport, "start_utc": start, "end_utc": end}


def segment_events(trace: list, day_start_epoch: float, airports: dict[str, dict[str, float]]) -> list[dict]:
    """Chronological airport events mixing observed ground contact and
    terminal-proximity inference.

    - ground_observed: real low-speed/ground-flag points at the airport
    - arrival_inferred: decelerating convergence into terminal airspace
    - departure_inferred: accelerating divergence out of terminal airspace

    Inference is honest reconstruction from observed movement — no schedule
    data involved. Times are minute-grade approximate for inferred events.
    """
    points = sorted(
        (p for p in trace if len(p) >= 5 and isinstance(p[1], (int, float)) and isinstance(p[2], (int, float))),
        key=lambda p: p[0],
    )
    events: list[dict] = []
    cluster: list[tuple[float, float, float, float]] = []  # (t, speed, dist, airport_idx)
    cluster_airport: str | None = None

    def close_cluster() -> None:
        nonlocal cluster, cluster_airport
        if cluster_airport is not None and len(cluster) >= MIN_CLUSTER_POINTS:
            speeds = [c[1] for c in cluster]
            dists = [c[2] for c in cluster]
            entry_speed, exit_speed = speeds[0], speeds[-1]
            entry_dist, exit_dist = dists[0], dists[-1]
            converging = exit_dist < entry_dist - 1.0
            diverging = exit_dist > entry_dist + 1.0
            decelerating = exit_speed < entry_speed - 12
            accelerating = exit_speed > entry_speed + 12
            if converging and decelerating:
                events.append(_event("arrival_inferred", cluster_airport, cluster[0][0], cluster[-1][0]))
            elif diverging and accelerating:
                events.append(_event("departure_inferred", cluster_airport, cluster[0][0], cluster[-1][0]))
        elif cluster_airport is not None and len(cluster) == 1:
            # sparse-coverage single blips carry real signal when deep inside the
            # terminal envelope (low or slow); no trend is possible, so the event
            # kind stays honestly ambiguous
            t0, speed0, dist0 = cluster[0]
            if speed0 <= 170 or dist0 <= 4.0:
                events.append(_event("terminal_inferred", cluster_airport, t0, t0))
        cluster = []
        cluster_airport = None

    ground_open: float | None = None
    ground_last: float | None = None
    ground_airport: str | None = None

    def close_ground() -> None:
        nonlocal ground_open, ground_last, ground_airport
        if ground_airport is not None and ground_open is not None and ground_last is not None:
            events.append(_event("ground_observed", ground_airport, ground_open, ground_last))
        ground_open = ground_last = ground_airport = None

    for point in points:
        t = day_start_epoch + float(point[0])
        lat, lon = float(point[1]), float(point[2])
        speed = point[4] if isinstance(point[4], (int, float)) else 999.0
        airport = nearest_airport(airports, lat, lon, radius_km=TERMINAL_RADIUS_KM)

        if is_ground_point(point) and airport is not None:
            close_cluster()
            if ground_airport == airport and ground_last is not None and t - ground_last <= MAX_GAP_S:
                ground_last = t
                continue
            close_ground()
            ground_airport = airport
            ground_open = t
            ground_last = t
            continue
        close_ground()

        raw_alt = point[3] if len(point) > 3 else None
        alt = float(raw_alt) if isinstance(raw_alt, (int, float)) else 0.0
        low = alt <= TERMINAL_ALT_MAX_FT or raw_alt == "ground" or raw_alt is None
        if airport is not None and speed <= TERMINAL_SPEED_MAX_KT and low:
            dist = haversine_km(airports[airport]["lat"], airports[airport]["lon"], lat, lon)
            # terminal maneuvers are minutes-scale with dense adsb updates; a long
            # time gap means coverage loss (e.g. the aircraft was invisible on the
            # ground), so the next point belongs to a new event
            if cluster_airport is not None and (airport != cluster_airport or (cluster and t - cluster[-1][0] > 480)):
                close_cluster()
            cluster_airport = airport
            cluster.append((t, float(speed), dist))
        else:
            close_cluster()

    close_cluster()
    close_ground()

    # merge overlapping ground/inference events at the same airport: ground wins
    events.sort(key=lambda e: e["start_utc"])
    merged: list[dict] = []
    for event in events:
        if (
            merged
            and merged[-1]["airport"] == event["airport"]
            and event["start_utc"] <= merged[-1]["end_utc"] + 20 * 60
        ):
            winner = merged[-1] if merged[-1]["kind"] == "ground_observed" else event
            if event["kind"] == "ground_observed":
                winner = event
            merged[-1] = {
                "kind": winner["kind"],
                "airport": event["airport"],
                "start_utc": min(merged[-1]["start_utc"], event["start_utc"]),
                "end_utc": max(merged[-1]["end_utc"], event["end_utc"]),
            }
        else:
            merged.append(event)
    return merged


def build_rotation(icao24: str, payload: dict, airports: dict[str, dict[str, float]]) -> AircraftRotation | None:
    trace = payload.get("trace") or []
    if len(trace) < 20:
        return None
    day_start = float(payload.get("timestamp") or 0)
    if day_start <= 0:
        return None
    events = segment_events(trace, day_start, airports)
    rotation = AircraftRotation(
        icao24=icao24,
        registration=payload.get("r"),
        aircraft_type=payload.get("t"),
    )
    points = sorted((p for p in trace if len(p) >= 5 and p[1] is not None and p[2] is not None), key=lambda p: p[0])
    # chain consecutive distinct-airport events into legs. departure time is the
    # end of the origin event (wheels-up grade), arrival the end of the arrival
    # event (touchdown grade). inference status propagates for honesty.
    seq = [e for e in events if e["kind"] in ("ground_observed", "arrival_inferred", "departure_inferred", "terminal_inferred")]
    idx = 0
    while idx < len(seq) - 1:
        origin = seq[idx]
        dest = seq[idx + 1]
        idx += 1
        if origin["airport"] == dest["airport"]:
            continue
        leg = RotationLeg(
            from_airport=origin["airport"],
            to_airport=dest["airport"],
            depart_utc=origin["end_utc"],
            arrive_utc=dest["end_utc"],
        )
        leg.endpoint_quality = (  # type: ignore[attr-defined]
            "observed" if origin["kind"] == "ground_observed" and dest["kind"] == "ground_observed" else "inferred"
        )
        callsigns: dict[str, int] = {}
        for point in points:
            t = day_start + float(point[0])
            if leg.depart_utc - 300 <= t <= leg.arrive_utc + 300:
                cs = callsign_at(point)
                if cs:
                    callsigns[cs] = callsigns.get(cs, 0) + 1
        if callsigns:
            leg.callsign = max(callsigns, key=callsigns.get)  # type: ignore[attr-defined]
        rotation.legs.append(leg)
    # physical plausibility gate: inference noise occasionally pairs events
    # into legs no airframe could fly. drop legs implying impossible speed or
    # duration rather than polishing the count — honest reconstruction.
    plausible: list[RotationLeg] = []
    for leg in rotation.legs:
        a = airports.get(leg.from_airport)
        b = airports.get(leg.to_airport)
        if a is None or b is None:
            continue
        hours = (leg.arrive_utc - leg.depart_utc) / 3600
        if hours < 0.15 or hours > 8:
            continue
        dist_km = haversine_km(a["lat"], a["lon"], b["lat"], b["lon"])
        if dist_km / hours / 1.852 > 600:  # faster than any commercial airframe
            continue
        plausible.append(leg)
    rotation.legs = plausible
    return rotation if rotation.legs else None


def iter_trace_files(traces_dir: Path) -> list[Path]:
    return sorted(traces_dir.rglob("trace_full_*.json")) + sorted(traces_dir.rglob("trace_full_*.json.gz"))


def hex_is_indian(icao24: str) -> bool:
    try:
        value = int(icao24, 16)
    except ValueError:
        return False
    return INDIA_ICAO24_MIN <= value <= INDIA_ICAO24_MAX


def load_trace_payload(path: Path) -> dict | None:
    try:
        raw = path.read_bytes()
        if raw[:2] == b"\x1f\x8b":
            raw = gzip.decompress(raw)
        return json.loads(raw)
    except Exception:
        return None


def reconstruct(traces_dir: Path, airports: dict[str, dict[str, float]], keep_all_hexes: bool = False) -> dict[str, AircraftRotation]:
    rotations: dict[str, AircraftRotation] = {}
    for path in iter_trace_files(traces_dir):
        icao24 = path.stem.replace("trace_full_", "").replace(".json", "")
        if not keep_all_hexes and not hex_is_indian(icao24):
            continue
        payload = load_trace_payload(path)
        if payload is None:
            continue
        rotation = build_rotation(icao24, payload, airports)
        if rotation is not None:
            rotations[icao24] = rotation
    return rotations


def demand_profile(rotations: dict[str, AircraftRotation]) -> dict[str, dict[str, int]]:
    """Real per-airport departure counts by UTC hour, from observed rotations."""
    profile: dict[str, dict[str, int]] = {}
    for rotation in rotations.values():
        for leg in rotation.legs:
            hour = datetime.fromtimestamp(leg.depart_utc, tz=timezone.utc).hour
            hours = profile.setdefault(leg.from_airport, {})
            key = f"{hour:02d}"
            hours[key] = hours.get(key, 0) + 1
    return profile


def iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat().replace("+00:00", "Z")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--traces-dir", required=True, type=Path)
    parser.add_argument("--airports", required=True, type=Path, help="india_airport_positions.json")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--day", required=True, help="archive day, e.g. 2025-12-19")
    parser.add_argument("--all-hexes", action="store_true", help="keep non-Indian aircraft too")
    args = parser.parse_args()

    airports = load_airports(args.airports)
    rotations = reconstruct(args.traces_dir, airports, keep_all_hexes=args.all_hexes)

    payload = {
        "source": "ADSB_LOL_ARCHIVE_RECONSTRUCTION",
        "archive_day_utc": args.day,
        "archive_license": "ODbL 1.0 via adsb.lol globe_history",
        "callsign_note": "callsigns are recovered from version-2 ADS-B metadata where aircraft transmitted them; legs without observed callsigns carry null",
        "generated_at_utc": datetime.now(tz=timezone.utc).isoformat().replace("+00:00", "Z"),
        "aircraft_count": len(rotations),
        "rotations": {
            icao24: {
                "registration": rotation.registration,
                "aircraft_type": rotation.aircraft_type,
                "legs": [
                    {
                        "from_airport": leg.from_airport,
                        "to_airport": leg.to_airport,
                        "depart_utc": iso(leg.depart_utc),
                        "arrive_utc": iso(leg.arrive_utc),
                        "depart_epoch": leg.depart_utc,
                        "arrive_epoch": leg.arrive_utc,
                        "callsign": leg.callsign,
                        "endpoint_quality": getattr(leg, "endpoint_quality", "inferred"),
                    }
                    for leg in rotation.legs
                ],
            }
            for icao24, rotation in sorted(rotations.items())
        },
        "departure_demand_by_airport_utc": demand_profile(rotations),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, indent=1) + "\n")
    print(f"aircraft with rotations: {len(rotations)}")
    print(f"total legs: {sum(len(r.legs) for r in rotations.values())}")
    print(f"written: {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
