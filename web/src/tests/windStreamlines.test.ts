import assert from "node:assert/strict";
import test from "node:test";
import {
  bakeWindStreamlines,
  hypot2,
  metersPerDegreeLon,
  sampleWind,
  wrapLongitude,
  type WindField,
} from "../globe/windStreamlines";

function uniformField(uVal: number, vVal: number): WindField {
  const nx = 15;
  const ny = 15;
  return {
    u: new Float32Array(nx * ny).fill(uVal),
    v: new Float32Array(nx * ny).fill(vVal),
    nx,
    ny,
    lo1: 68,
    la1: 36,
    dx: 2,
    dy: 2,
  };
}

test("wrapLongitude normalizes to the -180..180 window", () => {
  assert.equal(wrapLongitude(190), -170);
  assert.equal(wrapLongitude(-190), 170);
  assert.equal(wrapLongitude(77), 77);
});

test("metersPerDegreeLon shrinks towards the poles", () => {
  assert.equal(metersPerDegreeLon(0), 111320);
  assert.equal(metersPerDegreeLon(60) < 111320 * 0.51, true);
});

test("sampleWind interpolates a uniform field exactly", () => {
  const field = uniformField(3, -4);
  const out = { u: 0, v: 0 };
  sampleWind(field, 77, 28, out);
  assert.equal(Math.abs(out.u - 3) < 1e-6, true);
  assert.equal(Math.abs(out.v + 4) < 1e-6, true);
});

test("sampleWind interpolates halfway between two grid columns", () => {
  const nx = 2;
  const ny = 2;
  const field: WindField = {
    u: new Float32Array([0, 10, 0, 10]),
    v: new Float32Array(4),
    nx,
    ny,
    lo1: 70,
    la1: 30,
    dx: 2,
    dy: 2,
  };
  const out = { u: 0, v: 0 };
  sampleWind(field, 71, 29, out);
  assert.equal(Math.abs(out.u - 5) < 1e-6, true);
});

test("bakeWindStreamlines returns empty for a degenerate field", () => {
  assert.equal(bakeWindStreamlines(null as never).length, 0);
  assert.equal(bakeWindStreamlines({ u: [], v: [], nx: 1, ny: 1, lo1: 0, la1: 0, dx: 0, dy: 0 }).length, 0);
});

test("bakeWindStreamlines traces paths inside the india bounds", () => {
  const field = uniformField(6, 2);
  const bounds = { west: 68, south: 8, east: 97, north: 36 };
  const paths = bakeWindStreamlines(field, { count: 200, bounds });
  assert.equal(paths.length > 50, true);
  const path = paths[0];
  assert.equal(path.coordinates.length >= 3, true);
  for (const [lon, lat] of path.coordinates) {
    assert.equal(lon >= bounds.west - 0.5 && lon <= bounds.east + 0.5, true);
    assert.equal(lat >= bounds.south - 0.5 && lat <= bounds.north + 0.5, true);
  }
  // uniform eastward wind: paths run west-to-east
  const first = path.coordinates[0];
  const last = path.coordinates[path.coordinates.length - 1];
  assert.equal(last[0] > first[0], true);
});

test("bakeWindStreamlines drops calm seeds", () => {
  const field = uniformField(0, 0);
  const bounds = { west: 68, south: 8, east: 97, north: 36 };
  assert.equal(bakeWindStreamlines(field, { count: 50, bounds }).length, 0);
});

test("hypot2 matches pythagoras", () => {
  assert.equal(hypot2(3, 4), 5);
});
