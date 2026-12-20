"""bake_weather_grid.py — bake the planetary replay weather grid into a static asset.

the replay archive for a fixed historical date is immutable, so the demo never
needs to hit the rate-limited open-meteo api at runtime. fetches the archive in
latitude bands (url length discipline), extracts the single replay hour, writes
a compact json asset the frontend loads directly.

usage: python3 bake_weather_grid.py <mode> <archive_date> <out_path>
  e.g. python3 bake_weather_grid.py delhi_meltdown 2025-12-19 \
       ../../web/public/weather-grids/delhi_meltdown.json

provenance: ERA5 reanalysis via the open-meteo archive api (CC-BY 4.0) — the
output asset must keep the ERA5_OPENMETEO_ARCHIVE label end to end.
"""

import json
import sys
import time
import urllib.request

STEP = 6
LAT_NORTH, LAT_SOUTH = 72, -54
LON_WEST, LON_EAST = -180, 180
BAND_ROWS = 6
VARIABLES = "wind_speed_80m,wind_direction_80m,precipitation,cloud_cover,relative_humidity_2m"
REPLAY_HOUR_INDEX = 0  # matches REPLAY_ARCHIVE_HOUR_UTC in web/src/globe/weatherGrid.ts


def grid_points():
    lats = []
    lons = []
    rows = int((LAT_NORTH - LAT_SOUTH) / STEP) + 1
    cols = int((LON_EAST - LON_WEST) / STEP) + 1
    for row in range(rows):
        for col in range(cols):
            lats.append(LAT_NORTH - row * STEP)
            lons.append(LON_WEST + col * STEP)
    return lats, lons, cols, rows


def fetch_band(mode_date, lats, lons, retries=100):
    qs = "latitude=" + ",".join(str(v) for v in lats) + "&longitude=" + ",".join(str(v) for v in lons)
    url = (
        "https://archive-api.open-meteo.com/v1/archive?" + qs
        + f"&start_date={mode_date}&end_date={mode_date}"
        + f"&hourly={VARIABLES}&wind_speed_unit=ms&timezone=UTC"
    )
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(url, timeout=120) as resp:
                return json.loads(resp.read())
        except Exception as exc:  # noqa: BLE001 — retry everything, the api is flaky under load
            # daily quota (weighted by location count — one full grid is ~1.3k
            # weighted calls) resets at utc midnight, so patience must scale to
            # hours, not minutes
            wait = min(600, 120 + 30 * attempt)
            print(f"  band attempt {attempt + 1} failed ({type(exc).__name__}), waiting {wait}s", flush=True)
            time.sleep(wait)
    raise RuntimeError("band fetch exhausted retries — archive api still rate limiting")


def meteo_uv(speed, direction_deg):
    import math
    rad = math.radians(direction_deg)
    return -speed * math.sin(rad), -speed * math.cos(rad)


def bake_one(mode, archive_date, out_path):
    lats, lons, cols, rows = grid_points()
    expected = cols * rows
    print(f"grid {cols}x{rows} = {expected} cells, fetching in bands of {BAND_ROWS} rows", flush=True)

    cells = []
    for row in range(0, rows, BAND_ROWS):
        start = row * cols
        end = min((row + BAND_ROWS) * cols, len(lats))
        print(f"band rows {row}..{min(row + BAND_ROWS, rows) - 1} ({end - start} cells)", flush=True)
        band = fetch_band(archive_date, lats[start:end], lons[start:end])
        if isinstance(band, dict):
            band = [band]
        cells.extend(band)
        time.sleep(4)  # be polite — the archive api rate limits aggressively

    if len(cells) != expected:
        raise RuntimeError(f"cell count mismatch: expected {expected}, got {len(cells)}")

    u, v, precip, cloud, humidity = [], [], [], [], []
    valid_time = ""
    for cell in cells:
        hourly = cell["hourly"]
        h = REPLAY_HOUR_INDEX
        valid_time = valid_time or hourly["time"][h]
        speed = hourly["wind_speed_80m"][h] or 0
        direction = hourly["wind_direction_80m"][h] or 0
        uu, vv = meteo_uv(speed, direction)
        u.append(round(uu, 2))
        v.append(round(vv, 2))
        precip.append(hourly["precipitation"][h] or 0)
        cloud.append(hourly["cloud_cover"][h] or 0)
        humidity.append(hourly["relative_humidity_2m"][h] or 0)

    payload = {
        "rectangle": {"west": LON_WEST, "south": LAT_SOUTH, "east": LON_EAST, "north": LAT_NORTH},
        "width": cols,
        "height": rows,
        "u": u,
        "v": v,
        "precipitation": precip,
        "cloudCover": cloud,
        "humidity": humidity,
        "validTimeUtc": valid_time,
        "sourceLabel": "ERA5_OPENMETEO_ARCHIVE",
    }
    import os
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w") as fh:
        json.dump(payload, fh, separators=(",", ":"))
    print(f"baked {len(u)} cells -> {out_path} ({os.path.getsize(out_path) // 1024}KB)", flush=True)


def main():
    # bake both replay modes in one process — sequential, polite, patient
    bake_one("delhi_meltdown", "2025-12-19", sys.argv[1] if len(sys.argv) > 1 else "../../web/public/weather-grids/delhi_meltdown.json")
    bake_one("clear_morning", "2026-01-25", sys.argv[2] if len(sys.argv) > 2 else "../../web/public/weather-grids/clear_morning.json")


if __name__ == "__main__":
    main()
