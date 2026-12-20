/**
 * trueField.ts — true-scale airfield geometry for the photorealistic tower
 * view. When google's mesh is live the airport is a real place: runways are
 * 45-60m wide, parallel strips sit a few hundred metres apart, terminals
 * exist in the mesh itself. The miniature theatre (120km strips, fanned
 * parallels, monolithic terminal box) would read as absurd over that — this
 * module builds the same ballet on surveyed geometry instead.
 *
 * Positions, lengths, widths, bearings: real (OurAirports surveys).
 * Movement: still schematic theatre — SCHEMATIC_OPS_MODEL labelling stands.
 */

import type { GeoPoint } from "./aviationModel";
import { offsetPoint, runwayGeometry, type RunwayGeometry } from "./globeGeometry";
import type { BakedRunway } from "./worldRunways";

const FT_TO_M = 0.3048;
const STANDARD_WIDTH_M = 45;

/**
 * One runway at surveyed scale: the bake carries the low-end threshold, the
 * true heading down the strip, and the surveyed length/width — both ends and
 * the real width fall out of that directly.
 */
export function trueRunwayGeometry(baked: BakedRunway): RunwayGeometry {
  const [lat, lon, headingDeg, lengthFt, widthFt] = baked;
  const lengthM = lengthFt * FT_TO_M;
  const widthM = widthFt > 0 ? widthFt * FT_TO_M : STANDARD_WIDTH_M;
  const lowEnd: GeoPoint = { lat, lon };
  const highEnd = offsetPoint(lowEnd, headingDeg, lengthM);
  const midpoint = offsetPoint(lowEnd, headingDeg, lengthM / 2);
  // aprons in reality sit beside the strip a few hundred metres out — which
  // side is unsurveyed, so pick one consistently; clamping keeps aircraft on
  // the surface and the theatre label covers the rest
  const apron = offsetPoint(midpoint, headingDeg + 90, 400);
  const terminal = offsetPoint(midpoint, headingDeg + 90, 750);
  return {
    thresholds: [lowEnd, highEnd],
    terminal,
    apron,
    lengthM,
    widthM,
    bearingDeg: headingDeg,
  };
}

/**
 * Every surveyed strip at its real position — no fanning, no exaggeration.
 * Parallel runways keep their real few-hundred-metre spacing, crossing
 * runways cross where they actually cross.
 */
export function trueFieldLayout(baked: BakedRunway[]): RunwayGeometry[] {
  if (baked.length === 0) return [runwayGeometry({ lat: 0, lon: 0 }, 110, 0.03)];
  return baked.map(trueRunwayGeometry);
}

/** Centroid of the runway system — what the closeup camera should frame. */
export function trueFieldCenter(layout: RunwayGeometry[]): GeoPoint {
  let lat = 0;
  let lon = 0;
  let count = 0;
  for (const strip of layout) {
    for (const end of strip.thresholds) {
      lat += end.lat;
      lon += end.lon;
      count += 1;
    }
  }
  return count > 0 ? { lat: lat / count, lon: lon / count } : { lat: 0, lon: 0 };
}

/**
 * The closeup tower vantage: a few kilometres off the field's quarter, low
 * enough that terminals and towers in the mesh carry the frame, shallow
 * enough to read as a lookout. Distance scales with the largest strip so
 * small fields sit closer and sprawl fields fit whole.
 */
export function trueCameraView(center: GeoPoint, layout: RunwayGeometry[]): {
  lon: number;
  lat: number;
  heightM: number;
  headingDeg: number;
  pitchDeg: number;
} {
  const primary = layout[0];
  const longest = Math.max(...layout.map((strip) => strip.lengthM));
  const sideBearing = primary.bearingDeg + 128;
  // intimate vantage: close enough that the terminal face, taxiway ribbons
  // and mesh texture carry the frame — the survey-map distance read as a
  // model, this reads as standing off the field's shoulder
  const distanceM = longest * 0.95 + 1_400;
  const back = offsetPoint(center, sideBearing, distanceM);
  const heightM = Math.min(2_400, distanceM * 0.3);
  return {
    lon: back.lon,
    lat: back.lat,
    heightM,
    headingDeg: (sideBearing + 180) % 360,
    pitchDeg: -Math.max(13, Math.min(24, (heightM / distanceM) * 57.3 + 4)),
  };
}
