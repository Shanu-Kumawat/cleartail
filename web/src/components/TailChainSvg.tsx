import { useState } from "react";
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
  PNQ: "Pune",
  VOBL: "Bangalore",
  VIDP: "Delhi",
  VOHS: "Hyderabad",
  VABB: "Mumbai",
  VILK: "Lucknow",
};

function formatDuration(mins: number): string {
  if (mins <= 0) return "On time";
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

export function TailChainSvg({
  flight,
  route,
  tailReg,
  hops,
  projectedDelayMin,
}: TailChainSvgProps) {
  const [selectedHop, setSelectedHop] = useState<number>(1);
  const destinationCode = route.split("->").pop()?.trim() || "GOI";
  const destinationName = AIRPORT_CITY_NAMES[destinationCode] ?? destinationCode;
  const activeHop = hops.find((h) => h.hop === selectedHop) ?? hops[0];

  const nodePositions = [110, 355, 600];
  const destX = 825;

  return (
    <div className="panel-card full-height-card">
      <div className="panel-head-row">
        <div>
          <h3>Your Airplane&apos;s Journey Today</h3>
          <p className="muted-sm">
            The same airplane makes 3 stops before reaching you. Click any city for more info.
          </p>
        </div>
        <span className="tag">{flight}</span>
      </div>

      <div className="svg-scroll">
        <svg
          viewBox="0 0 920 220"
          className="tail-svg"
          role="img"
          aria-label={`Route of airplane ${tailReg} for flight ${flight}`}
        >
          <defs>
            <marker id="arrow-red" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto">
              <path d="M 0 1 L 10 5 L 0 9 z" fill="#dc2626" />
            </marker>
            <marker id="arrow-amber" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto">
              <path d="M 0 1 L 10 5 L 0 9 z" fill="#d97706" />
            </marker>
            <marker id="arrow-green" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto">
              <path d="M 0 1 L 10 5 L 0 9 z" fill="#059669" />
            </marker>
          </defs>

          {hops.map((hop, idx) => {
            const x1 = nodePositions[idx] + 78;
            const x2 = idx < hops.length - 1 ? nodePositions[idx + 1] - 78 : destX - 62;
            const delayed = hop.propagated_delay_min >= 90;
            const color = hop.lvp_active ? "#dc2626" : delayed ? "#d97706" : "#059669";
            const marker = hop.lvp_active
              ? "url(#arrow-red)"
              : delayed
                ? "url(#arrow-amber)"
                : "url(#arrow-green)";
            const midX = (x1 + x2) / 2;

            return (
              <g key={`edge-${hop.hop}`}>
                <line
                  x1={x1}
                  y1={100}
                  x2={x2}
                  y2={100}
                  stroke={color}
                  strokeWidth={3.2}
                  strokeDasharray={delayed ? "7 4" : undefined}
                  markerEnd={marker}
                />
                <rect x={midX - 38} y={64} width={76} height={26} rx={13} fill="#202A36" />
                <text x={midX} y={81} textAnchor="middle" fill="#ffffff" fontSize="12.5" fontWeight="600">
                  {formatDuration(hop.propagated_delay_min)}
                </text>
              </g>
            );
          })}

          {hops.map((hop, idx) => {
            const cx = nodePositions[idx];
            const isSelected = hop.hop === selectedHop;
            const fill = hop.lvp_active ? "#fef2f2" : hop.propagated_delay_min >= 90 ? "#fffbeb" : "#f0fdf4";
            const stroke = hop.lvp_active ? "#dc2626" : hop.propagated_delay_min >= 90 ? "#d97706" : "#059669";

            return (
              <g
                key={hop.hop}
                onClick={() => setSelectedHop(hop.hop)}
                style={{ cursor: "pointer" }}
              >
                <rect
                  x={cx - 78}
                  y={28}
                  width={156}
                  height={142}
                  rx={14}
                  fill={fill}
                  stroke={stroke}
                  strokeWidth={isSelected ? 3 : 1.5}
                />
                <text x={cx} y={53} textAnchor="middle" fill="#4b5563" fontSize="12.5" fontWeight="600">
                  {formatTime12h(hop.scheduled_ist)}
                </text>
                <text x={cx} y={83} textAnchor="middle" fill="#111827" fontSize="20" fontWeight="700">
                  {hop.city}
                </text>
                <text x={cx} y={104} textAnchor="middle" fill="#4b5563" fontSize="12.5" fontWeight="500">
                  {hop.hop === 3 ? "Your Departure" : `Trip ${hop.hop}`}
                </text>
                <rect
                  x={cx - 56}
                  y={118}
                  width={112}
                  height={26}
                  rx={13}
                  fill={hop.lvp_active ? "#dc2626" : "#059669"}
                />
                <text x={cx} y={135} textAnchor="middle" fill="#ffffff" fontSize="12.5" fontWeight="600">
                  {hop.lvp_active ? "Heavy Fog" : "Clear Sky"}
                </text>
              </g>
            );
          })}

          <g>
            <rect x={destX - 62} y={44} width={124} height={112} rx={14} fill="#202A36" />
            <text x={destX} y={70} textAnchor="middle" fill="#9ca3af" fontSize="12" fontWeight="600">
              ARRIVAL
            </text>
            <text x={destX} y={100} textAnchor="middle" fill="#ffffff" fontSize="22" fontWeight="700">
              {destinationName}
            </text>
            <text
              x={destX}
              y={130}
              textAnchor="middle"
              fill={projectedDelayMin >= 90 ? "#fbbf24" : "#34d399"}
              fontSize="13.5"
              fontWeight="700"
            >
              {projectedDelayMin >= 90 ? `${formatDuration(projectedDelayMin)} late` : "On Time"}
            </text>
          </g>
        </svg>
      </div>

      {activeHop && (
        <div className="hop-inspector">
          <div>
            <strong>
              Stop {activeHop.hop}: {activeHop.city}
            </strong>{" "}
            <span className="muted-sm">· Scheduled {formatTime12h(activeHop.scheduled_ist)}</span>
          </div>
          <div className="hop-inspector-stats">
            <span>
              Weather: <b>{activeHop.lvp_active ? "Heavy Fog (Slow Landings)" : "Clear Sky"}</b>
            </span>
            {activeHop.turnaround_slack_absorbed_min ? (
              <span>
                Time Made Up: <b>{activeHop.turnaround_slack_absorbed_min} min</b>
              </span>
            ) : null}
            <span>
              Expected Delay Here: <b>{formatDuration(activeHop.propagated_delay_min)}</b>
            </span>
          </div>
        </div>
      )}
    </div>
  );
}
