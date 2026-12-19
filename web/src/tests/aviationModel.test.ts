import assert from "node:assert/strict";
import test from "node:test";
import {
  aircraftPositionAt,
  bearingDegrees,
  fogSeverity,
  interpolateLeg,
  rotationLegs,
  visibilityText,
  visualAirportStatus,
} from "../globe/aviationModel";

test("fogSeverity reserves the strongest mass for true LVP visibility", () => {
  assert.equal(fogSeverity(150, true), 1);
  assert.equal(fogSeverity(550, true) >= 0.75, true);
  assert.equal(fogSeverity(3000, false), 0.2);
  assert.equal(fogSeverity(5000, false), 0);
});

test("visualAirportStatus separates LVP, haze, and clear airports", () => {
  assert.equal(visualAirportStatus(150, true), "lvp");
  assert.equal(visualAirportStatus(700, false), "haze");
  assert.equal(visualAirportStatus(5000, false), "clear");
});

test("visibilityText keeps measured metres exact and large values compact", () => {
  assert.equal(visibilityText(150, "MEASURED_RVR"), "150 m RVR");
  assert.equal(visibilityText(5000, "PREVAILING_VISIBILITY_PROXY"), "5.0 km vis");
});

test("rotationLegs appends the passenger destination after the upstream rotation", () => {
  const legs = rotationLegs(
    [
      { hop: 1, airport: "VIDP", propagated_delay_min: 156, lvp_active: true },
      { hop: 2, airport: "VOHS", propagated_delay_min: 136, lvp_active: false },
      { hop: 3, airport: "VOBL", propagated_delay_min: 136, lvp_active: false },
    ],
    "VOGO"
  );
  assert.deepEqual(
    legs.map((leg) => [leg.from, leg.to]),
    [
      ["VIDP", "VOHS"],
      ["VOHS", "VOBL"],
      ["VOBL", "VOGO"],
    ]
  );
  assert.equal(legs[0].fogged, true);
  assert.equal(legs[2].fogged, false);
});

test("interpolateLeg endpoints are exact and midpoint stays inside the leg bounds", () => {
  const delhi = { lat: 28.5562, lon: 77.1 };
  const hyderabad = { lat: 17.2313, lon: 78.4294 };
  assert.deepEqual(interpolateLeg(delhi, hyderabad, 0), delhi);
  assert.deepEqual(interpolateLeg(delhi, hyderabad, 1), hyderabad);
  const mid = interpolateLeg(delhi, hyderabad, 0.5);
  assert.equal(mid.lat < delhi.lat && mid.lat > hyderabad.lat, true);
  assert.equal(mid.lon > delhi.lon && mid.lon < hyderabad.lon, true);
});

test("aircraftPositionAt maps a cyclic phase across the full rotation chain", () => {
  const points = {
    VIDP: { lat: 28.5562, lon: 77.1 },
    VOHS: { lat: 17.2313, lon: 78.4294 },
    VOBL: { lat: 13.1979, lon: 77.7063 },
    VOGO: { lat: 15.3808, lon: 73.8314 },
  };
  const legs = rotationLegs(
    [
      { hop: 1, airport: "VIDP", propagated_delay_min: 156, lvp_active: true },
      { hop: 2, airport: "VOHS", propagated_delay_min: 136, lvp_active: false },
      { hop: 3, airport: "VOBL", propagated_delay_min: 136, lvp_active: false },
    ],
    "VOGO"
  );
  const start = aircraftPositionAt(legs, points, 0);
  assert.deepEqual(start.position, points.VIDP);
  assert.equal(start.legIndex, 0);
  const end = aircraftPositionAt(legs, points, 1);
  assert.deepEqual(end.position, points.VOGO);
  assert.equal(end.legIndex, 2);
  const middle = aircraftPositionAt(legs, points, 0.5);
  assert.equal(middle.legIndex, 1);
  assert.equal(Number.isFinite(middle.bearingDeg), true);
});

test("bearingDegrees points broadly south from Delhi to Hyderabad", () => {
  const bearing = bearingDegrees(
    { lat: 28.5562, lon: 77.1 },
    { lat: 17.2313, lon: 78.4294 }
  );
  assert.equal(bearing > 140 && bearing < 190, true);
});
