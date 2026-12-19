import type { GeoPoint } from "./aviationModel";
import { bearingDegrees } from "./aviationModel";

export type ChaseMode = "chase" | "cockpit";

export interface ChaseView {
  lon: number;
  lat: number;
  heightM: number;
  headingDeg: number;
  pitchDeg: number;
}

const DEGREE_METERS = 111_320;

export interface MovingCraftSample {
  position: GeoPoint;
  heightM: number;
  bearingDeg: number;
}

/**
 * Step backwards along a bearing by `distanceM`, staying on the sphere.
 */
export function retreatAlongBearing(
  position: GeoPoint,
  bearingDeg: number,
  distanceM: number
): GeoPoint {
  const backRad = ((bearingDeg + 180) * Math.PI) / 180;
  const dLat = (Math.cos(backRad) * distanceM) / DEGREE_METERS;
  const cosLat = Math.max(0.2, Math.cos((position.lat * Math.PI) / 180));
  const dLon = (Math.sin(backRad) * distanceM) / (DEGREE_METERS * cosLat);
  return { lat: position.lat + dLat, lon: position.lon + dLon };
}

/**
 * Camera placement for the two airside viewpoints. `chase` sits behind and
 * above the aircraft looking along its motion; `cockpit` sits at the nose
 * with a slight downward scan, the takeoff/landing lookout.
 */
export function chaseViewForSample(sample: MovingCraftSample, mode: ChaseMode): ChaseView {
  if (mode === "cockpit") {
    const nose = retreatAlongBearing(sample.position, sample.bearingDeg, -4_000);
    return {
      lon: nose.lon,
      lat: nose.lat,
      heightM: sample.heightM + 1_200,
      headingDeg: sample.bearingDeg,
      pitchDeg: -14,
    };
  }
  const behind = retreatAlongBearing(sample.position, sample.bearingDeg, 150_000);
  return {
    lon: behind.lon,
    lat: behind.lat,
    heightM: sample.heightM + 62_000,
    headingDeg: sample.bearingDeg,
    pitchDeg: -21,
  };
}

/**
 * Bearing between two successive samples, holding the last bearing when the
 * craft is effectively stationary (ground ops at the arc endpoints).
 */
export function bearingFromSamples(
  previous: MovingCraftSample | null,
  next: MovingCraftSample,
  fallbackDeg = 0
): number {
  if (!previous) return fallbackDeg;
  const dLat = Math.abs(next.position.lat - previous.position.lat);
  const dLon = Math.abs(next.position.lon - previous.position.lon);
  if (dLat + dLon < 1e-5) return previous.bearingDeg;
  return bearingDegrees(previous.position, next.position);
}
