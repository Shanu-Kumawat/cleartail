import assert from "node:assert/strict";
import test from "node:test";
import { bearingFromSamples, chaseViewForSample, retreatAlongBearing } from "../globe/chaseCamera";

test("retreatAlongBearing steps backwards opposite the bearing", () => {
  const start = { lat: 20, lon: 77 };
  // bearing 90 = eastbound; retreating lands west of the start
  const back = retreatAlongBearing(start, 90, 111_320);
  assert.equal(Math.abs(back.lat - 20) < 0.05, true);
  assert.equal(back.lon < 77, true);
  assert.equal(back.lon > 75.5, true);
});

test("chase view sits behind and above the craft looking forward", () => {
  const sample = { position: { lat: 20, lon: 77 }, heightM: 100_000, bearingDeg: 180 };
  const view = chaseViewForSample(sample, "chase");
  assert.equal(view.headingDeg, 180);
  assert.equal(view.heightM, 162_000);
  // southbound craft: camera sits north of it
  assert.equal(view.lat > 20, true);
  assert.equal(view.pitchDeg < 0, true);
});

test("cockpit view sits essentially at the craft with a downward scan", () => {
  const sample = { position: { lat: 20, lon: 77 }, heightM: 40_000, bearingDeg: 0 };
  const view = chaseViewForSample(sample, "cockpit");
  assert.equal(view.heightM, 41_200);
  assert.equal(Math.abs(view.lat - 20) < 0.2, true);
  assert.equal(view.pitchDeg, -14);
});

test("bearingFromSamples holds last bearing when stationary", () => {
  const previous = { position: { lat: 20, lon: 77 }, heightM: 0, bearingDeg: 140 };
  const next = { position: { lat: 20, lon: 77 }, heightM: 0, bearingDeg: 0 };
  assert.equal(bearingFromSamples(previous, next), 140);
});

test("bearingFromSamples computes bearing when moving", () => {
  const previous = { position: { lat: 20, lon: 77 }, heightM: 0, bearingDeg: 10 };
  const next = { position: { lat: 21, lon: 77 }, heightM: 0, bearingDeg: 0 };
  const bearing = bearingFromSamples(previous, next);
  assert.equal(Math.abs(bearing) < 5, true);
});
