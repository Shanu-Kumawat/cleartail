/**
 * opsCallsigns.ts — callsign casting for the ops ballet.
 *
 * The movement is schematic theatre and stays labelled as such — but the
 * theatre can cast REAL aircraft: the replay archive reconstructs which
 * rotations actually operated on the fog day (adsb.lol archive), so a delhi
 * tower shows IGO6021 and its sisters — the flights that were genuinely
 * there that morning. airports outside the reconstructed network fall back
 * to real regional operators. deterministic per airport and slot so labels
 * never flicker between frames.
 */

import observedRotationsFixture from "../../../contracts/fixtures/observed_rotations.json";

interface ObservedRotation {
  route: string;
  leg_callsigns?: string[];
  observed_callsigns?: string[];
}

/**
 * Real callsigns reconstructed from the replay date, in fixture order, for
 * every rotation that touched this airport. IGO6021-style; display inserts
 * the dash.
 */
export function observedCallsignsFor(icao: string): string[] {
  const rotations = (observedRotationsFixture as { rotations?: ObservedRotation[] }).rotations ?? [];
  const callsigns: string[] = [];
  for (const rotation of rotations) {
    if (!rotation.route?.split("→").includes(icao.toUpperCase())) continue;
    for (const callsign of rotation.leg_callsigns ?? rotation.observed_callsigns ?? []) {
      if (callsign && !callsigns.includes(callsign)) callsigns.push(callsign);
    }
  }
  return callsigns;
}

function displayFormat(callsign: string): string {
  const match = callsign.match(/^([A-Z]{3})(\d.+)$/);
  return match ? `${match[1]}-${match[2]}` : callsign;
}

const INDIA = ["IGO", "AIC", "VTI", "SEJ", "AKJ"];
const US = ["JBU", "DAL", "AAL", "UAL", "SWA", "BAW", "VIR"];
const UK = ["BAW", "VIR", "RYR", "EZY"];
const CANADA = ["ACA", "WJA", "ROU"];
const AUSTRALIA = ["QFA", "JST", "VOZ"];
const CHINA = ["CCA", "CES", "CSN", "CSH"];
const JAPAN_KOREA = ["ANA", "JAL", "KAL", "AAR"];
const MIDDLE_EAST = ["UAE", "QTR", "ETD", "SVA"];
const SOUTHEAST_ASIA = ["SIA", "MAS", "TGW", "CPA"];
const EUROPE = ["DLH", "AFR", "KLM", "BAW", "SWR", "AZA"];
const SOUTH_AMERICA = ["TAM", "GLO", "AZU", "LAN"];
const AFRICA = ["ETH", "SAA", "KQA", "RAM"];
// wide international fallback for anywhere unpinned
const INTERNATIONAL = ["UAE", "DLH", "AFR", "BAW", "KLM", "SIA", "CPA", "QTR"];

function poolFor(icao: string): string[] {
  if (icao.startsWith("VI") || icao.startsWith("VO") || icao.startsWith("VA") || icao.startsWith("VE")) return INDIA;
  if (icao.startsWith("K")) return US;
  if (icao.startsWith("EG")) return UK;
  if (icao.startsWith("C")) return CANADA;
  if (icao.startsWith("Y")) return AUSTRALIA;
  if (icao.startsWith("Z")) return CHINA;
  if (icao.startsWith("RJ") || icao.startsWith("RK")) return JAPAN_KOREA;
  if (icao.startsWith("O")) return MIDDLE_EAST;
  if (icao.startsWith("W")) return SOUTHEAST_ASIA;
  if (icao.startsWith("SA") || icao.startsWith("SB") || icao.startsWith("SC") || icao.startsWith("SP") || icao.startsWith("SU")) return SOUTH_AMERICA;
  if (icao.startsWith("F") || icao.startsWith("G") || icao.startsWith("H")) return AFRICA;
  if (icao.startsWith("E") || icao.startsWith("L") || icao.startsWith("B") || icao.startsWith("U")) return EUROPE;
  return INTERNATIONAL;
}

/** small deterministic hash — stable across frames, browsers, reloads */
function hashKey(key: string): number {
  let hash = 2166136261;
  for (let index = 0; index < key.length; index += 1) {
    hash ^= key.charCodeAt(index);
    hash = Math.imul(hash, 16777619);
  }
  return hash >>> 0;
}

/**
 * The callsign for one ballet slot at one airport — e.g. IGO-214.
 * Real operator for the region, deterministic flight number. Movement truth
 * (DEP/ARR/GND) stays in the bracket's second line, so the theatre never
 * claims to be live traffic: the ops layer is labelled schematic throughout.
 */
export function opsCallsign(icao: string, slot: number): string {
  // the archive speaks first: slots cast the aircraft that genuinely operated
  // through this airport on the replay date before falling back to operators
  const observed = observedCallsignsFor(icao);
  if (slot < observed.length) return displayFormat(observed[slot]);
  const pool = poolFor(icao.toUpperCase());
  const hash = hashKey(`${icao.toUpperCase()}:${slot}`);
  const operator = pool[hash % pool.length];
  const flight = 100 + (hash % 8900);
  return `${operator}-${flight}`;
}
