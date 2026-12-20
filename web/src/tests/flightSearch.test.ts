import assert from "node:assert/strict";
import test from "node:test";
import { matchFlights, normalizeFlightQuery, type SearchableFlight } from "../globe/flightSearch";

const OPTIONS: SearchableFlight[] = [
  {
    flight: "6E-214",
    route: "BLR -> GOI",
    tail_reg: "VT-IJB",
    cities: ["bangalore", "goa", "delhi", "hyderabad"],
  },
  {
    flight: "AI-504",
    route: "MAA -> PNQ",
    tail_reg: "VT-XYZ",
    cities: ["chennai", "pune", "delhi"],
  },
  {
    flight: "VT-IBF",
    route: "VIDP -> VOBL",
    tail_reg: "VT-IBF",
    cities: ["delhi", "bangalore"],
  },
];

test("empty query returns everything", () => {
  assert.equal(matchFlights("", OPTIONS).length, 3);
  assert.equal(matchFlights("   ", OPTIONS).length, 3);
});

test("matches flight number with or without dash, any case", () => {
  assert.deepEqual(matchFlights("6e214", OPTIONS).map((o) => o.flight), ["6E-214"]);
  assert.deepEqual(matchFlights("6E-214", OPTIONS).map((o) => o.flight), ["6E-214"]);
  assert.deepEqual(matchFlights("ai-504", OPTIONS).map((o) => o.flight), ["AI-504"]);
});

test("matches city names across the rotation", () => {
  const bangalore = matchFlights("bangalore", OPTIONS).map((o) => o.flight);
  assert.ok(bangalore.includes("6E-214"));
  assert.ok(bangalore.includes("VT-IBF"));
  assert.ok(!bangalore.includes("AI-504"));
  assert.deepEqual(matchFlights("Chennai", OPTIONS).map((o) => o.flight), ["AI-504"]);
});

test("matches tail registration", () => {
  assert.deepEqual(matchFlights("vt-xyz", OPTIONS).map((o) => o.flight), ["AI-504"]);
});

test("partial airline prefix matches several", () => {
  const vt = matchFlights("vt", OPTIONS);
  assert.ok(vt.length >= 1);
});

test("no match returns empty", () => {
  assert.equal(matchFlights("zzzzz", OPTIONS).length, 0);
});

test("normalize strips dashes and spaces", () => {
  assert.equal(normalizeFlightQuery(" 6e - 214 "), "6e214");
});
