import type { DemoMode } from "../types/cleartail";

export const WEATHER_LIVE_LABEL = "LIVE_OPENMETEO";
export const WEATHER_ARCHIVE_LABEL = "ERA5_OPENMETEO_ARCHIVE";

export interface WeatherGridRectangle {
  west: number;
  south: number;
  east: number;
  north: number;
}

export interface WeatherGrid {
  rectangle: WeatherGridRectangle;
  width: number;
  height: number;
  /** eastward wind component m/s, row-major north-to-south */
  u: Float32Array;
  /** northward wind component m/s, row-major north-to-south */
  v: Float32Array;
  /** precipitation mm, row-major north-to-south */
  precipitation: Float32Array;
  /** cloud cover percent, row-major north-to-south */
  cloudCover: Float32Array;
  /** relative humidity percent at 2m, row-major north-to-south */
  humidity: Float32Array;
  sourceLabel: typeof WEATHER_LIVE_LABEL | typeof WEATHER_ARCHIVE_LABEL;
  validTimeUtc: string;
}

// planetary theater grid: covers every latitude where meaningful traffic flies.
// 6° cells — broad-brush by design; the fog realism lives in the METAR-driven
// airport layer, not here.
const GLOBAL_RECTANGLE: WeatherGridRectangle = { west: -180, south: -54, east: 180, north: 72 };
const GRID_STEP_DEGREES = 6;
// open-meteo rejects urls past ~4k characters (414) — bands of 6 rows keep
// each batch well under the limit
const BAND_ROWS = 6;

const REPLAY_ARCHIVE_DATES: Partial<Record<DemoMode, string>> = {
  delhi_meltdown: "2025-12-19",
  clear_morning: "2026-01-25",
};
const REPLAY_ARCHIVE_HOUR_UTC = 0;

interface GridCoordinates {
  lats: number[];
  lons: number[];
  width: number;
  height: number;
}

export function weatherGridCoordinates(
  rectangle: WeatherGridRectangle = GLOBAL_RECTANGLE,
  stepDegrees: number = GRID_STEP_DEGREES
): GridCoordinates {
  const width = Math.floor((rectangle.east - rectangle.west) / stepDegrees) + 1;
  const height = Math.floor((rectangle.north - rectangle.south) / stepDegrees) + 1;
  const lats: number[] = [];
  const lons: number[] = [];
  for (let row = 0; row < height; row += 1) {
    for (let col = 0; col < width; col += 1) {
      lats.push(rectangle.north - row * stepDegrees);
      lons.push(rectangle.west + col * stepDegrees);
    }
  }
  return { lats, lons, width, height };
}

const HOURLY_VARIABLES = [
  "wind_speed_80m",
  "wind_direction_80m",
  "precipitation",
  "cloud_cover",
  "relative_humidity_2m",
].join(",");

function buildBandUrl(mode: DemoMode, lats: number[], lons: number[]): string {
  const latitude = lats.join(",");
  const longitude = lons.join(",");
  const archiveDate = REPLAY_ARCHIVE_DATES[mode];
  if (archiveDate) {
    return (
      "https://archive-api.open-meteo.com/v1/archive" +
      `?latitude=${latitude}&longitude=${longitude}` +
      `&start_date=${archiveDate}&end_date=${archiveDate}` +
      `&hourly=${HOURLY_VARIABLES}&wind_speed_unit=ms&timezone=UTC`
    );
  }
  return (
    "https://api.open-meteo.com/v1/forecast" +
    `?latitude=${latitude}&longitude=${longitude}` +
    `&hourly=${HOURLY_VARIABLES}&wind_speed_unit=ms&timezone=UTC&forecast_days=1`
  );
}

/**
 * One url per latitude band. Cells are row-major, so slicing contiguous
 * row ranges partitions the grid in fetch order — the concatenated responses
 * reassemble into the full grid with no reordering.
 */
