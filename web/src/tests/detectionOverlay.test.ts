import assert from "node:assert/strict";
import test from "node:test";
import {
  clampToViewport,
  cornerBracketSegments,
  tagLayout,
  targetFacingCamera,
} from "../globe/detectionOverlay";

test("corner brackets: eight segments forming four open corners", () => {
  const segs = cornerBracketSegments(100, 100, 40, 10);
  assert.equal(segs.length, 8);
  assert.deepEqual(segs[0], { x1: 80, y1: 80, x2: 90, y2: 80 });
  assert.deepEqual(segs[1], { x1: 80, y1: 80, x2: 80, y2: 90 });
  assert.deepEqual(segs[6], { x1: 120, y1: 120, x2: 110, y2: 120 });
});

test("corner brackets: middle of each edge stays open", () => {
  const segs = cornerBracketSegments(0, 0, 40, 10);
  const horizontals = segs.filter((s) => s.y1 === s.y2);
  for (const seg of horizontals) {
    assert.ok(Math.abs(seg.x2 - seg.x1) < 40);
  }
});

test("visibility: target on the camera side is seen", () => {
  assert.equal(targetFacingCamera([6500e3, 0, 0], [9000e3, 0, 0]), true);
});

test("visibility: target on the far side of the globe is hidden", () => {
  assert.equal(targetFacingCamera([-6500e3, 0, 0], [9000e3, 0, 0]), false);
});

test("visibility: limb-tangent target stays visible within margin", () => {
  // camera at 9000km on +x; tangent point on a 6371km sphere satisfies
  // x = r²/h, y = sqrt(r² − x²) — the direction target→camera is exactly
  // perpendicular to the radial there, so dot ≈ 0 > −margin.
  const r = 6371e3;
  const h = 9000e3;
  const x = (r * r) / h;
  const y = Math.sqrt(r * r - x * x);
  assert.equal(targetFacingCamera([x, y, 0], [h, 0, 0], 0.02), true);
});

test("visibility: target well past the limb is hidden even with margin", () => {
  // near the north pole while the camera sits over the equator
  assert.equal(targetFacingCamera([0, 6450e3, 5000], [9000e3, 0, 0], 0.02), false);
});

test("tag anchors right of the top-right corner", () => {
  const layout = tagLayout(100, 100, 40, ["IGO6021", "240KT"]);
  assert.equal(layout.anchorX, 126);
  assert.equal(layout.anchorY, 80);
  assert.deepEqual(layout.lines, ["IGO6021", "240KT"]);
});

test("clamp keeps off-screen centers inside the padded viewport", () => {
  assert.deepEqual(clampToViewport(-50, 5000, 800, 600, 30), [30, 570]);
  assert.deepEqual(clampToViewport(400, 300, 800, 600, 30), [400, 300]);
});
