import assert from "node:assert/strict";
import test from "node:test";
import { formatVisibility } from "../globe/operationalFormat";

test("formatVisibility uses meters below one kilometre and compact kilometres above", () => {
  assert.equal(formatVisibility(150), "150 m");
  assert.equal(formatVisibility(3000), "3.0 km");
  assert.equal(formatVisibility(8000), "8.0 km");
});
