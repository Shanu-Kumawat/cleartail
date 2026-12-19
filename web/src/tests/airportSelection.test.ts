import assert from "node:assert/strict";
import test from "node:test";
import { adjacentAirportIcao } from "../globe/airportSelection";

test("adjacentAirportIcao wraps in both directions", () => {
  const codes = ["VIDP", "VILK", "VABB"];
  assert.equal(adjacentAirportIcao(codes, "VIDP", 1), "VILK");
  assert.equal(adjacentAirportIcao(codes, "VIDP", -1), "VABB");
  assert.equal(adjacentAirportIcao(codes, "VABB", 1), "VIDP");
});

test("adjacentAirportIcao falls back to the first airport for unknown selections", () => {
  assert.equal(adjacentAirportIcao(["VIDP", "VILK"], "UNKNOWN", 1), "VIDP");
});
