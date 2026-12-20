/**
 * flightSearch.ts — pure matching for the flight input. The input is the
 * product's front door: a judge types what they remember — a flight number
 * with or without the dash, a city, a tail — and the matching rotation
 * surfaces. Matching is deliberately forgiving: dashes, spaces, and case are
 * noise, not meaning.
 */

export interface SearchableFlight {
  flight: string;
  route: string;
  tail_reg: string;
  cities: string[];
}

export function normalizeFlightQuery(raw: string): string {
  return raw.toLowerCase().replace(/[\s\-]+/g, "");
}

export function matchFlights<T extends SearchableFlight>(query: string, options: T[]): T[] {
  const needle = normalizeFlightQuery(query);
  if (!needle) return options;
  return options.filter((option) => {
    const haystack = [
      option.flight,
      option.route,
      option.tail_reg,
      ...option.cities,
    ]
      .map((field) => normalizeFlightQuery(field ?? ""))
      .join("|");
    return haystack.includes(needle);
  });
}
