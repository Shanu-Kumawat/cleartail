import type { AirportStatus, CascadeResponse } from "../types/cleartail";
import { AIRPORT_POINTS, airportPointFor, destinationIcaoForRoute } from "./airportGeo";
import { CONTEXT_AIRPORTS, type ContextAirport } from "./contextAirports";
import { WORLD_AIRPORTS, WORLD_TRAFFIC_ROUTES } from "./worldTheater";
import {
  fogSeverity,
  rotationLegs,
  visibilityText,
  visualAirportStatus,
  type AirportVisualStatus,
  type GeoPoint,
} from "./aviationModel";
import { buildArcPositions, type ArcPosition } from "./globeGeometry";

export const SCHEMATIC_MOTION_LABEL = "SCHEMATIC_ROTATION_MODEL";
export const SCHEMATIC_TRAFFIC_LABEL = "SCHEMATIC_TRAFFIC_MODEL";

export interface GlobeAirportVisual {
  icao: string;
  city: string;
  position: GeoPoint;
  status: AirportVisualStatus;
  severity: number;
  visibilityM: number;
  visibilityLabel: string;
  fogRadiusM: number;
  runwayBearingDeg: number;
  onRotation: boolean;
  source: AirportStatus["source"];
}

export interface GlobeLegVisual {
  from: string;
  to: string;
  delayMin: number;
  fogged: boolean;
  positions: ArcPosition[];
  ribbonWidthM: number;
  ribbonHeightM: number;
}

export interface GlobeAircraftVisual {
  id: string;
  phase: number;
  speedPerSecond: number;
}

export interface GlobeTrafficLegVisual {
  from: string;
  to: string;
  positions: ArcPosition[];
  ribbonWidthM: number;
  ribbonHeightM: number;
}

export interface GlobeTrafficAircraftVisual {
  id: string;
  legIndex: number;
  phase: number;
  speedPerSecond: number;
  direction: 1 | -1;
  pixelSize: number;
}

export interface GlobeSceneModel {
  airports: GlobeAirportVisual[];
  contextAirports: ContextAirport[];
  worldAirports: Array<{ icao: string; lat: number; lon: number }>;
  worldTrafficLegs: GlobeTrafficLegVisual[];
  worldTrafficAircraft: GlobeTrafficAircraftVisual[];
  legs: GlobeLegVisual[];
  aircraft: GlobeAircraftVisual[];
  trafficLegs: GlobeTrafficLegVisual[];
  trafficAircraft: GlobeTrafficAircraftVisual[];
  motionLabel: typeof SCHEMATIC_MOTION_LABEL;
  trafficLabel: typeof SCHEMATIC_TRAFFIC_LABEL;
}


const TRAFFIC_ROUTES: Array<[string, string]> = [
  ["VIDP", "VABB"],
  ["VIDP", "VOBL"],
  ["VIDP", "VOMM"],
  ["VIDP", "VECC"],
  ["VIDP", "VOHS"],
  ["VABB", "VOBL"],
  ["VABB", "VOGO"],
  ["VABB", "VAAH"],
  ["VABB", "VANP"],
  ["VOBL", "VOMM"],
  ["VOBL", "VOCI"],
  ["VOMM", "VOCI"],
  ["VOHS", "VAPO"],
  ["VOHS", "VOML"],
  ["VECC", "VEBD"],
  ["VECC", "VEBS"],
  ["VECC", "VEGT"],
  ["VIAR", "VIDP"],
  ["VIDP", "VILK"],
  ["VIDP", "VIJP"],
  ["VAAH", "VAUD"],
  ["VOBL", "VOML"],
  ["VOMM", "VOTV"],
];

function contextPointByIcao(): Record<string, GeoPoint> {
  const points: Record<string, GeoPoint> = { ...AIRPORT_POINTS };
  for (const airport of CONTEXT_AIRPORTS) points[airport.icao] = airport.position;
  return points;
}

function buildTraffic(points: Record<string, GeoPoint>): {
  trafficLegs: GlobeTrafficLegVisual[];
  trafficAircraft: GlobeTrafficAircraftVisual[];
} {
  const trafficLegs = TRAFFIC_ROUTES.flatMap(([from, to]) => {
    const start = points[from];
    const end = points[to];
    if (!start || !end) return [];
    return [{ from, to, positions: buildArcPositions(start, end, 20), ribbonWidthM: 8_000, ribbonHeightM: 3_500 }];
  });
  const trafficAircraft = trafficLegs.flatMap((leg, legIndex) =>
    [0, 1].map((slot) => ({
      id: `traffic-${leg.from}-${leg.to}-${slot}`,
      legIndex,
      phase: ((legIndex * 37 + slot * 53) % 100) / 100,
      speedPerSecond: 0.008 + ((legIndex + slot) % 5) * 0.0018,
      direction: ((legIndex + slot) % 2 === 0 ? 1 : -1) as 1 | -1,
      pixelSize: slot === 0 ? 19 : 16,
    }))
  );
  return { trafficLegs, trafficAircraft };
}

