import { useEffect, useState } from "react";
import type { CascadeHop } from "../types/cleartail";

interface TailChainSvgProps {
  flight: string;
  route: string;
  tailReg: string;
  hops: CascadeHop[];
  projectedDelayMin: number;
}

const AIRPORT_CITY_NAMES: Record<string, string> = {
  GOI: "Goa",
  VOGO: "Goa",
  PNQ: "Pune",
  VAPO: "Pune",
  BLR: "Bangalore",
  VOBL: "Bangalore",
  DEL: "Delhi IGI",
  VIDP: "Delhi IGI",
  HYD: "Hyderabad",
  VOHS: "Hyderabad",
  BOM: "Mumbai",
  VABB: "Mumbai",
  LKO: "Lucknow",
  VILK: "Lucknow",
  MAA: "Chennai",
  VOMM: "Chennai",
  CCU: "Kolkata",
  VECC: "Kolkata",
  ATQ: "Amritsar",
  VIAR: "Amritsar",
  JAI: "Jaipur",
  VIJP: "Jaipur",
  PAT: "Patna",
  VEPT: "Patna",
};

const ICAO_TO_IATA: Record<string, string> = {
  VIDP: "DEL",
  VILK: "LKO",
  VIAR: "ATQ",
  VIJP: "JAI",
  VEPT: "PAT",
  VABB: "BOM",
  VOHS: "HYD",
  VOBL: "BLR",
  VOGO: "GOI",
  VOMM: "MAA",
  VECC: "CCU",
};

function formatDuration(mins: number): string {
  if (mins <= 0) return "On Time";
  const h = Math.floor(mins / 60);
  const m = mins % 60;
  return h > 0 ? `+${h}h ${m}m` : `+${m}m`;
}

function formatTime12h(hhmm: string): string {
  const [hStr, mStr] = hhmm.split(":");
  const h = Number(hStr);
  if (Number.isNaN(h)) return hhmm;
  const suffix = h >= 12 ? "PM" : "AM";
  const h12 = h % 12 || 12;
  return `${h12}:${mStr} ${suffix}`;
}

function formatVisibility(rvrM: number): string {
  if (rvrM >= 1000) return `${(rvrM / 1000).toFixed(1)} km`;
  return `${rvrM} m`;
}

function rvrPercent(rvrM: number): number {
  const clamped = Math.max(50, Math.min(rvrM, 3000));
  return Math.round((clamped / 3000) * 100);
}

