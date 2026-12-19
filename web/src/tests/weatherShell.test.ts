import assert from "node:assert/strict";
import test from "node:test";
import { scalarFieldToPixels, shellColorFor } from "../globe/weatherShell";

test("shellColorFor hides negligible rain and scales alpha with intensity", () => {
  assert.deepEqual(shellColorFor("rain", 0), [0, 0, 0, 0]);
  const light = shellColorFor("rain", 1);
  const heavy = shellColorFor("rain", 6);
  assert.equal(light[3] > 0, true);
  assert.equal(heavy[3] > light[3], true);
  assert.equal(heavy[3] <= 180, true);
});

test("shellColorFor hides thin cloud and saturates opaque cover below full alpha", () => {
  assert.deepEqual(shellColorFor("cloud", 4), [0, 0, 0, 0]);
  const full = shellColorFor("cloud", 100);
  assert.equal(full[3], 88);
  const half = shellColorFor("cloud", 50);
  assert.equal(half[3] < full[3], true);
});

test("scalarFieldToPixels paints a uniform field evenly inside the feathered edge", () => {
  const grid = {
    rectangle: { west: 68, south: 8, east: 97, north: 36 },
    width: 3,
    height: 3,
  };
  const values = new Float32Array(9).fill(100);
  const pixels = scalarFieldToPixels(grid, values, "cloud", 8, 8);
  const centerAt = (3 * 8 + 4) * 4 + 3;
  assert.equal(pixels[centerAt], 88);
  // the outermost ring feathers towards transparent so shells never end in a hard line
  const cornerAlpha = pixels[3];
  assert.equal(cornerAlpha < pixels[centerAt], true);
});

test("scalarFieldToPixels leaves dry cells transparent", () => {
  const grid = {
    rectangle: { west: 68, south: 8, east: 97, north: 36 },
    width: 3,
    height: 3,
  };
  const values = new Float32Array(9).fill(0);
  const pixels = scalarFieldToPixels(grid, values, "rain", 8, 8);
  for (let i = 3; i < pixels.length; i += 4) {
    assert.equal(pixels[i], 0);
  }
});
