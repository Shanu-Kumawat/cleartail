import { bearingDegrees, interpolateLeg } from "./aviationModel";
import type { ArcPosition } from "./globeGeometry";

export interface ChainArcLeg {
  from: string;
  to: string;
  positions: ArcPosition[];
}

export interface ChainArcSample {
  lat: number;
  lon: number;
  heightM: number;
  bearingDeg: number;
  legIndex: number;
}

const clamp01 = (value: number) => Math.max(0, Math.min(1, value));

function exactPosition(position: ArcPosition): { lat: number; lon: number } {
  return { lat: position.lat, lon: position.lon };
}

export function sampleChainArc(legs: ChainArcLeg[], phase: number): ChainArcSample {
  if (legs.length === 0) {
    return { lat: 0, lon: 0, heightM: 0, bearingDeg: 0, legIndex: -1 };
  }
  const wrapped = clamp01(phase);
  const scaled = wrapped * legs.length;
  const legIndex = wrapped === 1 ? legs.length - 1 : Math.min(legs.length - 1, Math.floor(scaled));
  const leg = legs[legIndex];
  const positions = leg.positions;
  if (positions.length < 2) {
    const fallback = positions[0] ?? { lat: 0, lon: 0, heightM: 0 };
    return { ...fallback, bearingDeg: 0, legIndex };
  }

  const localT = wrapped === 1 ? 1 : scaled - legIndex;
  const exact = localT * (positions.length - 1);
  const index = Math.min(positions.length - 2, Math.floor(exact));
  const fraction = wrapped === 1 ? 1 : exact - index;
  const a = positions[index];
  const b = positions[index + 1];
  const surface = interpolateLeg(exactPosition(a), exactPosition(b), fraction);
  return {
    ...surface,
    heightM: a.heightM + (b.heightM - a.heightM) * fraction,
    bearingDeg: bearingDegrees(exactPosition(a), exactPosition(b)),
    legIndex,
  };
}
