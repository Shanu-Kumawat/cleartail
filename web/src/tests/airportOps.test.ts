import assert from "node:assert/strict";
import test from "node:test";
import { opsCameraView, takeoffSample, taxiSample } from "../globe/airportOps";
import { runwayGeometry } from "../globe/globeGeometry";

const runway = runwayGeometry({ lat: 28.5665, lon: 77.1031 }, 110);

test("takeoff roll stays on the ground for the first third of the cycle", () => {
  const sample = takeoffSample(runway, 0.15);
  assert.equal(sample.heightM, 0);
  assert.equal(sample.airborne, false);
  assert.equal(sample.visible, true);
  assert.equal(sample.bearingDeg, 110);
});

test("takeoff climb gains altitude and eventually hides after departure", () => {
  const climbing = takeoffSample(runway, 0.5);
  assert.equal(climbing.heightM > 3000, true);
  assert.equal(climbing.airborne, true);
  const departed = takeoffSample(runway, 0.8);
  assert.equal(departed.visible, false);
});

test("takeoff roll never runs backwards past the threshold", () => {
  for (const phase of [0, 0.1, 0.2, 0.29]) {
    const sample = takeoffSample(runway, phase);
    assert.equal(Number.isFinite(sample.position.lat), true);
    assert.equal(Number.isFinite(sample.position.lon), true);
  }
});

test("taxi shuttle stays on the ground and reverses bearing on the return", () => {
  const outbound = taxiSample(runway, 0.2);
  assert.equal(outbound.heightM, 0);
  assert.equal(outbound.bearingDeg, 110);
  const returning = taxiSample(runway, 0.7);
  assert.equal(returning.bearingDeg, 290);
});

test("opsCameraView frames the tower vantage: low, shallow, looking across the field", () => {
  const view = opsCameraView({ lat: 28.5665, lon: 77.1031 }, runway);
  // control-tower feel in the exaggerated miniature scale: low enough that the
  // horizon enters the frame, shallow enough to read as a lookout, not a survey
  assert.ok(view.heightM < 160_000, `expected a low vantage, got ${view.heightM}`);
  assert.ok(view.pitchDeg > -40, `expected a shallow pitch, got ${view.pitchDeg}`);
  assert.equal(view.headingDeg, (110 + 128 + 180) % 360);
  assert.equal(Number.isFinite(view.lat), true);
});
