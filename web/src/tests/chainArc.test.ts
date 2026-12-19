import assert from "node:assert/strict";
import test from "node:test";
import { rotationLegs } from "../globe/aviationModel";
import { buildArcPositions } from "../globe/globeGeometry";
import { sampleChainArc } from "../globe/chainArc";

const points = {
  VIDP: { lat: 28.5665, lon: 77.1031 },
  VOHS: { lat: 17.2403, lon: 78.4294 },
  VOBL: { lat: 13.1986, lon: 77.7066 },
  VOGO: { lat: 15.3808, lon: 73.8314 },
};

const legs = rotationLegs(
  [
    { hop: 1, airport: "VIDP", propagated_delay_min: 156, lvp_active: true },
    { hop: 2, airport: "VOHS", propagated_delay_min: 136, lvp_active: false },
    { hop: 3, airport: "VOBL", propagated_delay_min: 136, lvp_active: false },
  ],
  "VOGO"
).map((leg) => ({
  ...leg,
  positions: buildArcPositions(points[leg.from as keyof typeof points], points[leg.to as keyof typeof points], 16),
}));

test("sampleChainArc returns exact ground endpoints", () => {
  const start = sampleChainArc(legs, 0);
  assert.equal(start.heightM, 0);
  assert.deepEqual({ lat: start.lat, lon: start.lon }, points.VIDP);
  const end = sampleChainArc(legs, 1);
  assert.equal(end.heightM, 0);
  assert.deepEqual({ lat: end.lat, lon: end.lon }, points.VOGO);
});

test("sampleChainArc raises aircraft inside a leg and carries heading", () => {
  const sample = sampleChainArc(legs, 1 / 6);
  assert.equal(sample.legIndex, 0);
  assert.equal(sample.heightM > 20_000, true);
  assert.equal(sample.bearingDeg > 140 && sample.bearingDeg < 190, true);
});
