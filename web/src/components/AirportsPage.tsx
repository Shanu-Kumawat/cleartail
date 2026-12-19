import { Fragment, useMemo, useState } from "react";
import observedRotationsFixture from "../../../contracts/fixtures/observed_rotations.json";
import { formatVisibility } from "../globe/operationalFormat";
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
    if (filter === "FOGGY") return airports.filter((airport) => airport.lvp_active);
    return airports;
  }, [airports, filter]);

  const foggyCount = airports.filter((airport) => airport.lvp_active).length;

  return (
    <div className="page-stack airports-page">
      <div className="page-header">
        <div>
          <h1>airport fog ledger</h1>
          <p className="muted-sm">
            {foggyCount > 0
              ? `${foggyCount} of ${airports.length} monitored airports are in low-visibility operations.`
              : `all ${airports.length} monitored airports are visually clear.`}
          </p>
        </div>
        <div className="header-actions">
          <span className="tag">
            {fromLiveApi && airports[0]?.source === "LIVE_NOAA" ? "live noaa" : "replay archive"}
          </span>
          <button
            type="button"
            className="btn-secondary"
            onClick={() => setShowRawMetar((value) => !value)}
          >
            {showRawMetar ? "hide metar" : "show metar"}
          </button>
          <button type="button" className="btn-primary" onClick={onRefresh}>
            refresh
          </button>
        </div>
      </div>

      <div className="filter-bar" aria-label="airport visibility filter">
        <button
          type="button"
          className={filter === "ALL" ? "chip-filter active" : "chip-filter"}
          onClick={() => setFilter("ALL")}
        >
          all airports ({airports.length})
        </button>
        <button
          type="button"
          className={filter === "FOGGY" ? "chip-filter active" : "chip-filter"}
          onClick={() => setFilter("FOGGY")}
        >
          lvp fog only ({foggyCount})
        </button>
      </div>

      <div className="table-scroll airport-ledger-scroll">
        <table className="ops-table airport-ledger">
          <thead>
            <tr>
              <th>airport</th>
              <th>visibility</th>
              <th>temp</th>
              <th>fog release</th>
              <th>state</th>
            </tr>
          </thead>
          <tbody>
            {filtered.map((airport) => (
              <Fragment key={airport.icao}>
                <tr className={airport.lvp_active ? "ledger-row fog-row" : "ledger-row"}>
                  <td>
                    <div className="airport-cell">
                      <strong>{airport.icao}</strong>
                      <span>{airport.city} · {airport.region}</span>
                    </div>
                  </td>
                  <td className="mono visibility-cell">{formatVisibility(airport.rvr_m)}</td>
                  <td className="mono">{airport.temp_c}°c</td>
                  <td className="mono">{airport.fog_lift_ist ?? "already clear"}</td>
                  <td>
                    <span className={`status-pill ${airport.lvp_active ? "deny" : "allow"}`}>
                      {airport.lvp_active ? "lvp fog" : "clear"}
                    </span>
                  </td>
                </tr>
                {showRawMetar && (
                  <tr className="metar-detail-row">
                    <td colSpan={5}>
                      <span>raw metar · {airport.source}</span>
                      <code>{airport.raw_metar}</code>
                    </td>
                  </tr>
                )}
              </Fragment>
            ))}
          </tbody>
        </table>
      </div>

      <section className="rotation-evidence" aria-label="Observed tail rotation evidence">
        <div className="page-header">
          <div>
            <h2>observed tail rotations</h2>
            <p className="muted-sm">
              real aircraft movement reconstructed from the adsb.lol whole-sky archive · dec 19 2025 ·
              observed, not scheduled
            </p>
          </div>
          <span className="tag">ADSB_LOL_ARCHIVE_RECONSTRUCTION</span>
        </div>
        <div className="table-scroll">
          <table className="ops-table">
            <thead>
              <tr>
                <th>tail</th>
                <th>rotation</th>
                <th>callsigns</th>
                <th>delay carried</th>
              </tr>
            </thead>
            <tbody>
              {(observedRotationsFixture.rotations as Array<{
                flight: string;
                hops: Array<{ airport: string }>;
                observed_callsigns: string[];
                projected_delay_min?: number;
              }>).map((rotation) => (
                <tr key={rotation.flight} className="ledger-row">
                  <td className="mono"><strong>{rotation.flight}</strong></td>
                  <td className="mono">{rotation.hops.map((hop) => hop.airport).join(" → ")}</td>
                  <td className="mono rotation-callsigns">{rotation.observed_callsigns.join(" · ")}</td>
                  <td className="mono">
                    {rotation.projected_delay_min
                      ? `+${rotation.projected_delay_min} min`
                      : "on time"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
