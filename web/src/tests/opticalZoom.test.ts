import assert from "node:assert/strict";
import test from "node:test";
import { BASE_FOV_RAD, MIN_FOV_RAD, stepFov, wheelStep, zoomFactor } from "../globe/opticalZoom";

test("zooming in narrows the cone and zooming out restores it", () => {
  const inOnce = stepFov(BASE_FOV_RAD, 1);
  assert.ok(inOnce < BASE_FOV_RAD);
  const backOut = stepFov(inOnce, -1);
  assert.ok(Math.abs(backOut - BASE_FOV_RAD) < 1e-9);
});

test("zoom never exceeds the wide base or the narrow floor", () => {
  assert.equal(stepFov(BASE_FOV_RAD, -1), BASE_FOV_RAD, "cannot zoom out past the base");
  let fov = BASE_FOV_RAD;
  for (let i = 0; i < 100; i += 1) fov = stepFov(fov, 1);
  assert.equal(fov, MIN_FOV_RAD, "floors at the narrowest cone");
  assert.ok(zoomFactor(fov) > 15, "the floor delivers telescope-grade zoom");
});

test("wheel noise accumulates until a full notch steps once", () => {
  let acc = 0;
  let result = wheelStep(acc, -40);
  assert.equal(result.step, 0);
  result = wheelStep(result.accumulator, -40);
  assert.equal(result.step, 0);
  result = wheelStep(result.accumulator, -40);
  assert.equal(result.step, 1, "third tick crosses the notch threshold");
  assert.equal(result.accumulator, 0, "accumulator resets after a step");
});

import { continuousTargetFov, easeFov } from "../globe/opticalZoom";

test("continuous wheel input scales the target cone smoothly in both directions", () => {
  const zoomedIn = continuousTargetFov(BASE_FOV_RAD, -120);
  assert.ok(zoomedIn < BASE_FOV_RAD, "scroll up zooms in");
  const zoomedOut = continuousTargetFov(BASE_FOV_RAD, 120);
  assert.ok(zoomedOut <= BASE_FOV_RAD, "cannot zoom out past the wide base");
  // small deltas produce small changes — no notch steps anywhere
  const tiny = continuousTargetFov(BASE_FOV_RAD, -8);
  assert.ok(tiny < BASE_FOV_RAD && tiny > BASE_FOV_RAD * 0.95);
});

test("continuous zoom respects the telescope floor", () => {
  let fov = BASE_FOV_RAD;
  for (let i = 0; i < 400; i += 1) fov = continuousTargetFov(fov, -120);
  assert.equal(fov, MIN_FOV_RAD);
});

test("the lens eases toward the target instead of snapping", () => {
  const target = MIN_FOV_RAD * 4;
  const halfway = easeFov(BASE_FOV_RAD, target, 100);
  assert.ok(halfway < BASE_FOV_RAD, "moves toward target");
  assert.ok(halfway > target, "but does not arrive in one frame");
  // exponential ease: converges over enough time
  let fov = BASE_FOV_RAD;
  for (let i = 0; i < 200; i += 1) fov = easeFov(fov, target, 16);
  assert.ok(Math.abs(fov - target) < 1e-4, "settles on the target");
});

test("ease is framerate-independent — same wall time, same travel", () => {
  const target = MIN_FOV_RAD * 4;
  let slow = BASE_FOV_RAD;
  for (let i = 0; i < 30; i += 1) slow = easeFov(slow, target, 33);
  let fast = BASE_FOV_RAD;
  for (let i = 0; i < 60; i += 1) fast = easeFov(fast, target, 16.5);
  assert.ok(Math.abs(slow - fast) / target < 0.05, `33ms x30 vs 16.5ms x60: ${slow} vs ${fast}`);
});
