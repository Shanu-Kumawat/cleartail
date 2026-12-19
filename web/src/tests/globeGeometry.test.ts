import assert from "node:assert/strict";
import test from "node:test";
import { arcDotPositions, arcHeightForDistanceKm, buildArcPositions, runwayGeometry } from "../globe/globeGeometry";

test("arcHeightForDistanceKm keeps short hops low and caps long arcs", () => {
  assert.equal(arcHeightForDistanceKm(0), 35_000);
  assert.equal(arcHeightForDistanceKm(500) > 35_000, true);
  assert.equal(arcHeightForDistanceKm(5000), 180_000);
});

test("buildArcPositions starts and ends at ground level with a raised midpoint", () => {
  const delhi = { lat: 28.5665, lon: 77.1031 };
  const hyderabad = { lat: 17.2403, lon: 78.4294 };
  const positions = buildArcPositions(delhi, hyderabad, 16);
  assert.equal(positions.length, 17);
  assert.equal(positions[0].heightM, 0);
  assert.equal(positions[16].heightM, 0);
  assert.equal(positions[8].heightM > 50_000, true);
  assert.equal(positions[8].lat < delhi.lat && positions[8].lat > hyderabad.lat, true);
});

test("runwayGeometry produces an exaggerated but finite miniature airfield", () => {
  const center = { lat: 28.5665, lon: 77.1031 };
  const geo = runwayGeometry(center, 110);
  assert.equal(geo.thresholds.length, 2);
  assert.equal(Number.isFinite(geo.terminal.lat), true);
  assert.equal(Number.isFinite(geo.terminal.lon), true);
  assert.equal(geo.lengthM, 120_000);
  assert.equal(geo.widthM, 18_000);
});

test("runwayGeometry can scale context airports below evidence-airport prominence", () => {
  const center = { lat: 23.0772, lon: 72.6347 };
  const geo = runwayGeometry(center, 105, 0.55);
  assert.equal(geo.lengthM, 66_000);
  assert.equal(geo.widthM, 9_900);
});

test("arcDotPositions keeps endpoints and spaces luminous route beads", () => {
  const positions = buildArcPositions({ lat: 28.5, lon: 77.1 }, { lat: 17.2, lon: 78.4 }, 16);
  const beads = arcDotPositions(positions, 2);
  assert.equal(beads[0], positions[0]);
  assert.equal(beads.at(-1), positions[16]);
  assert.equal(beads.length, 9);
  assert.equal(beads[1], positions[2]);
});
