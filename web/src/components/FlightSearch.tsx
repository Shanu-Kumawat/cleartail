import { useMemo, useRef, useState } from "react";
import observedRotationsFixture from "../../../contracts/fixtures/observed_rotations.json";
import { matchFlights } from "../globe/flightSearch";
import type { FlightOption } from "../data/mockFixtures";

interface FlightSearchProps {
  options: FlightOption[];
  currentFlight: string;
  onSelectFlight: (flight: string) => void;
}

const OBSERVED_FLIGHTS = new Set(
  (observedRotationsFixture.rotations as Array<{ flight: string }>).map((rotation) => rotation.flight)
);

function describeOption(option: FlightOption): string {
  // the label carries the passenger-facing route ("Bangalore to Goa (11:00 AM)")
  // — the hop chain is the aircraft's upstream day, which would mislead someone
  // scanning for their own flight
  const withoutFlight = option.label.replace(/^\S+\s·\s*/, "");
  return withoutFlight.toLowerCase();
}

export function FlightSearch({ options, currentFlight, onSelectFlight }: FlightSearchProps) {
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const [highlight, setHighlight] = useState(0);
  const blurTimeout = useRef(0);

  const searchable = useMemo(
    () =>
      options.map((option) => ({
        ...option,
        cities: option.hops.map((hop) => hop.city),
      })),
    [options]
  );
  const matches = useMemo(() => matchFlights(query, searchable), [query, searchable]);

  const choose = (flight: string) => {
    onSelectFlight(flight);
    setQuery("");
    setOpen(false);
  };

  return (
    <div className="flight-search">
      <input
        type="text"
        role="combobox"
        aria-expanded={open}
        aria-controls="flight-search-results"
        aria-activedescendant={open && matches[highlight] ? `flight-option-${matches[highlight].flight}` : undefined}
        aria-label="Enter your flight"
        placeholder="enter your flight or city (e.g. 6E-214, bangalore)"
        value={query}
        onChange={(event) => {
          setQuery(event.target.value);
          setHighlight(0);
          setOpen(true);
        }}
        onFocus={() => setOpen(true)}
        onBlur={() => {
          blurTimeout.current = window.setTimeout(() => setOpen(false), 120);
        }}
        onKeyDown={(event) => {
          if (event.key === "ArrowDown" || event.key === "ArrowUp") {
            event.preventDefault();
            if (!open) {
              setOpen(true);
              return;
            }
            const delta = event.key === "ArrowDown" ? 1 : -1;
            setHighlight((current) => Math.min(matches.length - 1, Math.max(0, current + delta)));
          } else if (event.key === "Enter") {
            if (open && matches[highlight]) {
              event.preventDefault();
              choose(matches[highlight].flight);
            }
          } else if (event.key === "Escape") {
            setOpen(false);
          }
        }}
      />
      {open && (
        <ul className="flight-search-results" id="flight-search-results" role="listbox">
          {matches.map((option, index) => (
            <li key={option.flight}>
              <button
                type="button"
                role="option"
                id={`flight-option-${option.flight}`}
                aria-selected={option.flight === currentFlight}
                className={index === highlight ? "highlighted" : ""}
                onMouseDown={(event) => {
                  // mousedown precedes blur — selecting must win over the input closing
                  event.preventDefault();
                  window.clearTimeout(blurTimeout.current);
                  choose(option.flight);
                }}
                onMouseEnter={() => setHighlight(index)}
              >
                <strong>{option.flight}</strong>
                <span>{describeOption(option)}</span>
                <em>{OBSERVED_FLIGHTS.has(option.flight) ? "observed tail" : "schedule model"}</em>
              </button>
            </li>
          ))}
          {matches.length === 0 && (
            <li className="flight-search-empty">
              no modeled rotation for “{query.trim()}”: cleartail reconstructs {options.length} aircraft
              days in this demo; try a flight number or city above
            </li>
          )}
        </ul>
      )}
    </div>
  );
}
