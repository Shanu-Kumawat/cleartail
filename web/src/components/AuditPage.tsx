import { useState } from "react";
import type { AuditSummaryResponse } from "../types/cleartail";
import { RefreshIcon, ShieldAlertIcon, ShieldCheckIcon } from "./Icons";

interface AuditPageProps {
  auditSummary: AuditSummaryResponse;
  auditFromLiveApi: boolean;
  onRefreshAudit: () => void;
}

export function AuditPage({
  auditSummary,
  auditFromLiveApi,
  onRefreshAudit,
}: AuditPageProps) {
  const [decisionFilter, setDecisionFilter] = useState<"ALL" | "ALLOW" | "DENY">("ALL");

  const records = auditSummary.records.filter(
    (r) => decisionFilter === "ALL" || r.decision === decisionFilter
  );

  const allowCount = auditSummary.metrics.cedar_allow_count;
  const denyCount = auditSummary.metrics.cedar_deny_count;
  const totalDecisions = Math.max(1, allowCount + denyCount);
  const allowPct = Math.round((allowCount / totalDecisions) * 100);

  return (
    <div className="page-stack">
      <div className="page-header">
        <div>
          <h1>Cedar Policy Audit Ledger &amp; AWS Metrics</h1>
          <p className="muted-sm">
            Immutable DynamoDB audit trail (<code className="mono">AUDIT#GLOBAL</code>) enforced by
            Amazon Verified Permissions alongside CloudWatch latency and per-flight unit cost.
          </p>
        </div>
        <div className="header-actions">
          <span className="tag mono">
            {auditFromLiveApi ? "DYNAMODB LIVE" : auditSummary.metrics.source}
          </span>
          <button type="button" className="btn-secondary" onClick={onRefreshAudit}>
            <RefreshIcon size={15} />
            <span>Refresh Audit</span>
          </button>
        </div>
      </div>

      <div className="kpi-strip">
        <div className="kpi-card">
          <span className="kpi-label">workflow-api (p50 / p95)</span>
          <strong className="kpi-val mono">
            {auditSummary.metrics.workflow_p50_ms}ms / {auditSummary.metrics.workflow_p95_ms}ms
          </strong>
        </div>
        <div className="kpi-card">
          <span className="kpi-label">cascade-api (p50)</span>
          <strong className="kpi-val mono">{auditSummary.metrics.cascade_p50_ms}ms</strong>
        </div>
        <div className="kpi-card">
          <span className="kpi-label">Cedar ALLOW / DENY</span>
          <strong className="kpi-val mono">
            <span className="text-allow">{allowCount} ALLOW</span> ·{" "}
            <span className="text-deny">{denyCount} DENY</span>
          </strong>
          <div className="ratio-bar" aria-hidden="true">
            <span className="ratio-allow" style={{ width: `${allowPct}%` }} />
          </div>
        </div>
        <div className="kpi-card success">
          <span className="kpi-label">Unit Cost / Tracked Flight</span>
          <strong className="kpi-val mono">
            ₹{auditSummary.metrics.cost_first_voice_inr.toFixed(2)}{" "}
            <span className="muted-xs">(cached ₹{auditSummary.metrics.cost_cached_voice_inr.toFixed(2)})</span>
          </strong>
        </div>
      </div>

      <div className="panel-card">
        <div className="panel-head-row" style={{ marginBottom: 14 }}>
          <div>
            <h3>DynamoDB Policy Decision Log ({records.length})</h3>
            <p className="muted-xs">Every recommendation and family alert is logged before side effects run.</p>
          </div>
          <div className="filter-bar">
            {(["ALL", "ALLOW", "DENY"] as const).map((f) => (
              <button
                key={f}
                type="button"
                className={decisionFilter === f ? "chip-filter active" : "chip-filter"}
                onClick={() => setDecisionFilter(f)}
              >
                {f}
              </button>
            ))}
          </div>
        </div>

        <div className="table-scroll">
          <table className="ops-table">
            <thead>
              <tr>
                <th>Audit ID</th>
                <th>Action</th>
                <th>Resource</th>
                <th>Decision</th>
                <th>Policy ID</th>
                <th>Reason</th>
                <th>Timestamp</th>
              </tr>
            </thead>
            <tbody>
              {records.map((rec, i) => (
                <tr key={`${rec.audit_id}-${i}`}>
                  <td className="mono">{rec.audit_id}</td>
                  <td className="mono">{rec.action}</td>
                  <td>
                    <strong className="mono">{rec.resource}</strong>
                  </td>
                  <td>
                    <span className={`cedar-verdict-pill ${rec.decision === "DENY" ? "deny" : "allow"}`}>
                      {rec.decision === "DENY" ? <ShieldAlertIcon size={12} /> : <ShieldCheckIcon size={12} />}
                      <span>{rec.decision}</span>
                    </span>
                  </td>
                  <td className="mono">{rec.policy_id}</td>
                  <td className="muted-sm">{rec.reason}</td>
                  <td className="muted-xs mono">{new Date(rec.created_at).toLocaleString()}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
