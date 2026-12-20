import { useMemo, useState } from "react";
import { CURATED_FLIGHTS } from "../data/mockFixtures";
import type { AirportStatus, AppRoute, CascadeResponse } from "../types/cleartail";
import { ArrowRightIcon, FogCloudIcon, PlaneIcon, ShieldAlertIcon, ShieldCheckIcon, SunClearIcon } from "./Icons";
import { TailChainSvg } from "./TailChainSvg";

interface CascadeRadarTabProps {
  flight: string;
  onSelectFlight: (flight: string) => void;
  cascade: CascadeResponse;
  airports: AirportStatus[];
  loading: boolean;
  onOpenGateHold: () => void;
  onNavigate: (route: AppRoute) => void;
}

const CITY_BY_ICAO: Record<string, string> = {
  VIDP: "Delhi",
  VILK: "Lucknow",
  VIAR: "Amritsar",
  VIJP: "Jaipur",
  VEPT: "Patna",
  VABB: "Mumbai",
  VOHS: "Hyderabad",
  VOBL: "Bangalore",
  VOGO: "Goa",
  VOMM: "Chennai",
  VECC: "Kolkata",
};

function formatDelayFriendly(mins: number): string {
  if (mins <= 0) return "On Time";
  const h = Math.floor(mins / 60);
  const m = mins % 60;
  return h > 0 ? `${h} hr ${m} min late` : `${m} min late`;
}

function formatCompactDelay(mins: number): string {
  if (mins <= 0) return "ON TIME";
  const h = Math.floor(mins / 60);
  const m = mins % 60;
  return h > 0 ? `+${h}h ${m}m` : `+${m}m`;
}

function formatVisibility(rvrM: number): string {
  return rvrM >= 1000 ? `${(rvrM / 1000).toFixed(1)} km` : `${rvrM}m`;
}

