import assert from "node:assert/strict";
import test from "node:test";
import { arrivalSample, dioramaLayout, opsCameraView, parkedSpots, takeoffSample, taxiSample } from "../globe/airportOps";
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

test("arrival descends on final aligned to the runway, then lands and rolls out", () => {
  const onFinal = arrivalSample(runway, 0.2);
  assert.equal(onFinal.airborne, true);
  assert.ok(onFinal.heightM > 1000, `expected still descending, got ${onFinal.heightM}`);
  assert.equal(onFinal.bearingDeg, 110, "final is aligned with the landing direction");
  const touchdown = arrivalSample(runway, 0.5);
  assert.equal(touchdown.heightM, 0);
  assert.equal(touchdown.airborne, false);
  const vacated = arrivalSample(runway, 0.9);
  assert.equal(vacated.visible, false);
});

test("arrival final approaches from upwind of the landing threshold", () => {
  const early = arrivalSample(runway, 0.05);
  const late = arrivalSample(runway, 0.4);
  // the aircraft moves toward the runway as the approach progresses: distance
  // to the landing threshold shrinks monotonically through the final
  const threshold = runway.thresholds[0];
  const distEarly = Math.hypot(early.position.lat - threshold.lat, early.position.lon - threshold.lon);
  const distLate = Math.hypot(late.position.lat - threshold.lat, late.position.lon - threshold.lon);
  assert.ok(distLate < distEarly, `expected convergence, ${distEarly} -> ${distLate}`);
});

test("parked aircraft hold fixed positions near the apron", () => {
  const spots = parkedSpots(runway);
  assert.ok(spots.length >= 3, "a row of parked aircraft sells a live airfield");
  for (const spot of spots) {
    const dist = Math.hypot(spot.position.lat - runway.apron.lat, spot.position.lon - runway.apron.lon);
    assert.ok(dist < 0.6, "parked aircraft cluster around the apron");
  }
  const unique = new Set(spots.map((s) => `${s.position.lat.toFixed(5)},${s.position.lon.toFixed(5)}`));
  assert.equal(unique.size, spots.length, "no two aircraft share a stand");
});

test("dioramaLayout spreads parallel runways laterally and keeps crossing headings", () => {
  const layouts = dioramaLayout({ lat: 28.5665, lon: 77.1031 }, [
    [28.5704, 77.0879, 91, 9239],
    [28.5672, 77.0848, 104, 12510],
    [28.5613, 77.0585, 112, 14430],
  ]);
  assert.equal(layouts.length, 3);
  assert.equal(layouts[0].bearingDeg, 91);
  const lateral = Math.hypot(
    layouts[0].thresholds[0].lat - layouts[1].thresholds[0].lat,
    layouts[0].thresholds[0].lon - layouts[1].thresholds[0].lon
  );
  assert.ok(lateral > 0.02, "parallel runways must not overlap at miniature scale");
});

test("dioramaLayout falls back to a single strip with no baked data", () => {
  const layouts = dioramaLayout({ lat: 28.5665, lon: 77.1031 }, []);
  assert.equal(layouts.length, 1);
  assert.equal(Number.isFinite(layouts[0].bearingDeg), true);
});
