import { Suspense, lazy, useCallback, useMemo, useState } from "react";
import { CURATED_FLIGHTS } from "../data/mockFixtures";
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
}: AirfieldWorldProps) {
  const strip = useMemo(() => buildFlightStripModel(cascade), [cascade]);
  const [selectedIcao, setSelectedIcao] = useState(cascade.hops[0]?.airport ?? "VIDP");
  const [weatherToggles, setWeatherToggles] = useState({ wind: true, rain: true, cloud: true, humidity: false });
  const [opsAirport, setOpsAirport] = useState<string | null>(null);
  const [trackingActive, setTrackingActive] = useState(false);
  const handleTrackingChange = useCallback((active: boolean) => setTrackingActive(active), []);
  const handleHoverAirport = useCallback((icao: string | null) => {
    if (icao) setSelectedIcao(icao);
  }, []);
  const orderedIcaos = useMemo(() => airports.map((airport) => airport.icao), [airports]);
  const selectedAirport =
    airports.find((airport) => airport.icao === selectedIcao) ??
    airports.find((airport) => airport.icao === cascade.hops[0]?.airport) ??
    airports[0];
  const weatherProvenance =
    weatherToggles.wind || weatherToggles.rain || weatherToggles.cloud || weatherToggles.humidity
      ? cascade.mode === "live"
        ? "weather layers LIVE_OPENMETEO"
        : "weather layers ERA5_OPENMETEO_ARCHIVE"
      : null;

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
        {(["wind", "rain", "cloud", "humidity"] as const).map((layer) => (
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

        <div className="strip-flight-line">
          <h1>{strip.flight}</h1>
          <p>{strip.route}{strip.tailReg && strip.tailReg !== cascade.flight ? ` · tail ${strip.tailReg}` : ""}</p>
        </div>

        <div className="strip-delay" aria-label={`Projected delay ${strip.delayText}`}>
          <strong>{strip.delayValue}<small>{strip.delayUnit}</small></strong>
          <span>{strip.rangeText} uncertainty</span>
        </div>

        <div className="strip-verdict">
          <span className={`verdict-light ${cascade.recommendation === "HOLD_AT_HOME" ? "hold" : "go"}`} aria-hidden="true" />
          <strong>{strip.recommendationText}</strong>
          <span>{strip.fogLiftText}</span>
        </div>

        <div className="strip-physics">
          <span>{strip.primaryAirport} queue</span>
          <strong>{strip.queueText}</strong>
        </div>

        <div className="strip-rotation" aria-label="Upstream aircraft rotation">
          {cascade.hops.map((hop, hopIndex) => (
            <div className="rotation-row" key={`${hop.hop}-${hop.airport}`}>
              <span>{hop.scheduled_ist}</span>
              <strong>{hop.airport}</strong>
              {cascade.leg_callsigns?.[hopIndex] ? <em className="rotation-callsign">{cascade.leg_callsigns[hopIndex]}</em> : null}
              <span>{hop.propagated_delay_min > 0 ? `+${hop.propagated_delay_min} min` : "on time"}</span>
            </div>
          ))}
        </div>

        <div className="flight-picker" role="group" aria-label="Choose curated flight">
          {CURATED_FLIGHTS.map((option) => (
            <button
              key={option.flight}
              type="button"
              className={option.flight === flight ? "active" : ""}
              aria-pressed={option.flight === flight}
              onClick={() => onSelectFlight(option.flight)}
            >
              {option.flight}
            </button>
          ))}
        </div>

        <div className="strip-actions">
          <button type="button" className="primary-action" onClick={onOpenGateHold} disabled={loading}>
            start hold-at-home watch
          </button>
          <button type="button" className="quiet-action" onClick={() => onNavigate("/copilot")}>
            compare alternatives
          </button>
        </div>
      </aside>

      {selectedAirport && (
        <aside className="airport-readout" aria-label={`${selectedAirport.city} airport conditions`}>
          <div>
            <span className="readout-code">{selectedAirport.icao}</span>
            <strong>{selectedAirport.city}</strong>
            <span className="readout-nav" role="group" aria-label="Keyboard airport selector">
              <button
                type="button"
                onClick={() => setSelectedIcao((current) => adjacentAirportIcao(orderedIcaos, current, -1) ?? current)}
              >
                prev
              </button>
              <button
                type="button"
                onClick={() => setSelectedIcao((current) => adjacentAirportIcao(orderedIcaos, current, 1) ?? current)}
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
                <button type="button" onClick={() => setOpsAirport(null)}>close ops</button>
              </>
            ) : (
              <button type="button" onClick={() => setOpsAirport(selectedAirport.icao)}>
                ops view
              </button>
            )}
          </div>
        </aside>
      )}

      {(opsAirport || trackingActive) && (
        <div className="immersive-hint" aria-hidden="true">
          {trackingActive ? "esc · release aircraft" : "drag · look around — click an aircraft to enter cockpit — esc · exit tower"}
        </div>
      )}

      <footer className="provenance-strip" aria-label="Data provenance">
        <span>{strip.provenanceText}</span>
        <span>schematic traffic + context airports · geographic only</span>
        {weatherProvenance && <span>{weatherProvenance}</span>}
        <span>{cascade.data_source_label ?? "live api response"}</span>
      </footer>
    </section>
  );
}