export function CascadeRadarTab({
  flight,
  onSelectFlight,
  cascade,
  airports,
  loading,
  onOpenGateHold,
  onNavigate,
}: CascadeRadarTabProps) {
  const isHold = cascade.recommendation === "HOLD_AT_HOME";
  const hop1 = cascade.hops[0];
  const hop3 = cascade.hops[cascade.hops.length - 1];
  const foggyCount = airports.filter((a) => a.lvp_active).length;

  const sortedAirports = useMemo(() => {
    return [...airports].sort((a, b) => {
      if (a.lvp_active !== b.lvp_active) return a.lvp_active ? -1 : 1;
      return a.rvr_m - b.rvr_m;
    });
  }, [airports]);

  const [peekIcao, setPeekIcao] = useState<string | null>(null);
  const peekAirport = useMemo(() => {
    if (!peekIcao) return null;
    return airports.find((a) => a.icao === peekIcao) ?? null;
  }, [airports, peekIcao]);

  const provenanceLabel =
    cascade.provenance.weather === "LIVE_NOAA"
      ? "Live NOAA Weather"
      : cascade.provenance.weather === "MIXED_LIVE_AND_REPLAY"
        ? "Live + Replay"
        : cascade.mode === "clear_morning"
          ? "Replay: Clear Morning"
          : "Replay: Dec 18-19 Fog Day";

  const [lowMin, highMin] = cascade.projected_delay_range_min;

  return (
    <div className="page-stack">
      {/* Flight Selector Command Strip */}
      <div className="flight-picker-bar" role="region" aria-label="Tracked flights">
        <div className="flight-picker-intro">
          <PlaneIcon size={16} />
          <span>Tracked Routes</span>
        </div>
        <div className="flight-pill-row" role="radiogroup" aria-label="Choose a flight to inspect">
          {CURATED_FLIGHTS.map((opt) => {
            const active = opt.flight === flight;
            return (
              <button
                key={opt.flight}
                type="button"
                role="radio"
                aria-checked={active}
                className={`flight-pill-card ${active ? "active" : ""}`}
                onClick={() => onSelectFlight(opt.flight)}
              >
                <span className="flight-pill-code mono">{opt.flight}</span>
                <span className="flight-pill-route">{opt.route}</span>
                <span className="flight-pill-tail mono">{opt.tail_reg}</span>
              </button>
            );
          })}
        </div>
        <div className="flight-picker-status">
          <span className={`sync-chip ${loading ? "syncing" : ""}`}>
            {loading ? "Updating telemetry..." : provenanceLabel}
          </span>
        </div>
      </div>

      {/* Row 1: Editorial Verdict + Fuselage-Slate Split Departure Board */}
      <section className={`verdict-deck ${isHold ? "alert" : "clear"}`} aria-label="Flight delay verdict">
        <div className="verdict-copy-col">
          <div className="verdict-badges">
            <span className={`verdict-pill ${isHold ? "alert" : "clear"}`}>
              <span className="verdict-beacon" />
              {isHold ? "STAY AT HOME FOR NOW" : "ON TIME · LEAVE AS PLANNED"}
            </span>
            <span className="tag subtle">{provenanceLabel}</span>
            <span className="tag subtle mono">{cascade.provenance.rotation.replace(/_/g, " ")}</span>
          </div>

          <h2 className="verdict-title">
            {isHold
              ? `${cascade.flight} is heading for a ${formatDelayFriendly(cascade.projected_delay_min)}`
              : `${cascade.flight} is clear to depart on schedule`}
          </h2>

          <p className="verdict-copy">
            {isHold
              ? `Your local departure screen still reads "On Time", but aircraft ${cascade.tail_reg} is currently held in ${hop1?.rvr_m ?? 150}m fog at ${hop1?.city ?? "Delhi IGI"}. Visibility is expected to lift around ${cascade.fog_lift_eta_ist ?? "11:30 IST"}.`
              : `Every upstream stop on ${cascade.tail_reg}'s rotation has healthy runway visibility, so your ${hop3?.scheduled_ist ?? "11:00"} IST departure is unaffected by winter fog.`}
          </p>

          <div className="action-bar verdict-actions">
            <button
              type="button"
              className="btn-primary"
              onClick={onOpenGateHold}
              disabled={loading}
            >
              <span>Start Flight Watch</span>
              <ArrowRightIcon size={16} />
            </button>
            <button
              type="button"
              className="btn-secondary"
              onClick={() => onNavigate("/copilot")}
            >
              Ask Travel Helper (EN / हिन्दी)
            </button>
          </div>
        </div>

        {/* Contrast Departure Board Instrument */}
        <div className="split-board" aria-label="Airline departure board compared with ClearTail forecast">
          <div className="split-board-top">
            <span className="mono">{cascade.flight}</span>
            <span className="mono">{cascade.route}</span>
          </div>

          <div className="split-board-compare">
            <div className="board-cell">
              <span className="board-label">AIRPORT SCREEN</span>
              <strong className="board-val ok mono">
                {cascade.airline_board_status.replace(/_/g, " ")}
              </strong>
              <span className="board-sub mono">
                STD {hop3?.scheduled_ist ?? "11:00"} IST
              </span>
            </div>

            <div className="board-divider" aria-hidden="true">
              <span>VS</span>
            </div>

            <div className="board-cell">
              <span className="board-label">CLEARTAIL RADAR</span>
              <strong className={`board-val mono ${isHold ? "alert" : "ok"}`}>
                {formatCompactDelay(cascade.projected_delay_min)}
              </strong>
              <span className="board-sub mono">
                {highMin > 0 ? `Range ${lowMin}m-${highMin}m` : "Zero queue delay"}
              </span>
            </div>
          </div>

          <div className="split-board-foot">
            <div>
              <span className="board-foot-k">ORIGIN HUB</span>
              <span className="board-foot-v mono">
                {hop1?.airport} · {formatVisibility(hop1?.rvr_m ?? 150)}
              </span>
            </div>
            <div>
              <span className="board-foot-k">FOG LIFT ETA</span>
              <span className="board-foot-v mono">{cascade.fog_lift_eta_ist ?? "Clear Now"}</span>
            </div>
            <div>
              <span className="board-foot-k">ENGINE</span>
              <span className="board-foot-v mono">
                {cascade.assessment_source === "TIME_AWARE_QUEUE_MODEL" ? "FLUID QUEUE" : "TAIL DAG"}
              </span>
            </div>
          </div>
        </div>
      </section>

      {/* Row 2: Interactive 3-Hop Radar + Cedar-Guarded Backup Flights */}
      <div className="grid-12 grid-stretch">
        <div className="col-8">
          <TailChainSvg
            flight={cascade.flight}
            route={cascade.route}
            tailReg={cascade.tail_reg}
            hops={cascade.hops}
            projectedDelayMin={cascade.projected_delay_min}
          />
        </div>

        <div className="col-4">
          <aside className="panel-card full-height-card alternatives-panel" aria-label="Cedar-verified backup flights">
            <div className="panel-head-row">
              <div>
                <h3>Backup Flights</h3>
                <p className="muted-xs">Verified by AWS Cedar before you switch</p>
              </div>
              <button
                type="button"
                className="btn-link"
                onClick={() => onNavigate("/audit")}
              >
                Safety Log
              </button>
            </div>

            <div className="alts-stack">
              {cascade.alternatives.map((alt) => {
                const originCity = CITY_BY_ICAO[alt.upstream_origin] ?? alt.upstream_origin;
                const blocked = alt.cedar_decision === "DENY";
                return (
                  <article key={alt.flight} className={`boarding-alt ${blocked ? "deny" : "allow"}`}>
                    <div className="boarding-alt-head">
                      <div className="boarding-alt-flight">
                        <strong className="mono">{alt.flight}</strong>
                        <span className="muted-xs mono">{alt.departure_ist} IST</span>
                      </div>
                      <span className={`cedar-verdict-pill ${blocked ? "deny" : "allow"}`}>
                        {blocked ? <ShieldAlertIcon size={13} /> : <ShieldCheckIcon size={13} />}
                        <span>{blocked ? "Cedar Blocked" : "Safe to Book"}</span>
                      </span>
                    </div>

                    <div className="boarding-alt-metrics">
                      <div>
                        <span className="alt-k">Incoming Plane</span>
                        <strong className="alt-v">
                          {originCity} <span className="mono">({formatVisibility(alt.upstream_min_rvr_m)})</span>
                        </strong>
                      </div>
                      <div className="alt-fare">
                        <span className="alt-k">Fare Delta</span>
                        <strong className="alt-v mono">+₹{alt.fare_delta_inr.toLocaleString("en-IN")}</strong>
                      </div>
                    </div>

                    <p className="boarding-alt-reason">
                      {blocked
                        ? `Blocked: incoming jet originates in ${originCity} fog (${alt.upstream_min_rvr_m}m RVR < 550m).`
                        : `Cleared: coastal ${originCity} origin with clear visibility and zero LVP fog hops.`}
                    </p>

                    <div className="boarding-alt-foot">
                      <code className="cedar-policy-chip">{alt.cedar_policy_id}</code>
                      {!blocked && (
                        <button
                          type="button"
                          className="btn-inline-action"
                          onClick={onOpenGateHold}
                        >
                          Hold &amp; Switch
                          <ArrowRightIcon size={13} />
                        </button>
                      )}
                    </div>
                  </article>
                );
              })}
            </div>
          </aside>
        </div>
      </div>

      {/* Row 3: Interactive 11-Airport Visibility & Fog Belt Strip */}
      <section className="panel-card" aria-label="11 Indian airport visibility telemetry">
        <div className="panel-head-row" style={{ marginBottom: 16 }}>
          <div>
            <h3>India Winter Fog Belt · 11 Airports</h3>
            <p className="muted-sm">
              {foggyCount > 0
                ? `${foggyCount} hubs under low-visibility procedures (<550m RVR). Click any airport for live METAR telemetry.`
                : "All 11 monitored Indian airports are reporting clear visibility. Click any city to inspect METAR."}
            </p>
          </div>
          <button type="button" className="btn-secondary" onClick={() => onNavigate("/airports")}>
            <span>Full Weather Board</span>
            <ArrowRightIcon size={15} />
          </button>
        </div>

        <div className="rvr-airport-grid">
          {sortedAirports.map((ap) => {
            const isSelected = peekIcao === ap.icao;
            const fillPct = Math.min(100, Math.max(8, Math.round((ap.rvr_m / 3000) * 100)));
            return (
              <button
                key={ap.icao}
                type="button"
                className={`rvr-tile ${ap.lvp_active ? "fog" : "ok"} ${isSelected ? "selected" : ""}`}
                onClick={() => setPeekIcao((cur) => (cur === ap.icao ? null : ap.icao))}
                aria-expanded={isSelected}
              >
                <div className="rvr-tile-top">
                  <span className="rvr-tile-city">{ap.city}</span>
                  {ap.lvp_active ? (
                    <FogCloudIcon size={14} className="rvr-tile-icon fog" />
                  ) : (
                    <SunClearIcon size={14} className="rvr-tile-icon ok" />
                  )}
                </div>
                <div className="rvr-tile-bottom">
                  <span className="mono rvr-tile-icao">{ap.icao}</span>
                  <strong className="mono rvr-tile-val">{formatVisibility(ap.rvr_m)}</strong>
                </div>
                <div className="rvr-tile-bar" aria-hidden="true">
                  <span style={{ width: `${fillPct}%` }} />
                </div>
              </button>
            );
          })}
        </div>

        {peekAirport && (
          <div className="airport-peek-bar">
            <div className="airport-peek-head">
              <div>
                <strong>{peekAirport.city}</strong>{" "}
                <span className="mono muted-xs">
                  {peekAirport.icao} · {peekAirport.region}
                </span>
              </div>
              <div className="airport-peek-stats mono">
                <span>RVR {formatVisibility(peekAirport.rvr_m)}</span>
                <span>
                  Temp {peekAirport.temp_c}°C / Dew {peekAirport.dewpoint_c}°C
                </span>
                <span>Lift {peekAirport.fog_lift_ist ?? "Clear"}</span>
                <span className="tag subtle">{peekAirport.source}</span>
              </div>
            </div>
            <div className="airport-peek-metar">
              <code className="metar-inline">{peekAirport.raw_metar}</code>
              <button
                type="button"
                className="btn-link"
                onClick={() => onNavigate("/airports")}
              >
                Open City Weather
              </button>
            </div>
          </div>
        )}
      </section>
    </div>
  );
}
