import assert from "node:assert/strict";
import test from "node:test";
import { buildMockCascade } from "../data/mockFixtures";
import { buildFlightStripModel } from "../globe/flightStripModel";

test("buildFlightStripModel exposes the canonical replay facts without dashboard noise", () => {
  const model = buildFlightStripModel(buildMockCascade("6E-214", "delhi_meltdown"));
  assert.equal(model.flight, "6E-214");
  assert.equal(model.delayText, "+136 min");
  assert.equal(model.delayValue, "+136");
  assert.equal(model.delayUnit, "min");
  assert.equal(model.rangeText, "58–273 min");
  assert.equal(model.fogLiftText, "fog lift 11:30 IST");
  assert.equal(model.recommendationText, "hold at home");
  assert.equal(model.assessmentText, "time-aware queue model");
});

test("buildFlightStripModel turns queue physics into one readable line", () => {
  const model = buildFlightStripModel(buildMockCascade("6E-214", "delhi_meltdown"));
  assert.equal(model.primaryAirport, "VIDP");
  assert.match(model.queueText, /38\.6 aircraft/);
  assert.match(model.queueText, /6\/hr/);
  assert.match(model.queueText, /32\/hr demand/);
});

test("buildFlightStripModel keeps clear mornings calm and non-alarming", () => {
  const model = buildFlightStripModel(buildMockCascade("6E-214", "clear_morning"));
  assert.equal(model.delayText, "on schedule");
  assert.equal(model.delayValue, "on");
  assert.equal(model.delayUnit, "schedule");
  assert.equal(model.recommendationText, "leave normally");
  assert.equal(model.fogLiftText, "no active fog hold");
});
