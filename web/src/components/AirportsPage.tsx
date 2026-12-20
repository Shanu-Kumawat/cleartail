import { Fragment, useMemo, useState } from "react";
import observedRotationsFixture from "../../../contracts/fixtures/observed_rotations.json";
import { formatVisibility } from "../globe/operationalFormat";
import { WORLD_AIRPORTS } from "../globe/worldTheater";
import { WORLD_RUNWAYS } from "../globe/worldRunways";
import type { AirportStatus } from "../types/cleartail";

interface AirportsPageProps {
  airports: AirportStatus[];
  fromLiveApi: boolean;
  onRefresh: () => void;
  onWatchAirport: (icao: string) => void;
  onBack: () => void;
}

type FilterView = "ALL" | "FOGGY";

const DIRECTORY_CAP = 60;

export function AirportsPage({ airports, fromLiveApi, onRefresh, onWatchAirport, onBack }: AirportsPageProps) {
  const [filter, setFilter] = useState<FilterView>("ALL");
  const [showRawMetar, setShowRawMetar] = useState(false);
  const [directoryQuery, setDirectoryQuery] = useState("");

  const monitoredIcaos = useMemo(() => new Set(airports.map((airport) => airport.icao)), [airports]);

  const directoryMatches = useMemo(() => {
    const query = directoryQuery.trim().toLowerCase();
    const pool = query
      ? WORLD_AIRPORTS.filter((airport) =>
          `${airport.icao} ${airport.iata} ${airport.name} ${airport.city}`.toLowerCase().includes(query)
        )
      : WORLD_AIRPORTS;
    // relevance order: the airports this product actually watches come first —
    // opening the directory to honiara and nuuk when the operation is the
    // north-india fog belt read as a broken ledger, not a directory
    const ordered = [...pool].sort((a, b) => {
      const am = monitoredIcaos.has(a.icao) ? 0 : 1;
      const bm = monitoredIcaos.has(b.icao) ? 0 : 1;
      if (am !== bm) return am - bm;
      return (a.city || a.name).localeCompare(b.city || b.name);
    });
    return { total: pool.length, rows: ordered.slice(0, DIRECTORY_CAP) };
  }, [directoryQuery, monitoredIcaos]);

  const filtered = useMemo(() => {
    if (filter === "FOGGY") return airports.filter((airport) => airport.lvp_active);
    return airports;
  }, [airports, filter]);

  const foggyCount = airports.filter((airport) => airport.lvp_active).length;
  const lowestRvrAirport = useMemo(() => {
    if (airports.length === 0) return null;
    return [...airports].sort((a, b) => a.rvr_m - b.rvr_m)[0];
  }, [airports]);

  return (
    <div className="page-stack airports-page">
      <button type="button" className="btn-secondary back-button" onClick={onBack} aria-label="back to the world theater">
        ← back to the world
      </button>
      <div className="page-header">
        <div>
          <h1>airport fog ledger</h1>
          <p className="muted-sm">
            {foggyCount > 0
              ? `${foggyCount} of ${airports.length} monitored airports are in low-visibility operations.`
              : `all ${airports.length} monitored airports are visually clear.`}{" "}
            the world theater carries {WORLD_AIRPORTS.length.toLocaleString()} airports, each watchable on the globe in the directory below.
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

      <div className="kpi-strip">
        <div className="kpi-card">
          <span className="kpi-label">monitored hubs</span>
          <strong className="kpi-val mono">{airports.length} airports</strong>
        </div>
        <div className={`kpi-card ${foggyCount > 0 ? "danger" : "success"}`}>
          <span className="kpi-label">active lvp fog (&lt;550m)</span>
          <strong className="kpi-val mono">{foggyCount} hubs</strong>
        </div>
        <div className="kpi-card">
          <span className="kpi-label">lowest runway visibility</span>
          <strong className="kpi-val mono">
            {lowestRvrAirport
              ? `${lowestRvrAirport.icao} · ${formatVisibility(lowestRvrAirport.rvr_m)}`
              : "n/a"}
          </strong>
        </div>
        <div className="kpi-card">
          <span className="kpi-label">telemetry feed</span>
          <strong className="kpi-val mono">
            {fromLiveApi && airports[0]?.source === "LIVE_NOAA" ? "live noaa" : "iem replay"}
          </strong>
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
              <th aria-label="actions" />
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
                  <td>
                    <button
                      type="button"
                      className="btn-secondary directory-watch"
                      onClick={() => onWatchAirport(airport.icao)}
                    >
                      watch
                    </button>
                  </td>
                </tr>
                {showRawMetar && (
                  <tr className="metar-detail-row">
                    <td colSpan={6}>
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

      <section className="world-directory" aria-label="Worldwide airport directory">
        <div className="page-header">
          <div>
            <h2>worldwide airport directory</h2>
            <p className="muted-sm">
              every airport in the theater has real positions and runway geometry (OurAirports, public domain);
              outside the monitored set no operational state is known. watch drops you into its tower view.
            </p>
          </div>
          <span className="tag">OURAIRPORTS_GEOGRAPHIC_THEATER</span>
        </div>
        <div className="directory-search">
          <input
            type="search"
            value={directoryQuery}
            onChange={(event) => setDirectoryQuery(event.target.value)}
            placeholder={`search ${WORLD_AIRPORTS.length.toLocaleString()} airports (try "kennedy", "london", "kjfk")`}
            aria-label="Search worldwide airports"
          />
          <span className="muted-sm">
            showing {directoryMatches.rows.length} of {directoryMatches.total.toLocaleString()}
            {directoryMatches.total !== WORLD_AIRPORTS.length ? ` matches` : " airports"}
          </span>
        </div>
        <div className="table-scroll directory-scroll">
          <table className="ops-table airport-directory">
            <thead>
              <tr>
                <th>airport</th>
                <th>city</th>
                <th>runways</th>
                <th>state</th>
                <th aria-label="actions" />
              </tr>
            </thead>
            <tbody>
              {directoryMatches.rows.map((airport) => {
                const runways = WORLD_RUNWAYS[airport.icao] ?? [];
                const monitored = monitoredIcaos.has(airport.icao);
                return (
                  <tr key={airport.icao} className="ledger-row">
                    <td>
                      <div className="airport-cell">
                        <strong>
                          {airport.icao}
                          {airport.iata ? <span className="iata-tag">{airport.iata}</span> : null}
                        </strong>
                        <span>{airport.name.toLowerCase()}</span>
                      </div>
                    </td>
                    <td className="mono">{airport.city.toLowerCase() || "-"}</td>
                    <td className="mono">
                      {runways.length > 0
                        ? `${runways.length} × max ${Math.max(...runways.map((runway) => runway[3])).toLocaleString()} ft`
                        : "unsurveyed"}
                    </td>
                    <td>
                      <span className={`status-pill ${monitored ? "allow" : ""}`}>
                        {monitored ? "monitored" : "geographic only"}
                      </span>
                    </td>
                    <td>
                      <button type="button" className="btn-secondary directory-watch" onClick={() => onWatchAirport(airport.icao)}>
                        watch
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>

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
