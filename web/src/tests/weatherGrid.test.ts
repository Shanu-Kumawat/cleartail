import assert from "node:assert/strict";
import test from "node:test";
import {
  buildOpenMeteoUrl,
  hourIndexForMode,
  indiaGridCoordinates,
  meteoWindToUv,
  parseOpenMeteoGrid,
  sampleScalarGrid,
  WEATHER_ARCHIVE_LABEL,
  WEATHER_LIVE_LABEL,
} from "../globe/weatherGrid";

test("indiaGridCoordinates covers india north-to-south in row-major order", () => {
  const coords = indiaGridCoordinates();
  assert.equal(coords.width, 15);
  assert.equal(coords.height, 15);
  assert.equal(coords.lats.length, 225);
  assert.equal(coords.lats[0], 36);
  assert.equal(coords.lons[0], 68);
  assert.equal(coords.lats[1], 36);
  assert.equal(coords.lons[1], 70);
  assert.equal(coords.lats[15], 34);
});

test("buildOpenMeteoUrl uses the archive api for replay modes", () => {
  const meltdown = buildOpenMeteoUrl("delhi_meltdown");
  assert.equal(meltdown.startsWith("https://archive-api.open-meteo.com"), true);
  assert.equal(meltdown.includes("start_date=2025-12-19"), true);
  const clear = buildOpenMeteoUrl("clear_morning");
  assert.equal(clear.includes("start_date=2026-01-25"), true);
});

test("buildOpenMeteoUrl uses the forecast api for live mode", () => {
  const live = buildOpenMeteoUrl("live");
  assert.equal(live.startsWith("https://api.open-meteo.com"), true);
  assert.equal(live.includes("forecast_days=1"), true);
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
  const grid = parseOpenMeteoGrid(fakeCells(225) as never, "delhi_meltdown");
  assert.equal(grid.width, 15);
  assert.equal(grid.height, 15);
  assert.equal(grid.u.length, 225);
  assert.equal(Math.abs(grid.precipitation[0] - 0.4) < 1e-6, true);
  assert.equal(grid.cloudCover[0], 80);
  assert.equal(grid.sourceLabel, WEATHER_ARCHIVE_LABEL);
  assert.equal(grid.validTimeUtc, "2025-12-19T00:00");
});

test("parseOpenMeteoGrid labels live mode provenance", () => {
  const grid = parseOpenMeteoGrid(fakeCells(225) as never, "live");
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
