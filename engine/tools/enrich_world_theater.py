"""enrich_world_theater.py — rebake worldTheater.ts preserving the exact theater
airport set (positions, traffic routes) while joining real airport metadata
(name, municipality, iata) from OurAirports airports.csv (public domain).

the original bake was ad-hoc and positions are load-bearing: traffic routes and
the runway bake key off this file's icao set. so this tool reads the CURRENT
module, keeps every entry exactly as-is, and only appends metadata fields.

usage: python3 enrich_world_theater.py airports.csv ../../web/src/globe/worldTheater.ts
"""

import csv
import json
import re
import sys


def main():
    csv_path, theater_path = sys.argv[1], sys.argv[2]
    src = open(theater_path).read()

    # metadata join keys: large airports carry their icao in ident, but several
    # theater fields are medium airports keyed differently — try every code column
    meta = {}
    with open(csv_path) as fh:
        for row in csv.DictReader(fh):
            record = {
                "name": row["name"],
                "city": row["municipality"],
                "iata": row["iata_code"],
                "country": row["iso_country"],
            }
            for key in (row["ident"], row["icao_code"], row["gps_code"], row["local_code"]):
                if key and key not in meta:
                    meta[key] = record

    airports_block = re.search(r"export const WORLD_AIRPORTS[^=]*= (\[.*?\]);", src, re.S).group(1)
    entries = re.findall(r'\{icao:"([A-Z0-9]{3,4})",lat:([-\d.]+),lon:([-\d.]+)\}', airports_block)
    routes_block = re.search(r"export const WORLD_TRAFFIC_ROUTES[^=]*= (\[.*?\]);?\s*$", src, re.S).group(1)

    enriched = []
    missed = []
    for icao, lat, lon in entries:
        m = meta.get(icao)
        if not m or not m["name"]:
            missed.append(icao)
            m = {"name": "", "city": "", "iata": "", "country": ""}
        enriched.append({
            "icao": icao,
            "lat": float(lat),
            "lon": float(lon),
            "name": m["name"],
            "city": m["city"],
            "iata": m["iata"],
        })

    out = f'''/**
 * worldTheater.ts — global airport + traffic context. Geographic filler only:
 * no weather, delay, or operational state is known or implied for these airports.
 * Positions and names: OurAirports (public domain) — see web/THIRD_PARTY_NOTICES.md.
 * GENERATED — regenerate via engine/tools/enrich_world_theater.py.
 */

export interface WorldAirport {{
  icao: string;
  lat: number;
  lon: number;
  name: string;
  city: string;
  iata: string;
}}

export const WORLD_AIRPORTS: WorldAirport[] = {json.dumps(enriched, separators=(",", ":"))};

export const WORLD_TRAFFIC_ROUTES: Array<[string, string]> = {routes_block};
'''
    open(theater_path, "w").write(out)
    print(f"{len(enriched)} airports enriched, {len(missed)} without metadata: {sorted(missed)[:8]}")


if __name__ == "__main__":
    main()
