import type { GeoPoint } from "./aviationModel";

export const AIRPORT_POINTS: Record<string, GeoPoint> = {
  VIDP: { lat: 28.5665, lon: 77.1031 },
  VILK: { lat: 26.7606, lon: 80.8893 },
  VIAR: { lat: 31.7096, lon: 74.7973 },
  VIJP: { lat: 26.8242, lon: 75.8122 },
  VEPT: { lat: 25.5913, lon: 85.088 },
  VOBL: { lat: 13.1986, lon: 77.7066 },
  VABB: { lat: 19.0896, lon: 72.8656 },
  VOHS: { lat: 17.2403, lon: 78.4294 },
  VOGO: { lat: 15.3808, lon: 73.8314 },
  VOMM: { lat: 12.9941, lon: 80.1709 },
  VECC: { lat: 22.6547, lon: 88.4467 },
  VAPO: { lat: 18.5821, lon: 73.9197 },
};

const IATA_TO_ICAO: Record<string, string> = {
  DEL: "VIDP",
  LKO: "VILK",
  ATQ: "VIAR",
  JAI: "VIJP",
  PAT: "VEPT",
  BLR: "VOBL",
  BOM: "VABB",
  HYD: "VOHS",
  GOI: "VOGO",
  MAA: "VOMM",
  CCU: "VECC",
  PNQ: "VAPO",
};

export function airportPointFor(code: string): GeoPoint | undefined {
  const clean = code.trim().toUpperCase();
  return AIRPORT_POINTS[clean] ?? AIRPORT_POINTS[IATA_TO_ICAO[clean]];
}

export function icaoForAirportCode(code: string): string {
  const clean = code.trim().toUpperCase();
  return AIRPORT_POINTS[clean] ? clean : IATA_TO_ICAO[clean] ?? clean;
}

export function destinationIcaoForRoute(route: string): string {
  const finalToken = route.split("->").pop()?.trim() ?? "";
  return icaoForAirportCode(finalToken);
}
