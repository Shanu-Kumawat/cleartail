import assert from "node:assert/strict";
import test from "node:test";
import { trueRunwayGeometry, trueFieldLayout, trueFieldCenter, trueCameraView } from "../globe/trueField";
import type { BakedRunway } from "../globe/worldRunways";

// VIDP 11/29: low-end threshold, 103deg true, 14534ft x 197ft — real surveyed values
const VIDP_MAIN: BakedRunway = [28.5472, 77.0655, 103, 14534, 197];
const VIDP_PARALLEL: BakedRunway = [28.5501, 77.0682, 103, 13681, 148];
const VIDP_NORTH: BakedRunway = [28.5705, 77.088, 91, 9239, 148];

test("true runway geometry spans threshold to threshold at real scale", () => {
  const geo = trueRunwayGeometry(VIDP_MAIN);
  const expectedLengthM = 14534 * 0.3048;
  assert.equal(Math.abs(geo.lengthM - expectedLengthM) < 1, true, `length ${geo.lengthM}`);
  // endpoints are separated by the real length — metres-per-degree differ by
  // axis, so convert each leg properly at this latitude
  const latM = (geo.thresholds[1].lat - geo.thresholds[0].lat) * 111_320;
  const lonM = (geo.thresholds[1].lon - geo.thresholds[0].lon) * 111_320 * Math.cos((28.5472 * Math.PI) / 180);
  const spanM = Math.hypot(latM, lonM);
  assert.equal(Math.abs(spanM - expectedLengthM) / expectedLengthM < 0.05, true, `span ${spanM} vs ${expectedLengthM}`);
});

test("true runway geometry uses the real width and the real low-end threshold", () => {
  const geo = trueRunwayGeometry(VIDP_MAIN);
  assert.equal(Math.abs(geo.widthM - 197 * 0.3048) < 0.5, true, `width ${geo.widthM}`);
  assert.equal(Math.abs(geo.thresholds[0].lat - 28.5472) < 0.0001, true);
  assert.equal(Math.abs(geo.thresholds[0].lon - 77.0655) < 0.0001, true);
  assert.equal(geo.bearingDeg, 103);
});

test("width falls back to a standard 45m when the survey lacks one", () => {
  const geo = trueRunwayGeometry([28.5472, 77.0655, 103, 14534, 0]);
  assert.equal(Math.abs(geo.widthM - 45) < 0.5, true);
});

test("true field layout keeps real relative positions — no fanning", () => {
  const layout = trueFieldLayout([VIDP_MAIN, VIDP_PARALLEL, VIDP_NORTH]);
  assert.equal(layout.length, 3);
  // parallel strips in reality sit a few hundred metres apart, not kilometres:
  // the miniature fanning must not apply here
  const sep = Math.hypot(
    layout[0].thresholds[0].lat - layout[1].thresholds[0].lat,
    layout[0].thresholds[0].lon - layout[1].thresholds[0].lon
  );
  assert.ok(sep < 0.01, `parallel strips keep real spacing, got ${sep}`);
  assert.ok(sep > 0.0001, "strips are not identical positions");
});

test("true field layout falls back gracefully with no baked data", () => {
  const layout = trueFieldLayout([]);
  assert.equal(layout.length, 1);
});

test("true camera view frames the field from a few kilometres, low and shallow", () => {
  const layout = trueFieldLayout([VIDP_MAIN, VIDP_PARALLEL, VIDP_NORTH]);
  const center = trueFieldCenter(layout);
  const view = trueCameraView(center, layout);
  assert.ok(view.heightM < 5000, `closeup vantage stays low, got ${view.heightM}`);
  assert.ok(view.heightM > 500, `but above the roofline, got ${view.heightM}`);
  assert.ok(view.pitchDeg > -35 && view.pitchDeg < -8, `shallow lookout pitch, got ${view.pitchDeg}`);
  // the camera must be within kilometres of the field, not 118km out
  const dist = Math.hypot(view.lat - center.lat, view.lon - center.lon);
  assert.ok(dist < 0.15, `camera near the field, got ${dist}deg`);
  assert.ok(dist > 0.01, `but not inside it, got ${dist}deg`);
});

test("true field center is the centroid of the runway system", () => {
  const layout = trueFieldLayout([VIDP_MAIN, VIDP_PARALLEL]);
  const center = trueFieldCenter(layout);
  assert.ok(Math.abs(center.lat - 28.55) < 0.02, `centroid lat ${center.lat}`);
  assert.ok(Math.abs(center.lon - 77.07) < 0.02, `centroid lon ${center.lon}`);
});
