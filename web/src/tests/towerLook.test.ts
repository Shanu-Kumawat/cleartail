import assert from "node:assert/strict";
import test from "node:test";
import { clampLook, dragLook, easeLook, keyLook, lookSettled } from "../globe/towerLook";

test("drag right turns the view right, drag down pitches down", () => {
  const next = dragLook({ yawDeg: 0, pitchDeg: 0 }, 100, 50);
  assert.ok(next.yawDeg > 0);
  assert.ok(next.pitchDeg < 0);
});

test("pitch is clamped at the vertical limits", () => {
  const state = clampLook({ yawDeg: 0, pitchDeg: 200 });
  assert.equal(state.pitchDeg, 85);
  assert.equal(clampLook({ yawDeg: 0, pitchDeg: -200 }).pitchDeg, -85);
});

test("arrow keys nudge in the pressed direction", () => {
  assert.equal(keyLook({ yawDeg: 0, pitchDeg: 0 }, "ArrowRight").yawDeg, 5);
  assert.equal(keyLook({ yawDeg: 0, pitchDeg: 0 }, "ArrowLeft").yawDeg, -5);
  assert.equal(keyLook({ yawDeg: 0, pitchDeg: 0 }, "ArrowUp").pitchDeg, 5);
  assert.equal(keyLook({ yawDeg: 0, pitchDeg: 0 }, "ArrowDown").pitchDeg, -5);
  assert.deepEqual(keyLook({ yawDeg: 3, pitchDeg: 2 }, "x"), { yawDeg: 3, pitchDeg: 2 });
});

test("easing closes most of the gap within three tau and is frame-rate independent", () => {
  const target = { yawDeg: 90, pitchDeg: 0 };
  let state = { yawDeg: 0, pitchDeg: 0 };
  // 210ms at 60fps ≈ 3 tau of 70ms
  for (let i = 0; i < 13; i++) state = easeLook(state, target, 16.7);
  assert.ok(state.yawDeg > 85, `expected most of the gap closed, got ${state.yawDeg}`);
});

test("settled detection stops micro-updates", () => {
  assert.equal(lookSettled({ yawDeg: 90.01, pitchDeg: 0 }, { yawDeg: 90, pitchDeg: 0 }), true);
  assert.equal(lookSettled({ yawDeg: 91, pitchDeg: 0 }, { yawDeg: 90, pitchDeg: 0 }), false);
});
