import { useMemo, useState } from "react";
import type { AirportStatus } from "../types/cleartail";
import { CheckIcon, CopyIcon, FogCloudIcon, RefreshIcon, SunClearIcon } from "./Icons";

interface AirportsPageProps {
  airports: AirportStatus[];
  fromLiveApi: boolean;
  onRefresh: () => void;
}

type FilterView = "ALL" | "FOGGY" | "North Fog Belt" | "South / Coastal" | "West / Central";

function formatVisibility(rvrM: number): string {
  return rvrM >= 1000 ? `${(rvrM / 1000).toFixed(1)} km` : `${rvrM} m`;
}

export function AirportsPage({ airports, fromLiveApi, onRefresh }: AirportsPageProps) {
  const [filter, setFilter] = useState<FilterView>("ALL");
  const [showRawMetar, setShowRawMetar] = useState(true);
  const [copiedIcao, setCopiedIcao] = useState<string | null>(null);

  const foggyCount = airports.filter((a) => a.lvp_active).length;
  const lowestRvrAirport = useMemo(() => {
    if (airports.length === 0) return null;
    return [...airports].sort((a, b) => a.rvr_m - b.rvr_m)[0];
  }, [airports]);

  const filtered = useMemo(() => {
    const base =
      filter === "ALL"
        ? airports
        : filter === "FOGGY"
          ? airports.filter((a) => a.lvp_active)
          : airports.filter((a) => a.region === filter);
    return [...base].sort((a, b) => {
      if (a.lvp_active !== b.lvp_active) return a.lvp_active ? -1 : 1;
      return a.rvr_m - b.rvr_m;
    });
  }, [airports, filter]);

  const handleCopyMetar = (icao: string, metar: string) => {
    if (typeof navigator !== "undefined" && navigator.clipboard) {
      void navigator.clipboard.writeText(metar);
      setCopiedIcao(icao);
      window.setTimeout(() => setCopiedIcao((cur) => (cur === icao ? null : cur)), 1500);
    }
  };

  return (
    <div className="page-stack">
      <div className="page-header">
        <div>
          <h1>Indian Airport Fog &amp; Visibility</h1>
          <p className="muted-sm">
            {foggyCount > 0
              ? `${foggyCount} of ${airports.length} monitored hubs currently have low-visibility fog procedures active.`
              : `All ${airports.length} monitored Indian airports are currently operating under clear visibility.`}
          </p>
        </div>
        <div className="header-actions">
          <span className="tag">
            {fromLiveApi && airports[0]?.source === "LIVE_NOAA"
              ? "Live NOAA METAR"
              : "Replay Archive"}
          </span>
          <button
            type="button"
            className="btn-secondary"
            onClick={() => setShowRawMetar((v) => !v)}
          >
            {showRawMetar ? "Hide METAR Strings" : "Show Raw METAR"}
          </button>
          <button type="button" className="btn-primary" onClick={onRefresh}>
            <RefreshIcon size={15} />
            <span>Refresh</span>
          </button>
        </div>
      </div>

      <div className="kpi-strip">
        <div className="kpi-card">
          <span className="kpi-label">Monitored Hubs</span>
          <strong className="kpi-val mono">{airports.length} Airports</strong>
        </div>
        <div className={`kpi-card ${foggyCount > 0 ? "danger" : "success"}`}>
          <span className="kpi-label">Active LVP Fog (&lt;550m)</span>
          <strong className="kpi-val mono">{foggyCount} Hubs</strong>
        </div>
        <div className="kpi-card">
          <span className="kpi-label">Lowest Runway Visibility</span>
          <strong className="kpi-val mono">
            {lowestRvrAirport
              ? `${lowestRvrAirport.icao} · ${formatVisibility(lowestRvrAirport.rvr_m)}`
              : "N/A"}
          </strong>
        </div>
        <div className="kpi-card">
          <span className="kpi-label">Telemetry Feed</span>
          <strong className="kpi-val mono">
            {fromLiveApi && airports[0]?.source === "LIVE_NOAA" ? "LIVE NOAA" : "IEM REPLAY"}
          </strong>
        </div>
      </div>

      <div className="filter-bar" role="group" aria-label="Filter airports">
        {(
          [
            { id: "ALL", label: `All Cities (${airports.length})` },
            { id: "FOGGY", label: `Foggy Only (${foggyCount})` },
            { id: "North Fog Belt", label: "North Fog Belt" },
            { id: "West / Central", label: "West / Central" },
            { id: "South / Coastal", label: "South / Coastal" },
          ] as Array<{ id: FilterView; label: string }>
        ).map((item) => (
          <button
            key={item.id}
            type="button"
            className={filter === item.id ? "chip-filter active" : "chip-filter"}
            onClick={() => setFilter(item.id)}
          >
            {item.label}
          </button>
        ))}
      </div>

      <div className="cities-grid">
        {filtered.map((ap) => {
          const fillPct = Math.min(100, Math.max(6, Math.round((ap.rvr_m / 3000) * 100)));
          const dewSpread = ap.temp_c - ap.dewpoint_c;
          return (
            <article key={ap.icao} className={`panel-card city-card ${ap.lvp_active ? "fog" : "clear"}`}>
              <div className="panel-head-row">
                <div>
                  <h3 className="city-card-title">{ap.city}</h3>
                  <span className="muted-xs mono">
                    {ap.icao} · {ap.region}
                  </span>
                </div>
                <span className={`status-pill ${ap.lvp_active ? "deny" : "allow"}`}>
                  {ap.lvp_active ? <FogCloudIcon size={12} /> : <SunClearIcon size={12} />}
                  <span>{ap.lvp_active ? "Heavy Fog" : "Clear Sky"}</span>
                </span>
              </div>

              <div className="city-rvr-block">
                <div className="city-rvr-head">
                  <span className="muted-xs">Runway Visibility (RVR)</span>
                  <strong className="mono">{formatVisibility(ap.rvr_m)}</strong>
                </div>
                <div className="rvr-meter-track" aria-hidden="true">
                  <div
                    className={`rvr-meter-fill ${ap.lvp_active ? "fog" : "clear"}`}
                    style={{ transform: `scaleX(${(fillPct / 100).toFixed(3)})` }}
                  />
                  <span className="rvr-lvp-tick" title="550m LVP threshold" />
                </div>
              </div>

              <div className="city-stats">
                <div>
                  <span className="muted-xs">Temp / Dew</span>
                  <strong className="mono">
                    {ap.temp_c}° / {ap.dewpoint_c}°C
                  </strong>
                </div>
                <div>
                  <span className="muted-xs">Fog Risk Spread</span>
                  <strong className={`mono ${dewSpread <= 2 ? "text-deny" : ""}`}>
                    Δ {dewSpread}°C
                  </strong>
                </div>
                <div>
                  <span className="muted-xs">Expected Clear</span>
                  <strong className="mono">{ap.fog_lift_ist ?? "Clear Now"}</strong>
                </div>
              </div>

              {showRawMetar && (
                <div className="metar-terminal">
                  <div className="metar-terminal-head">
                    <span className="mono">RAW METAR · {ap.source}</span>
                    <button
                      type="button"
                      className="btn-copy-dark"
                      onClick={() => handleCopyMetar(ap.icao, ap.raw_metar)}
                    >
                      {copiedIcao === ap.icao ? <CheckIcon size={12} /> : <CopyIcon size={12} />}
                      <span>{copiedIcao === ap.icao ? "Copied" : "Copy"}</span>
                    </button>
                  </div>
                  <code className="metar-terminal-code">{ap.raw_metar}</code>
                </div>
              )}
            </article>
          );
        })}
      </div>
    </div>
  );
}