export const RUNWAY_BEARINGS: Record<string, number> = {
  VIDP: 110,
  VILK: 90,
  VIAR: 140,
  VIJP: 95,
  VEPT: 105,
  VABB: 125,
  VOHS: 105,
  VOBL: 130,
  VOGO: 115,
  VOMM: 120,
  VECC: 105,
  VAPO: 110,
};

/**
 * Global traffic theater: a stride-sampled subset of the baked world routes so
 * density stays even across regions without per-frame cost exploding. No
 * ribbons — glyphs only, smaller and dimmer than the indian detail traffic.
 * Geographic filler; no operational state is implied.
 */
function buildWorldTraffic(): {
  worldTrafficLegs: GlobeTrafficLegVisual[];
  worldTrafficAircraft: GlobeTrafficAircraftVisual[];
} {
  const positions = new Map(WORLD_AIRPORTS.map((airport) => [airport.icao, airport]));
  const stride = 5;
  const legs: GlobeTrafficLegVisual[] = [];
  for (let index = 0; index < WORLD_TRAFFIC_ROUTES.length; index += stride) {
    const [from, to] = WORLD_TRAFFIC_ROUTES[index];
    const start = positions.get(from);
    const end = positions.get(to);
    if (!start || !end) continue;
    legs.push({
      from,
      to,
      positions: buildArcPositions({ lat: start.lat, lon: start.lon }, { lat: end.lat, lon: end.lon }, 16),
      ribbonWidthM: 0,
      ribbonHeightM: 0,
    });
  }
  const aircraft = legs.flatMap((leg, legIndex) => {
    const count = legIndex % 3 === 0 ? 2 : 1;
    return Array.from({ length: count }, (_, slot) => ({
      id: `world-${leg.from}-${leg.to}-${legIndex}-${slot}`,
      legIndex,
      phase: ((legIndex * 41 + slot * 57) % 100) / 100,
      speedPerSecond: 0.006 + ((legIndex + slot) % 5) * 0.0016,
      direction: ((legIndex + slot) % 2 === 0 ? 1 : -1) as 1 | -1,
      pixelSize: 13,
    }));
  });
  return { worldTrafficLegs: legs, worldTrafficAircraft: aircraft };
}

export function buildGlobeSceneModel(
  airportStatuses: AirportStatus[],
  cascade: CascadeResponse
): GlobeSceneModel {
  const destinationIcao = destinationIcaoForRoute(cascade.route);
  const rotationCodes = new Set([...cascade.hops.map((hop) => hop.airport), destinationIcao]);
  const airports = airportStatuses.flatMap((airport) => {
    const position = airportPointFor(airport.icao);
    if (!position) return [];
    const severity = fogSeverity(airport.visibility_m, airport.lvp_active);
    return [
      {
        icao: airport.icao,
        city: airport.city,
        position,
        status: visualAirportStatus(airport.visibility_m, airport.lvp_active),
        severity,
        visibilityM: airport.visibility_m,
        visibilityLabel: visibilityText(airport.rvr_m, "MEASURED_RVR"),
        fogRadiusM: severity === 0 ? 0 : 72_000 + severity * 168_000,
        runwayBearingDeg: RUNWAY_BEARINGS[airport.icao] ?? 110,
        onRotation: rotationCodes.has(airport.icao),
        source: airport.source,
      },
    ];
  });

  const pointByIcao: Record<string, GeoPoint> = {};
  for (const airport of airportStatuses) {
    const point = airportPointFor(airport.icao);
    if (point) pointByIcao[airport.icao] = point;
  }
  const destinationPoint = airportPointFor(destinationIcao);
  if (destinationPoint) pointByIcao[destinationIcao] = destinationPoint;

  const legs = rotationLegs(cascade.hops, destinationIcao).flatMap((leg) => {
    const from = pointByIcao[leg.from];
    const to = pointByIcao[leg.to];
    if (!from || !to) return [];
    return [
      {
        ...leg,
        positions: buildArcPositions(from, to, 32),
        ribbonWidthM: leg.fogged ? 46_000 : 30_000,
        ribbonHeightM: 7_000,
      },
    ];
  });

  const trafficPoints = { ...contextPointByIcao(), ...pointByIcao };
  const traffic = buildTraffic(trafficPoints);
  const observedCodes = new Set(Object.keys(AIRPORT_POINTS));
  return {
    airports,
    contextAirports: CONTEXT_AIRPORTS.filter((airport) => !observedCodes.has(airport.icao)),
    legs,
    aircraft: [
      { id: "rotation-lead", phase: 0.08, speedPerSecond: 0.018 },
      { id: "rotation-trail", phase: 0.48, speedPerSecond: 0.018 },
    ],
    trafficLegs: traffic.trafficLegs,
    trafficAircraft: traffic.trafficAircraft,
    worldAirports: WORLD_AIRPORTS.filter((airport) => !observedCodes.has(airport.icao)),
    ...buildWorldTraffic(),
    motionLabel: SCHEMATIC_MOTION_LABEL,
    trafficLabel: SCHEMATIC_TRAFFIC_LABEL,
  };
}
