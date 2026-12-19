import assert from "node:assert/strict";
import test from "node:test";
import { cameraFocusForViewport } from "../globe/globeCamera";

test("cameraFocusForViewport keeps the rotation chain clear of the flight strip", () => {
  assert.equal(cameraFocusForViewport(760).lon, 70);
  assert.equal(cameraFocusForViewport(1024).lon, 74.5);
  assert.equal(cameraFocusForViewport(1440).lon, 77.2);
});

test("cameraFocusForViewport lifts mobile India into the visible globe shelf", () => {
  const mobile = cameraFocusForViewport(390);
  assert.equal(mobile.lon, 77.2);
  assert.equal(mobile.lat, 10);
  assert.equal(mobile.heightM, 6_200_000);

  for (const width of [760, 1024, 1440]) {
    const focus = cameraFocusForViewport(width);
    assert.equal(focus.lat, 21.1);
    assert.equal(focus.heightM, 5_250_000);
  }
});
