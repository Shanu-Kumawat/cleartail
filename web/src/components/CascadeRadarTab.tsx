import { CURATED_FLIGHTS } from "../data/mockFixtures";
import type { AirportStatus, AppRoute, CascadeResponse } from "../types/cleartail";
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
  const foggyCount = airports.filter((a) => a.lvp_active).length;

  return (
    <div className="page-stack">
      {/* Row 1: Plain-English Flight Verdict */}
      <div className={`verdict-hero ${isHold ? "alert" : "clear"}`}>
        <div className="verdict-main">
          <div className="verdict-badges">
            <span className={`verdict-pill ${isHold ? "alert" : "clear"}`}>
              {isHold ? "STAY AT HOME FOR NOW" : "ON TIME · LEAVE AS PLANNED"}
            </span>
            <span className="tag subtle">
              {cascade.provenance.weather === "LIVE_NOAA"
                ? "Live Weather"
                : cascade.provenance.weather === "MIXED_LIVE_AND_REPLAY"
                  ? "Mixed Live + Replay"
                  : cascade.mode === "clear_morning"
                    ? "Replay: Clear Morning"
                    : "Replay: Fog Day"}
            </span>
          </div>

          <h2 className="verdict-title">
            {isHold
              ? `Your flight ${cascade.flight} will likely be ${formatDelayFriendly(cascade.projected_delay_min)}`
              : `Your flight ${cascade.flight} is expected to leave on time`}
          </h2>

          <p className="verdict-copy">
            {isHold
              ? `The airport screen still says "On Time", but the plane for your trip is stuck in heavy morning fog in ${hop1?.city}. Fog should start clearing around ${cascade.fog_lift_eta_ist ?? "11:30 IST"}.`
              : `We checked every stop your airplane makes before your flight. Weather is clear everywhere, so you can head to the airport normally.`}
          </p>
        </div>

        <div className="verdict-controls">
          <label className="field">
            <span>Choose a Flight</span>
            <select value={flight} onChange={(e) => onSelectFlight(e.target.value)}>
              {CURATED_FLIGHTS.map((opt) => (
                <option key={opt.flight} value={opt.flight}>
                  {opt.label}
                </option>
              ))}
            </select>
          </label>

          <div className="action-bar">
            <button
              type="button"
              className="btn-primary"
              onClick={onOpenGateHold}
              disabled={loading}
            >
              Send Me Delay Alerts →
            </button>
            <button
              type="button"
              className="btn-secondary"
              onClick={() => onNavigate("/copilot")}
            >
              See Other Flights
            </button>
          </div>
        </div>
      </div>

      {/* Row 2: Plane Journey + Safe Backup Flights */}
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
          <div className="panel-card full-height-card">
            <div className="panel-head-row">
              <h3>Other Flight Options</h3>
              <button
                type="button"
                className="btn-link"
                onClick={() => onNavigate("/copilot")}
              >
                Ask Helper →
              </button>
            </div>
            <p className="muted-sm" style={{ marginTop: 4 }}>
              We check if a backup flight&apos;s plane is also coming from a foggy city.
            </p>
            <div className="alts" style={{ marginTop: 14 }}>
              {cascade.alternatives.map((alt) => {
                const originCity = CITY_BY_ICAO[alt.upstream_origin] ?? alt.upstream_origin;
                const blocked = alt.cedar_decision === "DENY";
                return (
                  <div key={alt.flight} className={`alt-card ${blocked ? "deny" : "allow"}`}>
                    <div className="hop-head">
                      <strong>
                        {alt.flight} · {alt.departure_ist}
                      </strong>
                      <span className={`status-pill ${blocked ? "deny" : "allow"}`}>
                        {blocked ? "Avoid (Fog)" : "Safe to Book"}
                      </span>
                    </div>
                    <div className="hop-meta">
                      Plane coming from <b>{originCity}</b> · Extra cost: ₹{alt.fare_delta_inr}
                    </div>
                    <div className="muted-sm">
                      {blocked
                        ? `Likely delayed too: ${originCity} currently has heavy fog.`
                        : `Good choice: ${originCity} has clear skies and no fog delays.`}
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        </div>
      </div>

      {/* Row 3: City Weather Overview */}
      <div className="panel-card">
        <div className="panel-head-row" style={{ marginBottom: 14 }}>
          <div>
            <h3>Weather Across 11 Major Indian Airports</h3>
            <p className="muted-sm">
              {foggyCount > 0
                ? `${foggyCount} cities currently have heavy winter fog.`
                : "All 11 major cities currently have clear skies."}
            </p>
          </div>
          <button type="button" className="btn-secondary" onClick={() => onNavigate("/airports")}>
            See All City Details →
          </button>
        </div>

        <div className="full-fog-strip">
          {airports.map((ap) => (
            <button
              key={ap.icao}
              type="button"
              className={`mini-fog-chip ${ap.lvp_active ? "fog" : "ok"}`}
              onClick={() => onNavigate("/airports")}
            >
              <span>{ap.city}</span>
              <strong>{ap.lvp_active ? "Foggy" : "Clear"}</strong>
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}
