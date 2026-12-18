import { useMemo, useState } from "react";
import type { AirportStatus } from "../types/cleartail";

interface AirportsPageProps {
  airports: AirportStatus[];
  fromLiveApi: boolean;
  onRefresh: () => void;
}

type FilterView = "ALL" | "FOGGY";

export function AirportsPage({ airports, fromLiveApi, onRefresh }: AirportsPageProps) {
  const [filter, setFilter] = useState<FilterView>("ALL");
  const [showRawMetar, setShowRawMetar] = useState(false);

  const filtered = useMemo(() => {
    if (filter === "FOGGY") return airports.filter((a) => a.lvp_active);
    return airports;
  }, [airports, filter]);

  const foggyCount = airports.filter((a) => a.lvp_active).length;

  return (
    <div className="page-stack">
      <div className="page-header">
        <div>
          <h1>Indian Airport Fog &amp; Visibility</h1>
          <p className="muted-sm">
            {foggyCount > 0
              ? `${foggyCount} out of ${airports.length} major airports currently have heavy winter fog.`
              : `All ${airports.length} monitored airports currently have clear skies.`}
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
            {showRawMetar ? "Hide Aviation Codes" : "Show Raw METAR Codes"}
          </button>
          <button type="button" className="btn-primary" onClick={onRefresh}>
            Refresh
          </button>
        </div>
      </div>

      <div className="filter-bar">
        <button
          type="button"
          className={filter === "ALL" ? "chip-filter active" : "chip-filter"}
          onClick={() => setFilter("ALL")}
        >
          All Cities ({airports.length})
        </button>
        <button
          type="button"
          className={filter === "FOGGY" ? "chip-filter active" : "chip-filter"}
          onClick={() => setFilter("FOGGY")}
        >
          Foggy Only ({foggyCount})
        </button>
      </div>

      <div className="cities-grid">
        {filtered.map((ap) => (
          <div key={ap.icao} className={`panel-card city-card ${ap.lvp_active ? "fog" : "clear"}`}>
            <div className="panel-head-row">
              <div>
                <h3 style={{ fontSize: 17 }}>{ap.city}</h3>
                <span className="muted-xs">
                  {ap.icao} · {ap.region}
                </span>
              </div>
              <span className={`status-pill ${ap.lvp_active ? "deny" : "allow"}`}>
                {ap.lvp_active ? "Heavy Fog" : "Clear Sky"}
              </span>
            </div>

            <div className="city-stats">
              <div>
                <span className="muted-xs">Runway Visibility</span>
                <strong>
                  {ap.rvr_m >= 1000 ? `${(ap.rvr_m / 1000).toFixed(1)} km` : `${ap.rvr_m} meters`}
                </strong>
              </div>
              <div>
                <span className="muted-xs">Temperature</span>
                <strong>{ap.temp_c}°C</strong>
              </div>
              <div>
                <span className="muted-xs">Expected Clear</span>
                <strong>{ap.fog_lift_ist ?? "Already Clear"}</strong>
              </div>
            </div>

            {showRawMetar && (
              <div className="metar-raw-block" style={{ marginTop: 10 }}>
                <span className="muted-xs">RAW METAR ({ap.source})</span>
                <code>{ap.raw_metar}</code>
              </div>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}