export function buildOpenMeteoUrls(mode: DemoMode): string[] {
  const coords = weatherGridCoordinates();
  const urls: string[] = [];
  for (let row = 0; row < coords.height; row += BAND_ROWS) {
    const start = row * coords.width;
    const end = Math.min((row + BAND_ROWS) * coords.width, coords.lats.length);
    urls.push(buildBandUrl(mode, coords.lats.slice(start, end), coords.lons.slice(start, end)));
  }
  return urls;
}

export function meteoWindToUv(
  speedMs: number,
  directionDeg: number
): { u: number; v: number } {
  const radians = (directionDeg * Math.PI) / 180;
  return { u: -speedMs * Math.sin(radians), v: -speedMs * Math.cos(radians) };
}

interface OpenMeteoHourly {
  time: string[];
  wind_speed_80m?: Array<number | null>;
  wind_direction_80m?: Array<number | null>;
  precipitation?: Array<number | null>;
  cloud_cover?: Array<number | null>;
  relative_humidity_2m?: Array<number | null>;
}

interface OpenMeteoCell {
  hourly?: OpenMeteoHourly;
}

export function hourIndexForMode(mode: DemoMode, times: string[]): number {
  if (REPLAY_ARCHIVE_DATES[mode]) {
    return Math.min(REPLAY_ARCHIVE_HOUR_UTC, Math.max(0, times.length - 1));
  }
  const now = new Date();
  const nowHour = now.toISOString().slice(0, 13);
  const index = times.findIndex((t) => t.slice(0, 13) === nowHour);
  return index >= 0 ? index : 0;
}

export function parseOpenMeteoGrid(payload: OpenMeteoCell[] | OpenMeteoCell, mode: DemoMode): WeatherGrid {
  const cells = Array.isArray(payload) ? payload : [payload];
  const coords = weatherGridCoordinates();
  const expected = coords.width * coords.height;
  if (cells.length !== expected) {
    throw new Error(`open-meteo grid mismatch: expected ${expected} cells, got ${cells.length}`);
  }
  const u = new Float32Array(expected);
  const v = new Float32Array(expected);
  const precipitation = new Float32Array(expected);
  const cloudCover = new Float32Array(expected);
  const humidity = new Float32Array(expected);
  let validTimeUtc = "";
  for (let index = 0; index < cells.length; index += 1) {
    const hourly = cells[index]?.hourly;
    if (!hourly || !hourly.time.length) throw new Error("open-meteo cell missing hourly data");
    const hour = hourIndexForMode(mode, hourly.time);
    validTimeUtc = hourly.time[hour] ?? validTimeUtc;
    const speed = hourly.wind_speed_80m?.[hour] ?? 0;
    const direction = hourly.wind_direction_80m?.[hour] ?? 0;
    const uv = meteoWindToUv(speed, direction);
    u[index] = uv.u;
    v[index] = uv.v;
    precipitation[index] = hourly.precipitation?.[hour] ?? 0;
    cloudCover[index] = hourly.cloud_cover?.[hour] ?? 0;
    humidity[index] = hourly.relative_humidity_2m?.[hour] ?? 0;
  }
  return {
    rectangle: { ...GLOBAL_RECTANGLE },
    width: coords.width,
    height: coords.height,
    u,
    v,
    precipitation,
    cloudCover,
    humidity,
    sourceLabel: REPLAY_ARCHIVE_DATES[mode] ? WEATHER_ARCHIVE_LABEL : WEATHER_LIVE_LABEL,
    validTimeUtc,
  };
}

export function sampleScalarGrid(grid: {
  rectangle: WeatherGridRectangle;
  width: number;
  height: number;
}, values: ArrayLike<number>, lon: number, lat: number): number {
  const x = (lon - grid.rectangle.west) / (grid.rectangle.east - grid.rectangle.west);
  const y = (grid.rectangle.north - lat) / (grid.rectangle.north - grid.rectangle.south);
  const gx = Math.max(0, Math.min(grid.width - 1, x * (grid.width - 1)));
  const gy = Math.max(0, Math.min(grid.height - 1, y * (grid.height - 1)));
  const x0 = Math.floor(gx);
  const y0 = Math.floor(gy);
  const x1 = Math.min(grid.width - 1, x0 + 1);
  const y1 = Math.min(grid.height - 1, y0 + 1);
  const tx = gx - x0;
  const ty = gy - y0;
  const a = values[y0 * grid.width + x0] ?? 0;
  const b = values[y0 * grid.width + x1] ?? 0;
  const c = values[y1 * grid.width + x0] ?? 0;
  const d = values[y1 * grid.width + x1] ?? 0;
  return (a * (1 - tx) + b * tx) * (1 - ty) + (c * (1 - tx) + d * tx) * ty;
}

