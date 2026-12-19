import assert from "node:assert/strict";
import test from "node:test";
import { AIRPORT_POINTS, airportPointFor, destinationIcaoForRoute } from "../globe/airportGeo";

test("airportPointFor covers all 11 observed airports", () => {
  for (const icao of ["VIDP", "VILK", "VIAR", "VIJP", "VEPT", "VABB", "VOHS", "VOBL", "VOGO", "VOMM", "VECC"]) {
    const point = airportPointFor(icao);
    assert.equal(Number.isFinite(point?.lat), true, icao);
    assert.equal(Number.isFinite(point?.lon), true, icao);
  }
  assert.equal(Object.keys(AIRPORT_POINTS).length >= 12, true);
});

test("airportPointFor resolves passenger-route IATA aliases", () => {
  assert.equal(airportPointFor("BLR"), AIRPORT_POINTS.VOBL);
  assert.equal(airportPointFor("GOI"), AIRPORT_POINTS.VOGO);
  assert.equal(airportPointFor("BOM"), AIRPORT_POINTS.VABB);
  assert.equal(airportPointFor("MAA"), AIRPORT_POINTS.VOMM);
});

test("destinationIcaoForRoute reads the final route token as an ICAO alias", () => {
  assert.equal(destinationIcaoForRoute("BLR -> GOI"), "VOGO");
  assert.equal(destinationIcaoForRoute("MAA -> PNQ"), "VAPO");
});
