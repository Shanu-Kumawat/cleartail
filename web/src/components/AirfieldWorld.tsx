import { Suspense, lazy, useCallback, useMemo, useState } from "react";
import { FlightSearch } from "./FlightSearch";
import { CURATED_FLIGHTS } from "../data/mockFixtures";
import { airportPointFor, worldAirportFor } from "../globe/airportGeo";
import { adjacentAirportIcao } from "../globe/airportSelection";
import { buildFlightStripModel } from "../globe/flightStripModel";
import type { AirportStatus, AppRoute, CascadeResponse } from "../types/cleartail";

const MiniatureGlobe = lazy(() => import("../globe/MiniatureGlobe"));

interface AirfieldWorldProps {
  flight: string;
  onSelectFlight: (flight: string) => void;
  cascade: CascadeResponse;
  airports: AirportStatus[];
  loading: boolean;
  onOpenGateHold: () => void;
  onNavigate: (route: AppRoute) => void;
  selectedIcao: string;
  onSelectAirportIcao: (icao: string) => void;
}

function modeLabel(cascade: CascadeResponse): string {
  if (cascade.mode === "delhi_meltdown") return "fog-day archive replay";
  if (cascade.mode === "clear_morning") return "clear-morning archive replay";
  return "live weather mode";
}

export function AirfieldWorld({
  flight,
  onSelectFlight,
  cascade,
  airports,
  loading,
  onOpenGateHold,
  onNavigate,
  selectedIcao,
  onSelectAirportIcao,
}: AirfieldWorldProps) {
  const strip = useMemo(() => buildFlightStripModel(cascade), [cascade]);
  const setSelectedIcao = onSelectAirportIcao;
  const [weatherToggles, setWeatherToggles] = useState({ wind: true, rain: false, cloud: false });
  const [opsAirport, setOpsAirport] = useState<string | null>(null);
  const [trackingActive, setTrackingActive] = useState(false);
  const handleTrackingChange = useCallback((active: boolean) => setTrackingActive(active), []);
  const handleHoverAirport = useCallback((icao: string | null) => {
    if (icao) setSelectedIcao(icao);
  }, []);
  const orderedIcaos = useMemo(() => airports.map((airport) => airport.icao), [airports]);
  const evidenceAirport =
    airports.find((airport) => airport.icao === selectedIcao) ??
    airports.find((airport) => airport.icao === cascade.hops[0]?.airport) ??
    airports[0];
  // a theater airport outside the evidence set still opens a readout — sparse,
  // honest, geographic only — and its tower view works like any other
  const selectedIsEvidence = airports.some((airport) => airport.icao === selectedIcao);
  const selectedAirport = evidenceAirport;
  const selectedWorldOnly = !selectedIsEvidence && selectedIcao && airportPointFor(selectedIcao);
  const cityFor = (icao: string): string =>
    cascade.hops.find((hop) => hop.airport === icao)?.city?.toLowerCase() ??
    airports.find((airport) => airport.icao === icao)?.city?.toLowerCase() ??
    icao.toLowerCase();
  const foggedIcaos = new Set(airports.filter((airport) => airport.lvp_active).map((airport) => airport.icao));
  const primaryHop = cascade.hops.find((hop) => hop.airport === strip.primaryAirport) ?? cascade.hops[0];
  const capacityPhrase =
    primaryHop?.effective_capacity_per_hr != null && primaryHop?.demand_per_hr != null
      ? `landing ${Math.round(primaryHop.effective_capacity_per_hr)}/hr against ${Math.round(primaryHop.demand_per_hr)}/hr demanding in`
      : "down to a crawl";

  return (
    <section className={`airfield-world${opsAirport || trackingActive ? " immersive" : ""}`} aria-label="Miniature airfield planet">
      <Suspense
        fallback={
          <div className="globe-loading" role="status">
            <span />
            loading miniature planet
          </div>
        }
      >
        <MiniatureGlobe
          airports={airports}
          cascade={cascade}
          onSelectAirport={setSelectedIcao}
          weatherToggles={weatherToggles}
          opsAirport={opsAirport}
          onOpsClose={() => setOpsAirport(null)}
          onTrackingChange={handleTrackingChange}
          onHoverAirport={handleHoverAirport}
        />
      </Suspense>

      <div className="weather-toggles" role="group" aria-label="Weather layer toggles">
        {(["wind", "rain", "cloud"] as const).map((layer) => (
          <button
            key={layer}
            type="button"
            className={weatherToggles[layer] ? "active" : ""}
            aria-pressed={weatherToggles[layer]}
            onClick={() => setWeatherToggles((current) => ({ ...current, [layer]: !current[layer] }))}
          >
            {layer}
          </button>
        ))}
      </div>

      <aside className="flight-strip" aria-label={`${strip.flight} operational strip`}>
        <div className="strip-meta">
          <span>{modeLabel(cascade)}</span>
          <span>{loading ? "refreshing" : strip.assessmentText}</span>
        </div>

        <FlightSearch options={CURATED_FLIGHTS} currentFlight={flight} onSelectFlight={onSelectFlight} />

        <div className="strip-flight-line">
          <h1>{strip.flight}</h1>
          <p>{strip.route}{strip.tailReg && strip.tailReg !== cascade.flight ? ` · tail ${strip.tailReg}` : ""}</p>
        </div>

        <div className="strip-outcome">
          <div className="strip-delay" aria-label={`Projected delay ${strip.delayText}`}>
            <strong>{strip.delayValue}<small>{strip.delayUnit}</small></strong>
            <span>projected delay · {strip.rangeText} range</span>
          </div>
          <div className="strip-verdict">
            <span className={`verdict-light ${cascade.recommendation === "HOLD_AT_HOME" ? "hold" : "go"}`} aria-hidden="true" />
            <strong>{strip.recommendationText}</strong>
            <span>{strip.fogLiftText}</span>
          </div>
        </div>

        <div className="strip-why">
          <p className="strip-explainer">
            your aircraft is working its way toward you through {cityFor(strip.primaryAirport)} ({capacityPhrase}).
            every hour it loses there lands on your departure.
          </p>
          <div className="strip-rotation" aria-label="Upstream aircraft rotation">
            {cascade.hops.map((hop, hopIndex) => (
              <div className={`rotation-row${foggedIcaos.has(hop.airport) ? " fogged" : ""}`} key={`${hop.hop}-${hop.airport}`}>
                <span>{hop.scheduled_ist}</span>
                <strong>{cityFor(hop.airport)}</strong>
                {cascade.leg_callsigns?.[hopIndex] ? <em className="rotation-callsign">{cascade.leg_callsigns[hopIndex]}</em> : null}
                {foggedIcaos.has(hop.airport) ? <i className="rotation-fog" title="fogged">fog</i> : null}
                <span>{hop.propagated_delay_min > 0 ? `+${hop.propagated_delay_min} min` : "on time"}</span>
              </div>
            ))}
          </div>
        </div>

        {cascade.alternatives.length > 0 && (
          <div className="strip-cedar" aria-label="Cedar verified backup flights">
            <div className="strip-cedar-head">
              <span>cedar backup check</span>
              <button type="button" className="strip-cedar-link" onClick={() => onNavigate("/audit")}>
                audit log
              </button>
            </div>
            <div className="strip-cedar-list">
              {cascade.alternatives.map((alt) => (
                <div key={alt.flight} className={`strip-cedar-row ${alt.cedar_decision === "ALLOW" ? "allow" : "deny"}`}>
                  <strong>{alt.flight}</strong>
                  <span>{alt.upstream_origin} · ₹{alt.fare_delta_inr}</span>
                  <em>{alt.cedar_decision}</em>
                </div>
              ))}
            </div>
          </div>
        )}

        <div className="strip-actions">
          <button type="button" className="primary-action" onClick={onOpenGateHold} disabled={loading}>
            start hold-at-home watch
          </button>
          <button type="button" className="quiet-action" onClick={() => onNavigate("/copilot")}>
            compare alternatives
          </button>
        </div>

      </aside>

      {selectedWorldOnly && (
        <aside className="airport-readout" aria-label={`${selectedIcao} airport geographic entry`}>
          <div>
            <span className="readout-code">{selectedIcao}</span>
            <strong>{worldAirportFor(selectedIcao)?.name?.replace(/ international airport$/i, "").toLowerCase() ?? "theater airport"}</strong>
          </div>
          <dl>
            <div>
              <dt>position</dt>
              <dd>
                {airportPointFor(selectedIcao)!.lat.toFixed(2)}°, {airportPointFor(selectedIcao)!.lon.toFixed(2)}°
              </dd>
            </div>
            <div>
              <dt>state</dt>
              <dd>geographic only</dd>
            </div>
          </dl>
          <p className="readout-honesty">no operational state known for this field: positions and runway geometry are real, everything else is theater</p>
          <div className="readout-ops">
            {opsAirport === selectedIcao ? (
              <>
                <span className="ops-label">SCHEMATIC_OPS_MODEL · not observed movement</span>
                <button type="button" onClick={() => setOpsAirport(null)}>exit tower</button>
              </>
            ) : (
              <button type="button" onClick={() => setOpsAirport(selectedIcao)}>
                watch
              </button>
            )}
          </div>
        </aside>
      )}

      {!selectedWorldOnly && selectedAirport && (
        <aside className="airport-readout" aria-label={`${selectedAirport.city} airport conditions`}>
          <div>
            <span className="readout-code">{selectedAirport.icao}</span>
            <strong>{selectedAirport.city}</strong>
            <span className="readout-nav" role="group" aria-label="Keyboard airport selector">
              <button
                type="button"
                onClick={() => setSelectedIcao(adjacentAirportIcao(orderedIcaos, selectedIcao, -1) ?? selectedIcao)}
              >
                prev
              </button>
              <button
                type="button"
                onClick={() => setSelectedIcao(adjacentAirportIcao(orderedIcaos, selectedIcao, 1) ?? selectedIcao)}
              >
                next
              </button>
            </span>
          </div>
          <dl>
            <div>
              <dt>visibility</dt>
              <dd>{selectedAirport.visibility_m} m</dd>
            </div>
            <div>
              <dt>state</dt>
              <dd>{selectedAirport.lvp_active ? "LVP fog" : "clear"}</dd>
            </div>
            <div>
              <dt>metar age</dt>
              <dd>{selectedAirport.metar_age_min} min</dd>
            </div>
          </dl>
          <p>{selectedAirport.raw_metar}</p>
          <div className="readout-ops">
            {opsAirport === selectedAirport.icao ? (
              <>
                <span className="ops-label">SCHEMATIC_OPS_MODEL · not observed movement</span>
                <button type="button" onClick={() => setOpsAirport(null)}>exit tower</button>
              </>
            ) : (
              <button type="button" onClick={() => setOpsAirport(selectedAirport.icao)}>
                watch
              </button>
            )}
          </div>
        </aside>
      )}

      {(opsAirport || trackingActive) && (
        <div className="immersive-hint" aria-hidden="true">
          {trackingActive
            ? "drag to scan the sky · scroll to zoom · esc to release aircraft"
            : "drag to look around · scroll to zoom · click an aircraft to enter cockpit · esc to exit tower"}
        </div>
      )}

      <footer className="provenance-strip" aria-label="Data provenance">
        <span>
          {cascade.mode === "live" ? "live weather" : "archived weather replay"} ·{" "}
          {cascade.observed_not_scheduled ? "observed ads-b tail" : "modeled rotations"} · schematic traffic
        </span>
      </footer>
    </section>
  );
}
