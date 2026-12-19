/**
 * Wind streamline field integration, adapted from God's Eye View
 * (https://github.com/bilawalsidhu/gods-eye-view), MIT License,
 * Copyright (c) 2026 Bilawal Sidhu. See web/THIRD_PARTY_NOTICES.md.
 *
 * Adapted for TypeScript and the India-only bounded grid: seeds fall inside
 * the rectangle and paths stop at its edges, which the original already
 * supports via `bounds`; antimeridian wrapping is kept but never exercised
 * by the Indian window.
 */

export interface WindField {
  u: ArrayLike<number>;
  v: ArrayLike<number>;
  nx: number;
  ny: number;
  lo1: number;
  la1: number;
  dx: number;
  dy: number;
}

export interface WindBounds {
  west: number;
  south: number;
  east: number;
  north: number;
}

export interface WindPath {
  coordinates: Array<[number, number]>;
  speed: number;
  seed: number;
  phase: number;
}

export const WIND_PATH_LIMIT = 2400;
export const WIND_PATH_STEPS = 16;
export const WIND_DISPLAY_HEIGHT_METERS = 12_000;

const DEGREE_METERS = 111_320;
const GOLDEN_ANGLE = 137.50776405003785;

export function hypot2(x: number, y: number): number {
  return Math.sqrt(x * x + y * y);
}

export function wrapLongitude(lon: number): number {
  return ((((lon + 180) % 360) + 360) % 360) - 180;
}

export function metersPerDegreeLon(lat: number): number {
  return 111_320 * Math.cos((lat * Math.PI) / 180);
}

interface CellRef {
  a: number;
  b: number;
  c: number;
  d: number;
  tx: number;
  ty: number;
}

function gridCell(field: WindField, lon: number, lat: number): CellRef {
  const x = ((wrapLongitude(lon - field.lo1) + 360) % 360) / field.dx;
  const y = (field.la1 - lat) / field.dy;
  const x0 = Math.floor(x);
  const tx = x - x0;
  const yClamped = Math.max(0, Math.min(field.ny - 1, y));
  const y0 = Math.floor(yClamped);
  const y1 = Math.min(field.ny - 1, y0 + 1);
  const ty = yClamped - y0;
  const left = ((x0 % field.nx) + field.nx) % field.nx;
  const right = Math.min(field.nx - 1, left + 1);
  return {
    a: y0 * field.nx + left,
    b: y0 * field.nx + right,
    c: y1 * field.nx + left,
    d: y1 * field.nx + right,
    tx,
    ty,
  };
}

function interpolateCell(values: ArrayLike<number>, cell: CellRef): number {
  return (
    (values[cell.a] * (1 - cell.tx) + values[cell.b] * cell.tx) * (1 - cell.ty) +
    (values[cell.c] * (1 - cell.tx) + values[cell.d] * cell.tx) * cell.ty
  );
}

export function sampleWind(
  field: WindField,
  lon: number,
  lat: number,
  result: { u: number; v: number }
): { u: number; v: number } {
  const cell = gridCell(field, lon, lat);
  result.u = interpolateCell(field.u, cell);
  result.v = interpolateCell(field.v, cell);
  return result;
}

function withinBounds(bounds: WindBounds | null, lon: number, lat: number): boolean {
  if (!bounds) return true;
  if (lat < bounds.south || lat > bounds.north) return false;
  const span = bounds.east - bounds.west;
  return ((((lon - bounds.west) % 360) + 360) % 360) <= span;
}

function advance(
  field: WindField,
  point: [number, number],
  seconds: number,
  scratch: { u: number; v: number },
  bounds: WindBounds | null
): [number, number] | null {
  sampleWind(field, point[0], point[1], scratch);
  if (!Number.isFinite(scratch.u + scratch.v) || hypot2(scratch.u, scratch.v) < 0.15) return null;
  const lonRate = scratch.u / metersPerDegreeLon(point[1]);
  const latRate = scratch.v / DEGREE_METERS;
  const dt =
    Math.sign(seconds) *
    Math.min(Math.abs(seconds), 0.75 / Math.max(Math.abs(lonRate), Math.abs(latRate), 1e-12));
  const midLat = point[1] + latRate * dt * 0.5;
  if (Math.abs(midLat) > 88.5) return null;
  sampleWind(field, point[0] + lonRate * dt * 0.5, midLat, scratch);
  if (!Number.isFinite(scratch.u + scratch.v)) return null;
  const lon = wrapLongitude(point[0] + (scratch.u * dt) / metersPerDegreeLon(midLat));
  const lat = point[1] + (scratch.v * dt) / DEGREE_METERS;
  if (Math.abs(lat) > 88.5 || Math.abs(lon - point[0]) > 180) return null;
  if (Math.abs(lon - point[0]) + Math.abs(lat - point[1]) < 1e-8) return null;
  if (!withinBounds(bounds, lon, lat)) return null;
  return [lon, lat];
}

export function bakeWindStreamlines(
  field: WindField,
  {
    count = WIND_PATH_LIMIT,
    steps = WIND_PATH_STEPS,
    stepSeconds = 1800,
    bounds = null,
  }: { count?: number; steps?: number; stepSeconds?: number; bounds?: WindBounds | null } = {}
): WindPath[] {
  if (!field || field.nx < 2 || field.ny < 2 || !(field.dx > 0) || !(field.dy > 0) || !field.u || !field.v) {
    return [];
  }
  const budget = Math.min(WIND_PATH_LIMIT, Math.max(0, Math.floor(count)));
  const halfSteps = Math.min(WIND_PATH_STEPS, Math.max(1, Math.floor(steps)));
  const interval = Math.min(3600, Math.max(1, stepSeconds));
  const paths: WindPath[] = [];
  const scratch = { u: 0, v: 0 };
  const rad = Math.PI / 180;
  const south = Math.max(-88, bounds ? bounds.south : -88) * rad;
  const north = Math.min(88, bounds ? bounds.north : 88) * rad;
  const lonSpan = bounds ? bounds.east - bounds.west : 360;
  for (let seed = 0; seed < budget; seed += 1) {
    const lon = bounds
      ? wrapLongitude(bounds.west + ((seed * GOLDEN_ANGLE) % lonSpan))
      : wrapLongitude(seed * GOLDEN_ANGLE);
    const share = (seed + 0.5) / budget;
    const lat =
      Math.asin(Math.sin(south) + share * (Math.sin(north) - Math.sin(south))) / rad;
    const center: [number, number] = [lon, lat];
    sampleWind(field, lon, lat, scratch);
    const speed = hypot2(scratch.u, scratch.v);
    if (!Number.isFinite(speed) || speed < 0.15) continue;
    const backward: Array<[number, number]> = [];
    const forward: Array<[number, number]> = [];
    let point = center;
    for (let step = 0; step < halfSteps; step += 1) {
      const next = advance(field, point, -interval, scratch, bounds);
      if (!next) break;
      backward.push(next);
      point = next;
    }
    point = center;
    for (let step = 0; step < halfSteps; step += 1) {
      const next = advance(field, point, interval, scratch, bounds);
      if (!next) break;
      forward.push(next);
      point = next;
    }
    const coordinates: Array<[number, number]> = [...backward.reverse(), center, ...forward];
    if (coordinates.length < 3) continue;
    paths.push({
      coordinates,
      speed,
      seed,
      phase: ((seed + 1) * 0.6180339887498949) % 1,
    });
  }
  return paths;
}
