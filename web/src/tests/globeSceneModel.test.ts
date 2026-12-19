import assert from "node:assert/strict";
import test from "node:test";
import { buildGlobeSceneModel, SCHEMATIC_MOTION_LABEL } from "../globe/globeSceneModel";
import type { AirportStatus, CascadeResponse } from "../types/cleartail";

const airports = [
  { icao: "VIDP", city: "Delhi IGI", rvr_m: 150, visibility_m: 150, lvp_active: true },
  { icao: "VABB", city: "Mumbai", rvr_m: 3000, visibility_m: 3000, lvp_active: false },
  { icao: "VOHS", city: "Hyderabad", rvr_m: 5000, visibility_m: 5000, lvp_active: false },
  { icao: "VOBL", city: "Bangalore", rvr_m: 5000, visibility_m: 5000, lvp_active: false },
] as AirportStatus[];

const cascade = {
  route: "BLR -> GOI",
  hops: [
    { hop: 1, airport: "VIDP", propagated_delay_min: 156, lvp_active: true },
    { hop: 2, airport: "VOHS", propagated_delay_min: 136, lvp_active: false },
    { hop: 3, airport: "VOBL", propagated_delay_min: 136, lvp_active: false },
  ],
} as CascadeResponse;

test("buildGlobeSceneModel turns airport weather into physical fog masses", () => {
  const model = buildGlobeSceneModel(airports, cascade);
  const delhi = model.airports.find((airport) => airport.icao === "VIDP");
  const mumbai = model.airports.find((airport) => airport.icao === "VABB");
  assert.equal(delhi?.status, "lvp");
  assert.equal(delhi?.severity, 1);
  assert.equal((delhi?.fogRadiusM ?? 0) > (mumbai?.fogRadiusM ?? 0), true);
  assert.equal(delhi?.visibilityLabel, "150 m RVR");
});

test("buildGlobeSceneModel carries the full upstream chain plus destination", () => {
  const model = buildGlobeSceneModel(airports, cascade);
  assert.deepEqual(
    model.legs.map((leg) => [leg.from, leg.to]),
    [
      ["VIDP", "VOHS"],
      ["VOHS", "VOBL"],
      ["VOBL", "VOGO"],
    ]
  );
  assert.equal(model.legs.length, 3);
  assert.equal(model.legs[0].positions[0].heightM, 0);
  assert.equal(model.legs[0].positions.at(-1)?.heightM, 0);
});

test("buildGlobeSceneModel labels aircraft motion as schematic, never live telemetry", () => {
  const model = buildGlobeSceneModel(airports, cascade);
  assert.equal(model.motionLabel, SCHEMATIC_MOTION_LABEL);
  assert.equal(model.aircraft.length >= 2, true);
  assert.equal(model.aircraft.every((plane) => plane.phase >= 0 && plane.phase < 1), true);
});

test("buildGlobeSceneModel exposes readable floating route ribbons", () => {
  const model = buildGlobeSceneModel(airports, cascade);
  assert.equal(model.legs[0].ribbonWidthM, 46_000);
  assert.equal(model.legs[1].ribbonWidthM, 30_000);
  assert.equal(model.legs.every((leg) => leg.ribbonHeightM === 7_000), true);
  assert.equal(model.trafficLegs.every((leg) => leg.ribbonHeightM === 3_500), true);
});

test("buildGlobeSceneModel fills India with honest geographic context airports", () => {
  const model = buildGlobeSceneModel(airports, cascade);
  const observed = new Set(model.airports.map((airport) => airport.icao));
  assert.equal(model.contextAirports.length >= 24, true);
  assert.equal(model.contextAirports.every((airport) => !observed.has(airport.icao)), true);
  assert.equal(
    model.contextAirports.every(
      (airport) =>
        airport.position.lat >= 6 &&
        airport.position.lat <= 36 &&
        airport.position.lon >= 68 &&
        airport.position.lon <= 97
    ),
    true
  );
});

test("buildGlobeSceneModel adds dense labelled schematic traffic beyond the rotation", () => {
  const model = buildGlobeSceneModel(airports, cascade);
  assert.equal(model.trafficLegs.length >= 14, true);
  assert.equal(model.trafficAircraft.length >= 28, true);
  assert.equal(
    model.trafficAircraft.every(
      (plane) => plane.legIndex >= 0 && plane.legIndex < model.trafficLegs.length
    ),
    true
  );
  assert.equal(new Set(model.trafficAircraft.map((plane) => plane.direction)).size, 2);
  assert.equal(model.trafficLabel, "SCHEMATIC_TRAFFIC_MODEL");
});
