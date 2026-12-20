import assert from "node:assert/strict";
import test from "node:test";
import { opsCallsign } from "../globe/opsCallsigns";

test("vidp casts the flights that genuinely operated on the replay date", () => {
  // the archive reconstruction watched these tails work through delhi on the
  // fog day — the tower should name them, not invented traffic
  assert.equal(opsCallsign("VIDP", 0), "IGO-6021");
  assert.equal(opsCallsign("VIDP", 1), "IGO-786E");
  const pool = new Set<string>();
  for (let i = 0; i < 12; i += 1) pool.add(opsCallsign("VIDP", i).split("-")[0]);
  assert.equal(pool.has("TRK"), false, "never a placeholder token");
  for (const code of pool) {
    assert.ok(["IGO", "AIC", "VTI", "SEJ", "AKJ", "AXB"].includes(code), `unexpected operator ${code}`);
  }
});

test("us airports draw us majors", () => {
  const pool = new Set<string>();
  for (let i = 0; i < 12; i += 1) pool.add(opsCallsign("KJFK", i).split("-")[0]);
  const realistic = ["JBU", "DAL", "AAL", "UAL", "SWA", "BAW", "VIR"];
  for (const code of pool) assert.ok(realistic.includes(code), `unexpected operator ${code}`);
});

test("callsigns carry flight numbers and are deterministic per airport and slot", () => {
  const first = opsCallsign("VIDP", 0);
  assert.equal(opsCallsign("VIDP", 0), first, "same airport same slot is stable");
  assert.match(first, /^[A-Z]{3}-\d{2,4}$/);
  assert.notEqual(opsCallsign("VIDP", 1), opsCallsign("VIDP", 2), "slots differ");
});

test("uncovered regions fall back to international carriers, never placeholder", () => {
  const call = opsCallsign("SBBR", 0);
  assert.match(call, /^[A-Z]{3}-\d{2,4}$/);
  assert.equal(call.startsWith("TRK"), false);
});
