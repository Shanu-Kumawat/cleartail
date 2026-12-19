export interface GeoPoint {
  lat: number;
  lon: number;
}

export interface RotationHopInput {
  hop?: number;
  airport: string;
  propagated_delay_min: number;
  lvp_active: boolean;
}

export interface RotationLeg {
  from: string;
  to: string;
  delayMin: number;
  fogged: boolean;
}

export type AirportVisualStatus = "lvp" | "haze" | "clear";

const clamp01 = (value: number) => Math.max(0, Math.min(1, value));

export function fogSeverity(visibilityM: number, lvpActive: boolean): number {
  if (!Number.isFinite(visibilityM)) return lvpActive ? 0.85 : 0;
  if (visibilityM <= 175) return 1;
  if (visibilityM < 550 || lvpActive) {
    return Math.min(1, 0.75 + (0.25 * (550 - visibilityM)) / 375);
  }
  if (visibilityM < 1500) return 0.55;
  if (visibilityM < 4000) return 0.2;
  return 0;
}

export function visualAirportStatus(
  visibilityM: number,
  lvpActive: boolean
): AirportVisualStatus {
  if (lvpActive || visibilityM < 550) return "lvp";
  if (visibilityM < 4000) return "haze";
  return "clear";
}

export function visibilityText(visibilityM: number, source?: string): string {
  const suffix = source?.includes("RVR") ? "RVR" : "vis";
  if (visibilityM < 1000) return `${Math.round(visibilityM)} m ${suffix}`;
  return `${(visibilityM / 1000).toFixed(1)} km ${suffix}`;
}

export function rotationLegs(
  hops: RotationHopInput[],
  destinationIcao: string
): RotationLeg[] {
  const legs: RotationLeg[] = [];
  for (let index = 0; index < hops.length; index += 1) {
    const current = hops[index];
    const next = hops[index + 1];
    legs.push({
      from: current.airport,
      to: next?.airport ?? destinationIcao,
      delayMin: current.propagated_delay_min,
      fogged: current.lvp_active,
    });
  }
  return legs;
}

const toRadians = (deg: number) => (deg * Math.PI) / 180;
const toDegrees = (rad: number) => (rad * 180) / Math.PI;

export function interpolateLeg(from: GeoPoint, to: GeoPoint, t: number): GeoPoint {
  const clamped = clamp01(t);
  if (clamped === 0) return from;
  if (clamped === 1) return to;

  const lat1 = toRadians(from.lat);
  const lon1 = toRadians(from.lon);
  const lat2 = toRadians(to.lat);
  const lon2 = toRadians(to.lon);
  const deltaLat = lat2 - lat1;
  const deltaLon = lon2 - lon1;
  const a =
    Math.sin(deltaLat / 2) ** 2 +
    Math.cos(lat1) * Math.cos(lat2) * Math.sin(deltaLon / 2) ** 2;
  const angularDistance = 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));

  if (angularDistance < 1e-12) return from;
  const sinDistance = Math.sin(angularDistance);
  const weightA = Math.sin((1 - clamped) * angularDistance) / sinDistance;
  const weightB = Math.sin(clamped * angularDistance) / sinDistance;
  const x =
    weightA * Math.cos(lat1) * Math.cos(lon1) +
    weightB * Math.cos(lat2) * Math.cos(lon2);
  const y =
    weightA * Math.cos(lat1) * Math.sin(lon1) +
    weightB * Math.cos(lat2) * Math.sin(lon2);
  const z = weightA * Math.sin(lat1) + weightB * Math.sin(lat2);
  return {
    lat: toDegrees(Math.atan2(z, Math.sqrt(x * x + y * y))),
    lon: toDegrees(Math.atan2(y, x)),
  };
}

export function bearingDegrees(from: GeoPoint, to: GeoPoint): number {
  const lat1 = toRadians(from.lat);
  const lat2 = toRadians(to.lat);
  const deltaLon = toRadians(to.lon - from.lon);
  const y = Math.sin(deltaLon) * Math.cos(lat2);
  const x =
    Math.cos(lat1) * Math.sin(lat2) -
    Math.sin(lat1) * Math.cos(lat2) * Math.cos(deltaLon);
  return (toDegrees(Math.atan2(y, x)) + 360) % 360;
}

export function aircraftPositionAt(
  legs: RotationLeg[],
  points: Record<string, GeoPoint>,
  phase: number
): { position: GeoPoint; bearingDeg: number; legIndex: number } {
  if (legs.length === 0) {
    return { position: { lat: 0, lon: 0 }, bearingDeg: 0, legIndex: -1 };
  }
  const wrapped = clamp01(phase);
  if (wrapped === 1) {
    const last = legs[legs.length - 1];
    const from = points[last.from];
    const to = points[last.to];
    return {
      position: to,
      bearingDeg: bearingDegrees(from, to),
      legIndex: legs.length - 1,
    };
  }
  const scaled = wrapped * legs.length;
  const legIndex = Math.min(legs.length - 1, Math.floor(scaled));
  const leg = legs[legIndex];
  const from = points[leg.from];
  const to = points[leg.to];
  const localT = scaled - legIndex;
  return {
    position: interpolateLeg(from, to, localT),
    bearingDeg: bearingDegrees(from, to),
    legIndex,
  };
}
