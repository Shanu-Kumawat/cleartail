import type { GeoPoint } from "./aviationModel";
import type { RunwayGeometry } from "./globeGeometry";

export const SCHEMATIC_OPS_LABEL = "SCHEMATIC_OPS_MODEL";

export interface OpsSample {
  position: GeoPoint;
  heightM: number;
  bearingDeg: number;
  airborne: boolean;
  visible: boolean;
}

const EARTH_RADIUS_M = 6_371_008.8;
const toRadians = (deg: number) => (deg * Math.PI) / 180;
const toDegrees = (rad: number) => (rad * 180) / Math.PI;

function offsetPoint(origin: GeoPoint, bearingDeg: number, distanceM: number): GeoPoint {
  const angular = distanceM / EARTH_RADIUS_M;
  const bearing = toRadians(bearingDeg);
  const lat1 = toRadians(origin.lat);
  const lon1 = toRadians(origin.lon);
  const lat2 = Math.asin(
    Math.sin(lat1) * Math.cos(angular) + Math.cos(lat1) * Math.sin(angular) * Math.cos(bearing)
  );
  const lon2 =
    lon1 +
    Math.atan2(
      Math.sin(bearing) * Math.sin(angular) * Math.cos(lat1),
      Math.cos(angular) - Math.sin(lat1) * Math.sin(lat2)
    );
  return { lat: toDegrees(lat2), lon: toDegrees(lon2) };
}

/**
 * One exaggerated miniature takeoff cycle, normalised to phase 0..1.
 *
 * 0.00-0.30  ground roll from the upwind threshold along the runway bearing
 * 0.30-0.62  rotate and climb out, still runway-aligned, rising to 26 km
 * 0.62-1.00  departed; the airframe is hidden while it "positions back"
 *
 * Everything here is schematic theatre at the miniature airfield scale —
 * never observed movement. The UI must carry SCHEMATIC_OPS_MODEL.
 */
export function takeoffSample(runway: RunwayGeometry, phase: number): OpsSample {
  const wrapped = ((phase % 1) + 1) % 1;
  const threshold = runway.thresholds[0];
  if (wrapped < 0.3) {
    const roll = wrapped / 0.3;
    const distance = roll * runway.lengthM * 0.66;
    return {
      position: offsetPoint(threshold, runway.bearingDeg, distance),
      heightM: 0,
      bearingDeg: runway.bearingDeg,
      airborne: false,
      visible: true,
    };
  }
  if (wrapped < 0.62) {
    const climb = (wrapped - 0.3) / 0.32;
    const distance = runway.lengthM * 0.66 + climb * runway.lengthM * 1.15;
    return {
      position: offsetPoint(threshold, runway.bearingDeg, distance),
      heightM: climb * climb * 26_000,
      bearingDeg: runway.bearingDeg,
      airborne: true,
      visible: true,
    };
  }
  return {
    position: offsetPoint(threshold, runway.bearingDeg, runway.lengthM * 0.4),
    heightM: 0,
    bearingDeg: runway.bearingDeg,
    airborne: false,
    visible: false,
  };
}

/**
 * A slow taxi shuttle from the apron towards the runway and back, with
 * dwell at both ends. Straight spherical interpolation, honest and simple.
 */
export function taxiSample(runway: RunwayGeometry, phase: number): OpsSample {
  const wrapped = ((phase % 1) + 1) % 1;
  let leg: number;
  if (wrapped < 0.38) leg = wrapped / 0.38;
  else if (wrapped < 0.5) leg = 1;
  else if (wrapped < 0.88) leg = 1 - (wrapped - 0.5) / 0.38;
  else leg = 0;
  const target = offsetPoint(runway.apron, runway.bearingDeg, runway.lengthM * 0.3);
  const position = {
    lat: runway.apron.lat + (target.lat - runway.apron.lat) * leg,
    lon: runway.apron.lon + (target.lon - runway.apron.lon) * leg,
  };
  const outbound = wrapped < 0.5;
  return {
    position,
    heightM: 0,
    bearingDeg: outbound ? runway.bearingDeg : runway.bearingDeg + 180,
    airborne: false,
    visible: true,
  };
}

/**
 * Oblique three-quarter diorama framing: off the runway's side and slightly
 * behind the upwind end, high enough that the whole exaggerated miniature
 * reads as a model instead of a flat band.
 */
export function opsCameraView(center: GeoPoint, runway: RunwayGeometry): {
  lon: number;
  lat: number;
  heightM: number;
  headingDeg: number;
  pitchDeg: number;
} {
  const sideBearing = runway.bearingDeg + 128;
  const back = offsetPoint(center, sideBearing, runway.lengthM * 1.05);
  const heading = (sideBearing + 180) % 360;
  return {
    lon: back.lon,
    lat: back.lat,
    heightM: 235_000,
    headingDeg: heading,
    pitchDeg: -47,
  };
}
