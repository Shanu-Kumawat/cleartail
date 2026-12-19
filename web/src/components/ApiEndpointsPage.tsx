import { useState } from "react";
import {
  DEPLOYED_AWS_API_URL,
  getApiBase,
  OPENAPI_ENDPOINTS,
  probeEndpoint,
} from "../api/cleartailClient";
import type { EndpointProbeResult, EndpointSpec } from "../types/cleartail";
import { CheckIcon, CopyIcon } from "./Icons";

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
  const [copiedId, setCopiedId] = useState<string | null>(null);

  const runOne = async (spec: EndpointSpec) => {
    setRunningId(spec.id);
    try {
      const res = await probeEndpoint(spec, activeHoldId);
      setResults((prev) => ({ ...prev, [spec.id]: res }));
    } finally {
      setRunningId(null);
    }
  };

  const pingAllSafeGets = async () => {
    setRunningAll(true);
    try {
      const readSpecs = OPENAPI_ENDPOINTS.filter(
        (s) => s.method === "GET" && (!s.path.includes("{holdId}") || Boolean(activeHoldId))
      );
      const list = await Promise.all(readSpecs.map((s) => probeEndpoint(s, activeHoldId)));
      setResults((prev) => {
        const next = { ...prev };
        for (const r of list) next[r.id] = r;
        return next;
      });
    } finally {
      setRunningAll(false);
    }
  };

  const handleCopyJson = (id: string, payload: unknown) => {
    if (typeof navigator !== "undefined" && navigator.clipboard) {
      void navigator.clipboard.writeText(JSON.stringify(payload, null, 2));
      setCopiedId(id);
      window.setTimeout(() => setCopiedId((cur) => (cur === id ? null : cur)), 1500);
    }
  };

  return (
    <div className="page-stack">
      <div className="page-header">
        <div>
          <h1>OpenAPI 3.1.0 Live Endpoint Explorer</h1>
          <p className="muted-sm">
            Test all 10 routes from <code className="mono">contracts/openapi.yaml</code> directly
            against <code className="mono">{getApiBase() || "LOCAL MOCK MODE"}</code>.
          </p>
        </div>
        <div className="header-actions">
          <button type="button" className="btn-secondary" onClick={onToggleApiTarget}>
            {usingLiveApi ? "Switch to Local Mock" : `Connect AWS (${DEPLOYED_AWS_API_URL})`}
          </button>
          <button
            type="button"
            className="btn-primary"
            onClick={pingAllSafeGets}
            disabled={runningAll}
          >
            {runningAll ? "Pinging..." : "Ping All GET Routes"}
          </button>
        </div>
      </div>

      <div className="endpoints-grid">
        {OPENAPI_ENDPOINTS.map((spec) => {
          const res = results[spec.id];
          const resolvedPath = spec.path.replace("{holdId}", activeHoldId || "gh-demo");
          return (
            <div key={spec.id} className="panel-card endpoint-card">
              <div className="endpoint-head">
                <div className="endpoint-title">
                  <span className={`method-badge ${spec.method.toLowerCase()}`}>{spec.method}</span>
                  <code className="endpoint-path mono">{resolvedPath}</code>
                </div>
                <button
                  type="button"
                  className="btn-chip"
                  disabled={runningId === spec.id}
                  onClick={() => void runOne(spec)}
                >
                  {runningId === spec.id ? "Running..." : "Test Route"}
                </button>
              </div>

              <div className="muted-sm">{spec.summary}</div>
              <div className="endpoint-meta">
                <span>
                  Service: <b>{spec.owner}</b>
                </span>
                {res && (
                  <span
                    className={`status-pill ${
                      res.modeLabel === "LIVE_IMPLEMENTED"
                        ? "allow"
                        : res.modeLabel === "ERROR"
                          ? "deny"
                          : "warn"
                    }`}
                  >
                    {res.modeLabel} · HTTP {res.httpStatus ?? "ERR"} · {res.latencyMs}ms
                  </span>
                )}
              </div>

              {res && (
                <div className="json-terminal">
                  <div className="json-terminal-head">
                    <span className="mono">RESPONSE PAYLOAD</span>
                    <button
                      type="button"
                      className="btn-copy-dark"
                      onClick={() => handleCopyJson(spec.id, res.payload)}
                    >
                      {copiedId === spec.id ? <CheckIcon size={12} /> : <CopyIcon size={12} />}
                      <span>{copiedId === spec.id ? "Copied" : "Copy JSON"}</span>
                    </button>
                  </div>
                  <pre className="json-output mono">
                    {JSON.stringify(res.payload, null, 2)}
                  </pre>
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
