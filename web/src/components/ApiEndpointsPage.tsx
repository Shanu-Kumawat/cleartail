import { Fragment, useState } from "react";
import {
  getApiBase,
  OPENAPI_ENDPOINTS,
  probeEndpoint,
} from "../api/cleartailClient";
import type { EndpointProbeResult, EndpointSpec } from "../types/cleartail";

interface ApiEndpointsPageProps {
  activeHoldId?: string;
  usingLiveApi: boolean;
  onToggleApiTarget: () => void;
}

export function ApiEndpointsPage({
  activeHoldId,
  usingLiveApi,
  onToggleApiTarget,
}: ApiEndpointsPageProps) {
  const [results, setResults] = useState<Record<string, EndpointProbeResult>>({});
  const [runningId, setRunningId] = useState<string | null>(null);
  const [runningAll, setRunningAll] = useState(false);

  const runOne = async (spec: EndpointSpec) => {
    setRunningId(spec.id);
    try {
      const result = await probeEndpoint(spec, activeHoldId);
      setResults((previous) => ({ ...previous, [spec.id]: result }));
    } finally {
      setRunningId(null);
    }
  };

  const pingAllSafeGets = async () => {
    setRunningAll(true);
    try {
      const readSpecs = OPENAPI_ENDPOINTS.filter(
        (spec) => spec.method === "GET" && (!spec.path.includes("{holdId}") || Boolean(activeHoldId))
      );
      const list = await Promise.all(readSpecs.map((spec) => probeEndpoint(spec, activeHoldId)));
      setResults((previous) => {
        const next = { ...previous };
        for (const result of list) next[result.id] = result;
        return next;
      });
    } finally {
      setRunningAll(false);
    }
  };

  return (
    <div className="page-stack endpoints-page">
      <div className="page-header">
        <div>
          <h1>api route ledger</h1>
          <p className="muted-sm">
            probe the ten openapi routes without leaving the demo. active base:{" "}
            <code>{getApiBase() || "local mock mode"}</code>
          </p>
        </div>
        <div className="header-actions">
          <button type="button" className="btn-secondary" onClick={onToggleApiTarget}>
            {usingLiveApi ? "use local mock" : `connect aws`}
          </button>
          <button type="button" className="btn-primary" onClick={pingAllSafeGets} disabled={runningAll}>
            {runningAll ? "pinging" : "ping safe reads"}
          </button>
        </div>
      </div>

      <section className="aws-pipeline" aria-label="AWS pipeline architecture">
        <div className="pipeline-flow">
          <span className="pipeline-stage">noaa metar + adsb.lol ingest</span>
          <span className="pipeline-arrow">→</span>
          <span className="pipeline-stage">eventbridge · 5 min</span>
          <span className="pipeline-arrow">→</span>
          <span className="pipeline-stage">λ metar_ingest</span>
          <span className="pipeline-arrow">→</span>
          <span className="pipeline-stage">dynamodb on-demand · ttl</span>
          <span className="pipeline-arrow">→</span>
          <span className="pipeline-stage">λ cascade_api · cedar</span>
          <span className="pipeline-arrow">→</span>
          <span className="pipeline-stage">api gateway · ap-southeast-2</span>
        </div>
        <div className="pipeline-regions">
          <span className="region-chip active">indo-gangetic fogbelt · live</span>
          <span className="region-chip">north atlantic corridor</span>
          <span className="region-chip">east asia maritime</span>
          <span className="region-chip">gulf superhub mesh</span>
          <span className="region-chip">trans-pacific long-haul</span>
        </div>
        <p className="pipeline-note">
          the ingest pipeline is region-agnostic — noaa and open-meteo cover the planet; a region is a
          config pack, not new code. the fogbelt grid is what this hackathon builds end-to-end.
        </p>
      </section>

      <div className="table-scroll endpoint-ledger-scroll">
        <table className="ops-table endpoint-ledger">
          <thead>
            <tr>
              <th>route</th>
              <th>purpose</th>
              <th>owner</th>
              <th>state</th>
              <th>probe</th>
            </tr>
          </thead>
          <tbody>
            {OPENAPI_ENDPOINTS.map((spec) => {
              const result = results[spec.id];
              const resolvedPath = spec.path.replace("{holdId}", activeHoldId || "gh-demo");
              return (
                <Fragment key={spec.id}>
                  <tr>
                    <td>
                      <div className="endpoint-route-cell">
                        <span className={`method-badge ${spec.method.toLowerCase()}`}>{spec.method}</span>
                        <code>{resolvedPath}</code>
                      </div>
                    </td>
                    <td className="muted-sm">{spec.summary}</td>
                    <td className="mono endpoint-owner">{spec.owner}</td>
                    <td>
                      {result ? (
                        <span
                          className={`status-pill ${
                            result.modeLabel === "LIVE_IMPLEMENTED"
                              ? "allow"
                              : result.modeLabel === "ERROR"
                                ? "deny"
                                : "warn"
                          }`}
                        >
                          {result.modeLabel.toLowerCase()} · {result.httpStatus ?? "err"} · {result.latencyMs}ms
                        </span>
                      ) : (
                        <span className="muted-xs">not probed</span>
                      )}
                    </td>
                    <td>
                      <button
                        type="button"
                        className="btn-chip"
                        disabled={runningId === spec.id}
                        onClick={() => void runOne(spec)}
                      >
                        {runningId === spec.id ? "running" : "test"}
                      </button>
                    </td>
                  </tr>
                  {result && (
                    <tr className="endpoint-payload-row">
                      <td colSpan={5}>
                        <pre className="json-output">{JSON.stringify(result.payload, null, 2)}</pre>
                      </td>
                    </tr>
                  )}
                </Fragment>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
