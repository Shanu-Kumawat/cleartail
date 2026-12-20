import assert from "node:assert/strict";
import test from "node:test";
import {
  bakedGridUrl,
  clearWeatherGridCache,
  fetchWeatherGrid,
  buildOpenMeteoUrls,
  hourIndexForMode,
  weatherGridCoordinates,
  meteoWindToUv,
  parseOpenMeteoGrid,
  sampleScalarGrid,
  WEATHER_ARCHIVE_LABEL,
  WEATHER_LIVE_LABEL,
} from "../globe/weatherGrid";

test("weatherGridCoordinates covers the planet north-to-south in row-major order", () => {
  const coords = weatherGridCoordinates();
  assert.equal(coords.width, 61);
  assert.equal(coords.height, 22);
  assert.equal(coords.lats.length, 1342);
  assert.equal(coords.lats[0], 72);
  assert.equal(coords.lons[0], -180);
  assert.equal(coords.lats[1], 72);
  assert.equal(coords.lons[1], -174);
  // row 2 begins one band step further south
  assert.equal(coords.lats[61], 66);
});

test("buildOpenMeteoUrls bands the planet and uses the archive api for replay", () => {
  const meltdown = buildOpenMeteoUrls("delhi_meltdown");
  // 22 rows in bands of 6 → 4 banded requests
  assert.equal(meltdown.length, 4);
  for (const url of meltdown) {
    assert.equal(url.startsWith("https://archive-api.open-meteo.com"), true);
    assert.equal(url.includes("start_date=2025-12-19"), true);
    // url length discipline — the whole point of banding
    assert.ok(url.length < 4000, `band url too long: ${url.length}`);
  }
  const clear = buildOpenMeteoUrls("clear_morning");
  assert.equal(clear[0].includes("start_date=2026-01-25"), true);
});

test("buildOpenMeteoUrls uses the forecast api for live mode", () => {
  const live = buildOpenMeteoUrls("live");
  assert.equal(live[0].startsWith("https://api.open-meteo.com"), true);
  assert.equal(live[0].includes("forecast_days=1"), true);
});

test("meteoWindToUv converts meteorological direction to vector components", () => {
  const north = meteoWindToUv(10, 0);
  assert.equal(Math.abs(north.u) < 1e-9, true);
  assert.equal(north.v, -10);
  const west = meteoWindToUv(10, 270);
  assert.equal(west.u, 10);
  assert.equal(Math.abs(west.v) < 1e-9, true);
});

function fakeCells(count: number): unknown[] {
  const hourly = {
    time: ["2025-12-19T00:00", "2025-12-19T01:00"],
    wind_speed_80m: [5, 6],
    wind_direction_80m: [300, 300],
    precipitation: [0.4, 0],
    cloud_cover: [80, 60],
  };
  return Array.from({ length: count }, () => ({ hourly }));
}

test("parseOpenMeteoGrid builds typed arrays and labels archive provenance", () => {
  const grid = parseOpenMeteoGrid(fakeCells(1342) as never, "delhi_meltdown");
  assert.equal(grid.width, 61);
  assert.equal(grid.height, 22);
  assert.equal(grid.u.length, 1342);
  assert.equal(Math.abs(grid.precipitation[0] - 0.4) < 1e-6, true);
  assert.equal(grid.cloudCover[0], 80);
  assert.equal(grid.sourceLabel, WEATHER_ARCHIVE_LABEL);
  assert.equal(grid.validTimeUtc, "2025-12-19T00:00");
});

test("parseOpenMeteoGrid labels live mode provenance", () => {
  const grid = parseOpenMeteoGrid(fakeCells(1342) as never, "live");
  assert.equal(grid.sourceLabel, WEATHER_LIVE_LABEL);
});

test("parseOpenMeteoGrid rejects a wrong cell count", () => {
  assert.throws(() => parseOpenMeteoGrid(fakeCells(10) as never, "live"), /grid mismatch/);
});

test("hourIndexForMode picks the scenario midnight hour for replay", () => {
  assert.equal(hourIndexForMode("delhi_meltdown", ["a", "b"]), 0);
});

