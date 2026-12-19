import { interpolateLeg, type GeoPoint } from "./aviationModel";

export interface ArcPosition extends GeoPoint {
  heightM: number;
}

const EARTH_RADIUS_M = 6_371_008.8;
const toRadians = (deg: number) => (deg * Math.PI) / 180;
const toDegrees = (rad: number) => (rad * 180) / Math.PI;

export function distanceKm(from: GeoPoint, to: GeoPoint): number {
  const lat1 = toRadians(from.lat);
  const lat2 = toRadians(to.lat);
  const deltaLat = lat2 - lat1;
  const deltaLon = toRadians(to.lon - from.lon);
  const a =
    Math.sin(deltaLat / 2) ** 2 +
    Math.cos(lat1) * Math.cos(lat2) * Math.sin(deltaLon / 2) ** 2;
  return (2 * EARTH_RADIUS_M * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a))) / 1000;
}

export function arcHeightForDistanceKm(distanceKm: number): number {
  return Math.min(180_000, 35_000 + Math.max(0, distanceKm) * 29);
}

export function buildArcPositions(
  from: GeoPoint,
  to: GeoPoint,
  segments = 32
): ArcPosition[] {
  const count = Math.max(2, Math.floor(segments));
  const height = arcHeightForDistanceKm(distanceKm(from, to));
  const positions: ArcPosition[] = [];
  for (let index = 0; index <= count; index += 1) {
    const t = index / count;
    const point = interpolateLeg(from, to, t);
    positions.push({
      ...point,
      heightM: index === 0 || index === count ? 0 : Math.sin(Math.PI * t) * height,
    });
  }
  return positions;
}

export function arcDotPositions(positions: ArcPosition[], step = 2): ArcPosition[] {
  const stride = Math.max(1, Math.floor(step));
  return positions.filter((_, index) => index % stride === 0 || index === positions.length - 1);
}

export function offsetPoint(origin: GeoPoint, bearingDeg: number, distanceM: number): GeoPoint {
  const angular = distanceM / EARTH_RADIUS_M;
  const bearing = toRadians(bearingDeg);
  const lat1 = toRadians(origin.lat);
  const lon1 = toRadians(origin.lon);
  const lat2 = Math.asin(
    Math.sin(lat1) * Math.cos(angular) +
      Math.cos(lat1) * Math.sin(angular) * Math.cos(bearing)
  );
  const lon2 =
    lon1 +
    Math.atan2(
      Math.sin(bearing) * Math.sin(angular) * Math.cos(lat1),
      Math.cos(angular) - Math.sin(lat1) * Math.sin(lat2)
    );
  return { lat: toDegrees(lat2), lon: toDegrees(lon2) };
}

export interface RunwayGeometry {
  thresholds: [GeoPoint, GeoPoint];
  terminal: GeoPoint;
  apron: GeoPoint;
  lengthM: number;
  widthM: number;
  bearingDeg: number;
}

export function runwayGeometry(center: GeoPoint, bearingDeg: number, scale = 1): RunwayGeometry {
  const lengthM = Math.round(120_000 * scale);
  const widthM = Math.round(18_000 * scale);
  const half = lengthM / 2;
  return {
    thresholds: [
      offsetPoint(center, bearingDeg + 180, half),
      offsetPoint(center, bearingDeg, half),
    ],
    terminal: offsetPoint(center, bearingDeg + 90, 24_000 * scale),
    apron: offsetPoint(center, bearingDeg + 90, 14_000 * scale),
    lengthM,
    widthM,
    bearingDeg,
  };
}