const cache = new Map<string, { at: number; grid: WeatherGrid }>();
const CACHE_TTL_MS = 15 * 60 * 1000;

/**
 * Replay modes never change — the archive for a fixed historical date is
 * immutable — so their grids ship as baked assets and the demo never depends
 * on the live rate-limited api. the bake itself carries full provenance.
 */
export function bakedGridUrl(mode: DemoMode): string | null {
  if (!REPLAY_ARCHIVE_DATES[mode]) return null;
  const base = (import.meta as { env?: { BASE_URL?: string } }).env?.BASE_URL ?? "/";
  return `${base}weather-grids/${mode}.json`;
}

interface BakedGridPayload {
  rectangle: WeatherGridRectangle;
  width: number;
  height: number;
  u: number[];
  v: number[];
  precipitation: number[];
  cloudCover: number[];
  humidity: number[];
  validTimeUtc: string;
  sourceLabel: string;
}

function gridFromBaked(payload: BakedGridPayload): WeatherGrid {
  return {
    rectangle: payload.rectangle,
    width: payload.width,
    height: payload.height,
    u: Float32Array.from(payload.u),
    v: Float32Array.from(payload.v),
    precipitation: Float32Array.from(payload.precipitation),
    cloudCover: Float32Array.from(payload.cloudCover),
    humidity: Float32Array.from(payload.humidity),
    validTimeUtc: payload.validTimeUtc,
    sourceLabel: WEATHER_ARCHIVE_LABEL,
  };
}

async function fetchWithRetry(url: string, fetchImpl: typeof fetch, attempts = 2): Promise<Response> {
  // retrying 429s aggressively is self-defeating: every attempt feeds the
  // rate limiter. one retry after a real pause, then fail fast — the baked
  // replay assets are the actual availability answer
  let lastError: unknown = null;
  for (let attempt = 0; attempt < attempts; attempt += 1) {
    try {
      const response = await fetchImpl(url);
      if (response.status !== 429) return response;
      lastError = new Error(`open-meteo 429`);
    } catch (error) {
      lastError = error;
    }
    if (attempt < attempts - 1) await new Promise((resolve) => setTimeout(resolve, 8000));
  }
  throw lastError instanceof Error ? lastError : new Error("open-meteo fetch failed");
}

export function clearWeatherGridCache(): void {
  cache.clear();
}

export async function fetchWeatherGrid(
  mode: DemoMode,
  fetchImpl: typeof fetch = fetch
): Promise<WeatherGrid> {
  const cacheKey = `weather-${mode}`;
  const hit = cache.get(cacheKey);
  if (hit && Date.now() - hit.at < CACHE_TTL_MS) return hit.grid;
  const baked = bakedGridUrl(mode);
  if (baked) {
    try {
      const response = await fetchImpl(baked);
      if (response.ok) {
        const grid = gridFromBaked((await response.json()) as BakedGridPayload);
        cache.set(cacheKey, { at: Date.now(), grid });
        return grid;
      }
    } catch {
      // baked asset missing or unreadable — fall through to the live archive api
    }
  }
  const urls = buildOpenMeteoUrls(mode);
  const payloads = await Promise.all(
    urls.map(async (url) => {
      const response = await fetchWithRetry(url, fetchImpl);
      if (!response.ok) throw new Error(`open-meteo ${response.status}`);
      return (await response.json()) as OpenMeteoCell[];
    })
  );
  const payload = payloads.flat();
  const grid = parseOpenMeteoGrid(payload, mode);
  cache.set(cacheKey, { at: Date.now(), grid });
  return grid;
}