test("sampleScalarGrid interpolates bilinearly inside the rectangle", () => {
  const grid = {
    rectangle: { west: 0, south: 0, east: 10, north: 10 },
    width: 2,
    height: 2,
  };
  const values = new Float32Array([0, 10, 20, 30]);
  assert.equal(sampleScalarGrid(grid, values, 0, 10), 0);
  assert.equal(sampleScalarGrid(grid, values, 10, 10), 10);
  assert.equal(sampleScalarGrid(grid, values, 0, 0), 20);
  assert.equal(sampleScalarGrid(grid, values, 5, 5), 15);
});

test("bakedGridUrl ships for replay modes and not for live", () => {
  const delhi = bakedGridUrl("delhi_meltdown");
  const clear = bakedGridUrl("clear_morning");
  assert.ok(delhi && delhi.endsWith("weather-grids/delhi_meltdown.json"));
  assert.ok(clear && clear.endsWith("weather-grids/clear_morning.json"));
  assert.equal(bakedGridUrl("live"), null);
});

test("fetchWeatherGrid prefers the baked asset for replay modes", async () => {
  clearWeatherGridCache();
  const requested: string[] = [];
  const cells = 61 * 22;
  const bakedPayload = {
    rectangle: { west: -180, south: -54, east: 180, north: 72 },
    width: 61,
    height: 22,
    u: new Array(cells).fill(1),
    v: new Array(cells).fill(2),
    precipitation: new Array(cells).fill(0),
    cloudCover: new Array(cells).fill(50),
    humidity: new Array(cells).fill(90),
    validTimeUtc: "2025-12-19T00:00",
    sourceLabel: "ERA5_OPENMETEO_ARCHIVE",
  };
  const fakeFetch = (async (url: string) => {
    requested.push(url);
    return {
      ok: true,
      status: 200,
      json: async () => bakedPayload,
    } as Response;
  }) as unknown as typeof fetch;
  const grid = await fetchWeatherGrid("delhi_meltdown", fakeFetch);
  assert.equal(requested.length, 1, "exactly one request — never fans out to the api");
  assert.ok(requested[0].includes("weather-grids/delhi_meltdown.json"));
  assert.ok(!requested[0].includes("open-meteo"), "archive api untouched when the bake lands");
  assert.equal(grid.u.length, cells);
  assert.equal(grid.width, 61);
  assert.equal(grid.sourceLabel, WEATHER_ARCHIVE_LABEL);
});

test("fetchWeatherGrid falls back to the api when the bake is missing", async () => {
  clearWeatherGridCache();
  const requested: string[] = [];
  const rows = 22;
  const cols = 61;
  const bandRows = 6;
  const cell = (lat: number, lon: number) => ({
    latitude: lat,
    longitude: lon,
    hourly: {
      time: ["2025-12-19T00:00"],
      wind_speed_80m: [5],
      wind_direction_80m: [270],
      precipitation: [0],
      cloud_cover: [50],
      relative_humidity_2m: [90],
    },
  });
  const fakeFetch = (async (url: string) => {
    requested.push(url);
    if (url.includes("weather-grids")) {
      return { ok: false, status: 404, json: async () => ({}) } as Response;
    }
    // parse the banded open-meteo request back into cells row-major
    const params = new URL(url).searchParams;
    const lats = (params.get("latitude") ?? "").split(",").map(Number);
    const lons = (params.get("longitude") ?? "").split(",").map(Number);
    // the batch api pairs latitude[i] with longitude[i] — not a cartesian product
    const cells: ReturnType<typeof cell>[] = [];
    for (let i = 0; i < lats.length; i += 1) cells.push(cell(lats[i], lons[i]));
    return { ok: true, status: 200, json: async () => cells } as Response;
  }) as unknown as typeof fetch;
  const grid = await fetchWeatherGrid("delhi_meltdown", fakeFetch);
  const bandCount = Math.ceil(rows / bandRows);
  assert.equal(
    requested.filter((u) => u.includes("open-meteo")).length,
    bandCount,
    "fans out to the banded archive api only when the bake is absent"
  );
  assert.equal(grid.u.length, rows * cols);
});
