"""build_world_runways.py — bake real runway layouts for the theater airport set.

reads OurAirports runways.csv (public domain) and emits a compact generated
typescript module: for every theater airport, its real runways as low-end
threshold position, true heading, and length. the frontend builds on-demand
exaggerated dioramas from these when a judge enters a tower view — real
geometry, schematic scale (consistent with the miniature planet's labeling).

usage: python3 build_world_runways.py runways.csv ../../web/src/globe/worldTheater.ts \
       ../../web/src/globe/worldRunways.ts
"""

import csv
import json
import re
import sys


def theater_icaos(path):
    src = open(path).read()
    return set(re.findall(r'\{\s*"?icao"?:\s*"([A-Z0-9]{3,4})"', src))


def main():
    csv_path, theater_path, out_path = sys.argv[1], sys.argv[2], sys.argv[3]
    airports_csv = sys.argv[4] if len(sys.argv) > 4 else None
    wanted = theater_icaos(theater_path)
    runways = {}
    with open(csv_path) as fh:
        for row in csv.DictReader(fh):
            ident = row["airport_ident"]
            if ident not in wanted or row["closed"] == "1":
                continue
            try:
                lat = float(row["le_latitude_deg"])
                lon = float(row["le_longitude_deg"])
                hdg = float(row["le_heading_degT"])
                length = int(float(row["length_ft"]))
            except (TypeError, ValueError):
                continue  # runway rows without surveyed thresholds are useless here
            if length < 3000:
                continue  # theater airports sometimes carry feeder strips; large-aircraft only
            try:
                width = int(float(row["width_ft"]))
            except (TypeError, ValueError):
                width = 0
            runways.setdefault(ident, []).append(
                [round(lat, 4), round(lon, 4), round(hdg), length, width]
            )
    # longest first so index 0 is the primary runway
    for ident in runways:
        runways[ident].sort(key=lambda r: -r[3])
    covered = len(runways)
    total = len(wanted)
    print(f"{covered}/{total} theater airports have surveyed runways")

    elevations = {}
    if airports_csv:
        ft_to_m = 0.3048
        with open(airports_csv) as fh:
            for row in csv.DictReader(fh):
                for key in (row["ident"], row["icao_code"], row["gps_code"], row["local_code"]):
                    if key and key in wanted and key not in elevations:
                        try:
                            elevations[key] = round(float(row["elevation_ft"]) * ft_to_m)
                        except (TypeError, ValueError):
                            pass
        print(f"{len(elevations)}/{total} theater airports have field elevations")

    body = json.dumps(runways, separators=(",", ":")).replace("],", "],")
    elevations_body = json.dumps(elevations, separators=(",", ":"))
    out = f'''/**
 * worldRunways.ts — real runway layouts per theater airport: low-end threshold
 * [lat, lon], true heading, length ft, width ft. OurAirports (public domain) — see
 * web/THIRD_PARTY_NOTICES.md. GENERATED — regenerate via
 * engine/tools/build_world_runways.py. Schematic dioramas are built from these
 * at exaggerated miniature scale; positions and bearings are real, size is not.
 */

export type BakedRunway = [lat: number, lon: number, headingDeg: number, lengthFt: number, widthFt: number];

export const WORLD_RUNWAYS: Record<string, BakedRunway[]> = {body};

/** field elevation metres — lift ops geometry by this or it buries under photogrammetry mesh */
export const WORLD_AIRPORT_ELEVATIONS_M: Record<string, number> = {elevations_body};
'''
    open(out_path, "w").write(out)
    import os
    print(f"wrote {out_path} ({os.path.getsize(out_path) // 1024}KB)")


if __name__ == "__main__":
    main()
