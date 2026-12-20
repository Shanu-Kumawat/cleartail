import type { GeoPoint } from "./aviationModel";
import { runwayGeometry, type RunwayGeometry } from "./globeGeometry";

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
      heightM: climb * climb * runway.lengthM * (26_000 / 120_000),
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
export function opsCameraView(center: GeoPoint, runway: RunwayGeometry, stripCount = 1): {
  lon: number;
  lat: number;
  heightM: number;
  headingDeg: number;
  pitchDeg: number;
} {
  // parallel strips fan sideways of the centre — aim at the fan centroid so
  // the whole spread sits in frame instead of the near strip dominating
  const fanCenter =
    stripCount > 1
      ? offsetPoint(center, runway.bearingDeg + 90, 11_000 * (stripCount - 1))
      : center;
  const sideBearing = runway.bearingDeg + 128;
  const back = offsetPoint(fanCenter, sideBearing, runway.lengthM * 1.05);
  const heading = (sideBearing + 180) % 360;
  return {
    lon: back.lon,
    lat: back.lat,
    heightM: 118_000 + 14_000 * (stripCount - 1),
    headingDeg: heading,
    pitchDeg: -34,
  };
}

/**
 * One exaggerated miniature arrival cycle, normalised to phase 0..1.
 *
 * 0.00-0.42  final approach: descending toward the landing threshold,
 *            aligned with the landing direction
 * 0.42-0.72  touchdown at the threshold and rollout along the runway
 * 0.72-1.00  vacated; hidden while the airframe "positions to the stand"
 *
 * Mirror image of the departure — same schematic theatre, same honesty rules.
 */
export function arrivalSample(runway: RunwayGeometry, phase: number): OpsSample {
  const wrapped = ((phase % 1) + 1) % 1;
  const threshold = runway.thresholds[0];
  if (wrapped < 0.42) {
    const final = wrapped / 0.42;
    // approach starts well out along the reciprocal of the landing direction
    // and converges on the threshold; height melts away on a gentle slope
    const distance = (1 - final) * runway.lengthM * 1.6;
    return {
      position: offsetPoint(threshold, runway.bearingDeg + 180, distance),
      heightM: (1 - final) * (1 - final) * runway.lengthM * (17_000 / 120_000),
      bearingDeg: runway.bearingDeg,
      airborne: true,
      visible: true,
    };
  }
  if (wrapped < 0.72) {
    const rollout = (wrapped - 0.42) / 0.3;
    const distance = rollout * runway.lengthM * 0.55;
    return {
      position: offsetPoint(threshold, runway.bearingDeg, distance),
      heightM: 0,
      bearingDeg: runway.bearingDeg,
      airborne: false,
      visible: true,
    };
  }
  return {
    position: runway.apron,
    heightM: 0,
    bearingDeg: runway.bearingDeg,
    airborne: false,
    visible: false,
  };
}

export interface ParkedSpot {
  position: GeoPoint;
  bearingDeg: number;
}

/**
 * A fan of parked aircraft along the apron edge facing the terminal — static
 * density that makes the diorama read as a live airfield instead of a strip.
 */
export function parkedSpots(runway: RunwayGeometry, count = 4): ParkedSpot[] {
  const spots: ParkedSpot[] = [];
  const across = runway.bearingDeg + 90;
  const scale = runway.lengthM / 120_000;
  for (let index = 0; index < count; index += 1) {
    const along = (index - (count - 1) / 2) * 9_000 * scale;
    const base = offsetPoint(runway.apron, runway.bearingDeg, along);
    // stagger the row depth slightly so the stands do not read as a laser line
    const depth = (3_500 + (index % 2) * 2_500) * scale;
    spots.push({
      position: offsetPoint(base, across, depth),
      bearingDeg: across + 180,
    });
  }
  return spots;
}

/**
 * Lay out the airfield's runways at miniature scale from real baked bearings.
 * Parallel runways (headings within 15 degrees) fan out laterally so they
 * never overlap at the exaggerated length; crossing runways share the field
 * centre. Placement is schematic — bearings are real, positions are theatre.
 */
export function dioramaLayout(
  center: GeoPoint,
  baked: ReadonlyArray<readonly [lat: number, lon: number, headingDeg: number, lengthFt: number, widthFt?: number]>
): RunwayGeometry[] {
  if (baked.length === 0) return [runwayGeometry(center, 110)];
  return baked.map(([, , headingDeg], index) => {
    const primary = baked[0][2];
    const parallel = Math.abs(((headingDeg - primary + 540) % 360) - 180) > 165 ||
      Math.abs(((headingDeg - primary + 540) % 360) - 180) < 15;
    const geometry = runwayGeometry(center, headingDeg);
    if (!parallel || index === 0) return geometry;
    // fan parallel strips sideways in miniature scale — real-world 60m line
    // spacing is invisible once runways are exaggerated to 120km miniatures
    const lateral = 22_000 * index;
    const shift = (point: GeoPoint) => offsetPoint(point, primary + 90, lateral);
    return {
      ...geometry,
      thresholds: [shift(geometry.thresholds[0]), shift(geometry.thresholds[1])] as [GeoPoint, GeoPoint],
    };
  });
}
