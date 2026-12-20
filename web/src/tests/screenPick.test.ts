import assert from "node:assert/strict";
import test from "node:test";
import { nearestWithinPx } from "../globe/screenPick";

test("nearest candidate inside the radius wins", () => {
  const hit = nearestWithinPx(
    [
      { key: "far", x: 100, y: 100 },
      { key: "near", x: 55, y: 50 },
    ],
    50,
    50,
    20
  );
  assert.equal(hit, "near");
});

test("nothing outside the radius is selectable", () => {
  const hit = nearestWithinPx([{ key: "far", x: 100, y: 100 }], 50, 50, 20);
  assert.equal(hit, null);
});

test("a bigger target radius rescues tiny glyphs", () => {
  const hit = nearestWithinPx([{ key: "plane", x: 90, y: 90 }], 50, 50, 60);
  assert.equal(hit, "plane");
});

import { surfacePointVisible } from "../globe/screenPick";

// camera positions in cartesian-ish spherical terms: for the pure math test
// we use the unit-sphere convention the function documents — origin-centred,
// positions as [x, y, z] vectors, R = 1
test("a point directly under the camera is visible", () => {
  // camera above the +z pole at 3 radii, point at the pole
  assert.equal(surfacePointVisible([0, 0, 1], [0, 0, 3]), true);
});

test("the antipode is never visible — the argentina-over-india bug", () => {
  // camera above the +z pole, point at the -z pole: through the planet
  assert.equal(surfacePointVisible([0, 0, -1], [0, 0, 3]), false);
});

test("the horizon itself is the visibility boundary", () => {
  // camera at 3 radii over +z: horizon at cos(angle) = 1/3 from the pole.
  // a point well inside the horizon is visible, one past it is not
  const inside = Math.sin(0.5);
  const visibleInside = surfacePointVisible([inside, 0, Math.cos(0.5)] as [number, number, number], [0, 0, 3]);
  assert.equal(visibleInside, true);
  const beyondAngle = 1.9; // radians from pole — past the horizon for r=3
  const beyond: [number, number, number] = [Math.sin(beyondAngle), 0, Math.cos(beyondAngle)];
  assert.equal(surfacePointVisible(beyond, [0, 0, 3]), false);
});

test("a camera near the surface sees a much smaller cap", () => {
  // camera at 1.05 radii: horizon cos = 1/1.05 ~ 0.952 — only ~17.6 degrees
  const nearSide: [number, number, number] = [Math.sin(0.3), 0, Math.cos(0.3)]; // 17.2deg — inside
  assert.equal(surfacePointVisible(nearSide, [0, 0, 1.05]), true);
  const farSide: [number, number, number] = [Math.sin(0.5), 0, Math.cos(0.5)]; // 28.6deg — outside
  assert.equal(surfacePointVisible(farSide, [0, 0, 1.05]), false);
});