export function TailChainSvg({
  flight,
  route,
  tailReg,
  hops,
  projectedDelayMin,
}: TailChainSvgProps) {
  const [selectedHop, setSelectedHop] = useState<number>(1);

  useEffect(() => {
    const firstFog = hops.find((h) => h.lvp_active);
    setSelectedHop(firstFog ? firstFog.hop : 1);
  }, [flight, hops]);

  const destinationCode = route.split("->").pop()?.trim() || "GOI";
  const destinationName = AIRPORT_CITY_NAMES[destinationCode] ?? destinationCode;
  const activeHop = hops.find((h) => h.hop === selectedHop) ?? hops[0];

  const nodeX = [118, 366, 614];
  const nodeY = 148;
  const destX = 838;
  const destY = 148;

  const activeLegIdx = Math.min(
    Math.max(0, hops.findIndex((h) => h.hop === selectedHop)),
    Math.max(0, hops.length - 1)
  );

  const legPaths = hops.map((_, idx) => {
    const x1 = nodeX[idx];
    const x2 = idx < hops.length - 1 ? nodeX[idx + 1] : destX;
    const midX = (x1 + x2) / 2;
    const apexY = idx % 2 === 0 ? 52 : 66;
    return {
      x1,
      x2,
      midX,
      apexY,
      d: `M ${x1} ${nodeY} Q ${midX} ${apexY} ${x2} ${destY}`,
      pillY: apexY + 18,
    };
  });

  return (
    <section className="panel-card radar-instrument-card full-height-card" aria-label="Aircraft rotation cascade radar">
      <div className="panel-head-row radar-head">
        <div>
          <h3>Aircraft Rotation Path</h3>
          <p className="muted-sm">
            Same physical airframe across 3 consecutive legs. Select any stop to inspect runway queue &amp; visibility.
          </p>
        </div>
        <div className="radar-chip-row">
          <span className="mono-badge dark">{flight}</span>
          <span className="mono-badge light">TAIL {tailReg}</span>
        </div>
      </div>

      <div className="radar-viewport">
        <div className="radar-viewport-meta">
          <span className="radar-meta-pill">
            <span className="radar-meta-dot" />
            3-HOP ROTATION LINEAGE
          </span>
          <span className="mono radar-meta-route">{route}</span>
        </div>

        <div className="svg-scroll">
          <svg
            viewBox="0 0 940 248"
            className="tail-svg"
            role="img"
            aria-label={`Route of aircraft ${tailReg} for flight ${flight}`}
          >
            <defs>
              <radialGradient id="ct-fog-bloom" cx="50%" cy="50%" r="50%">
                <stop offset="0%" stopColor="#ef4444" stopOpacity="0.48" />
                <stop offset="48%" stopColor="#ef4444" stopOpacity="0.16" />
                <stop offset="100%" stopColor="#ef4444" stopOpacity="0" />
              </radialGradient>
              <radialGradient id="ct-clear-bloom" cx="50%" cy="50%" r="50%">
                <stop offset="0%" stopColor="#10b981" stopOpacity="0.34" />
                <stop offset="100%" stopColor="#10b981" stopOpacity="0" />
              </radialGradient>
              <radialGradient id="ct-amber-bloom" cx="50%" cy="50%" r="50%">
                <stop offset="0%" stopColor="#f59e0b" stopOpacity="0.34" />
                <stop offset="100%" stopColor="#f59e0b" stopOpacity="0" />
              </radialGradient>
              <linearGradient id="ct-horizon" x1="0%" y1="0%" x2="100%" y2="0%">
                <stop offset="0%" stopColor="#94a3b8" stopOpacity="0.06" />
                <stop offset="50%" stopColor="#94a3b8" stopOpacity="0.24" />
                <stop offset="100%" stopColor="#94a3b8" stopOpacity="0.06" />
              </linearGradient>
            </defs>

            {/* Subtle radar horizon & elevation guide lines */}
            <line x1="48" y1={nodeY} x2="892" y2={nodeY} stroke="url(#ct-horizon)" strokeWidth="1" />
            <line x1="48" y1="88" x2="892" y2="88" stroke="#94a3b8" strokeOpacity="0.08" strokeDasharray="3 6" />
            <line x1="48" y1="206" x2="892" y2="206" stroke="#94a3b8" strokeOpacity="0.08" strokeDasharray="3 6" />

            {/* Curved flight-path arcs */}
            {hops.map((hop, idx) => {
              const leg = legPaths[idx];
              const isSevere = hop.lvp_active;
              const isDelayed = hop.propagated_delay_min >= 90;
              const strokeColor = isSevere ? "#f87171" : isDelayed ? "#fbbf24" : "#34d399";
              const isHighlighted = idx === activeLegIdx;
              const pillLabel = formatDuration(hop.propagated_delay_min);

              return (
                <g key={`arc-${hop.hop}`}>
                  {/* Soft base track */}
                  <path
                    d={leg.d}
                    fill="none"
                    stroke={strokeColor}
                    strokeOpacity={isHighlighted ? 0.25 : 0.14}
                    strokeWidth={isHighlighted ? 7 : 4}
                    strokeLinecap="round"
                  />
                  {/* Primary animated flight path */}
                  <path
                    d={leg.d}
                    fill="none"
                    stroke={strokeColor}
                    strokeWidth={isHighlighted ? 2.6 : 2}
                    strokeDasharray={isDelayed || isSevere ? "7 6" : undefined}
                    strokeLinecap="round"
                    className={isDelayed || isSevere ? "radar-arc-animated" : undefined}
                  />

                  {/* Moving aircraft glyph along selected leg */}
                  {isHighlighted && (
                    <g className="radar-plane-marker">
                      <circle r="4.5" fill="#ffffff" />
                      <circle r="8.5" fill={strokeColor} fillOpacity="0.32" />
                      <animateMotion dur="3.6s" repeatCount="indefinite" path={leg.d} />
                    </g>
                  )}

                  {/* Delay callout pill floating over arc */}
                  <g transform={`translate(${leg.midX}, ${leg.pillY})`}>
                    <rect
                      x="-42"
                      y="-13"
                      width="84"
                      height="26"
                      rx="13"
                      fill="#0f1723"
                      stroke={strokeColor}
                      strokeOpacity="0.65"
                      strokeWidth="1.2"
                    />
                    <text
                      x="0"
                      y="4"
                      textAnchor="middle"
                      fill="#f8fafc"
                      fontSize="11.5"
                      fontWeight="600"
                      fontFamily="'JetBrains Mono', ui-monospace, monospace"
                    >
                      {pillLabel}
                    </text>
                  </g>
                </g>
              );
            })}

            {/* 3 Aircraft Rotation Waypoints */}
            {hops.map((hop, idx) => {
              const cx = nodeX[idx];
              const isSelected = hop.hop === selectedHop;
              const isSevere = hop.lvp_active;
              const isDelayed = hop.propagated_delay_min >= 90;
              const accent = isSevere ? "#f87171" : isDelayed ? "#fbbf24" : "#34d399";
              const bloom = isSevere
                ? "url(#ct-fog-bloom)"
                : isDelayed
                  ? "url(#ct-amber-bloom)"
                  : "url(#ct-clear-bloom)";
              const iata = ICAO_TO_IATA[hop.airport] ?? hop.airport;

              return (
                <g
                  key={hop.hop}
                  onClick={() => setSelectedHop(hop.hop)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") {
                      e.preventDefault();
                      setSelectedHop(hop.hop);
                    }
                  }}
                  role="button"
                  tabIndex={0}
                  aria-pressed={isSelected}
                  aria-label={`Inspect stop ${hop.hop}, ${hop.city}, ${hop.lvp_active ? "Heavy Fog" : "Clear Sky"}`}
                  className="radar-node"
                >
                  {/* Atmospheric mist or clarity bloom */}
                  <circle cx={cx} cy={nodeY} r={isSelected ? 54 : 42} fill={bloom} />

                  {/* Outer selection ring */}
                  {isSelected && (
                    <circle
                      cx={cx}
                      cy={nodeY}
                      r="34"
                      fill="none"
                      stroke={accent}
                      strokeWidth="1.5"
                      strokeDasharray="4 4"
                      strokeOpacity="0.9"
                    />
                  )}

                  {/* Scheduled departure time above */}
                  <text
                    x={cx}
                    y={nodeY - 40}
                    textAnchor="middle"
                    fill="#94a3b8"
                    fontSize="11"
                    fontWeight="600"
                    fontFamily="'JetBrains Mono', ui-monospace, monospace"
                  >
                    {formatTime12h(hop.scheduled_ist)}
                  </text>

                  {/* Waypoint core */}
                  <circle
                    cx={cx}
                    cy={nodeY}
                    r="26"
                    fill={isSelected ? "#1d2a3a" : "#121c28"}
                    stroke={accent}
                    strokeWidth={isSelected ? 2.5 : 1.75}
                  />
                  <text
                    x={cx}
                    y={nodeY + 4}
                    textAnchor="middle"
                    fill="#ffffff"
                    fontSize="13.5"
                    fontWeight="700"
                    fontFamily="'JetBrains Mono', ui-monospace, monospace"
                  >
                    {iata}
                  </text>

                  {/* City & Leg metadata below */}
                  <text
                    x={cx}
                    y={nodeY + 46}
                    textAnchor="middle"
                    fill="#f8fafc"
                    fontSize="14"
                    fontWeight="600"
                  >
                    {hop.city}
                  </text>
                  <text
                    x={cx}
                    y={nodeY + 64}
                    textAnchor="middle"
                    fill={accent}
                    fontSize="11"
                    fontWeight="600"
                  >
                    {hop.lvp_active
                      ? `CAT-III Fog · ${formatVisibility(hop.rvr_m)}`
                      : hop.hop === 3
                        ? "Your Departure · Clear"
                        : `Clear · ${formatVisibility(hop.rvr_m)}`}
                  </text>
                </g>
              );
            })}

            {/* Final Destination Beacon */}
            <g>
              <circle
                cx={destX}
                cy={destY}
                r="38"
                fill={projectedDelayMin >= 90 ? "url(#ct-amber-bloom)" : "url(#ct-clear-bloom)"}
              />
              <text
                x={destX}
                y={destY - 40}
                textAnchor="middle"
                fill="#94a3b8"
                fontSize="10.5"
                fontWeight="600"
                letterSpacing="0.08em"
              >
                ARRIVAL
              </text>
              <rect
                x={destX - 34}
                y={destY - 26}
                width="68"
                height="52"
                rx="14"
                fill="#f8fafc"
              />
              <text
                x={destX}
                y={destY + 5}
                textAnchor="middle"
                fill="#141d28"
                fontSize="15"
                fontWeight="700"
                fontFamily="'JetBrains Mono', ui-monospace, monospace"
              >
                {destinationCode}
              </text>
              <text
                x={destX}
                y={destY + 46}
                textAnchor="middle"
                fill="#f8fafc"
                fontSize="14"
                fontWeight="600"
              >
                {destinationName}
              </text>
              <text
                x={destX}
                y={destY + 64}
                textAnchor="middle"
                fill={projectedDelayMin >= 90 ? "#fbbf24" : "#34d399"}
                fontSize="11.5"
                fontWeight="700"
                fontFamily="'JetBrains Mono', ui-monospace, monospace"
              >
                {projectedDelayMin >= 90 ? `${formatDuration(projectedDelayMin)} late` : "On Schedule"}
              </text>
            </g>
          </svg>
        </div>

        {/* Hop selector strip for fast keyboard & mobile taps */}
        <div className="hop-switcher" role="tablist" aria-label="Select aircraft stop">
          {hops.map((h) => {
            const active = h.hop === selectedHop;
            return (
              <button
                key={h.hop}
                type="button"
                role="tab"
                aria-selected={active}
                className={`hop-tab ${active ? "active" : ""} ${h.lvp_active ? "fog" : ""}`}
                onClick={() => setSelectedHop(h.hop)}
              >
                <span className="hop-tab-step mono">LEG {h.hop}</span>
                <strong>{h.city}</strong>
                <span className="mono hop-tab-rvr">{formatVisibility(h.rvr_m)}</span>
              </button>
            );
          })}
        </div>
      </div>

      {/* Live Telemetry Drawer for Selected Stop */}
      {activeHop && (
        <div className="hop-telemetry-drawer">
          <div className="hop-drawer-head">
            <div className="hop-drawer-title">
              <span className={`hop-drawer-dot ${activeHop.lvp_active ? "fog" : "clear"}`} />
              <strong>
                Stop {activeHop.hop}: {activeHop.city}
              </strong>
              <span className="mono muted-xs">{activeHop.airport}</span>
              <span className="muted-xs">Scheduled {formatTime12h(activeHop.scheduled_ist)} IST</span>
            </div>
            <span className={`status-pill ${activeHop.lvp_active ? "deny" : "allow"}`}>
              {activeHop.lvp_active ? "CAT-III LVP Active" : "Clear Operations"}
            </span>
          </div>

          <div className="hop-metrics-grid">
            <div className="hop-metric-cell">
              <span className="hop-metric-label">Runway Visibility (RVR)</span>
              <div className="hop-metric-val mono">
                {formatVisibility(activeHop.rvr_m)}
                <span className="hop-metric-sub">
                  {activeHop.rvr_m < 550 ? "Below 550m LVP" : "Above 550m LVP"}
                </span>
              </div>
              <div className="rvr-meter-track" aria-hidden="true">
                <div
                  className={`rvr-meter-fill ${activeHop.lvp_active ? "fog" : "clear"}`}
                  style={{ transform: `scaleX(${(rvrPercent(activeHop.rvr_m) / 100).toFixed(3)})` }}
                />
                <span className="rvr-lvp-tick" title="550m LVP threshold" />
              </div>
            </div>

            <div className="hop-metric-cell">
              <span className="hop-metric-label">Runway Queue &amp; Flow</span>
              <div className="hop-metric-val mono">
                {activeHop.backlog_aircraft && activeHop.backlog_aircraft >= 1
                  ? `${Math.round(activeHop.backlog_aircraft)} jets queued`
                  : "No backlog"}
              </div>
              <span className="hop-metric-sub">
                {activeHop.effective_capacity_per_hr !== undefined && activeHop.demand_per_hr !== undefined
                  ? `${Math.round(activeHop.effective_capacity_per_hr)}/hr capacity vs ${Math.round(activeHop.demand_per_hr)}/hr demand`
                  : `${activeHop.runway_rate_per_hr ?? 30} arrivals/hr runway rate`}
              </span>
            </div>

            <div className="hop-metric-cell">
              <span className="hop-metric-label">Turnaround Buffer</span>
              <div className="hop-metric-val mono">
                {activeHop.turnaround_slack_absorbed_min
                  ? `-${activeHop.turnaround_slack_absorbed_min} min`
                  : "0 min"}
              </div>
              <span className="hop-metric-sub">
                {activeHop.turnaround_slack_absorbed_min
                  ? "Absorbed during ground turn"
                  : "No spare turn cushion here"}
              </span>
            </div>

            <div className="hop-metric-cell">
              <span className="hop-metric-label">Propagated Delay</span>
              <div className={`hop-metric-val mono ${activeHop.propagated_delay_min >= 90 ? "text-deny" : "text-allow"}`}>
                {formatDuration(activeHop.propagated_delay_min)}
              </div>
              <span className="hop-metric-sub">
                {activeHop.visibility_source === "MEASURED_RVR"
                  ? "Direct RVR sensor reading"
                  : `METAR age ${activeHop.metar_age_min}m`}
              </span>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
