import { useState } from "react";
import type { AuditSummaryResponse } from "../types/cleartail";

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

  return (
    <div className="page-stack">
      <div className="page-header">
        <div>
          <h1>Cedar Policy Audit Ledger &amp; AWS Unit Economics</h1>
          <p className="muted-sm">
            GET <code>/v1/audit</code> · Immutable DynamoDB audit trail (<code>AUDIT#GLOBAL</code>)
            plus CloudWatch EMF latency &amp; per-flight cost metrics.
          </p>
        </div>
        <div className="header-actions">
          <span className="tag">{auditFromLiveApi ? "DYNAMODB LIVE" : auditSummary.metrics.source}</span>
          <button type="button" className="btn-secondary" onClick={onRefreshAudit}>
            Refresh Audit
          </button>
        </div>
      </div>

      <div className="kpi-strip">
        <div className="kpi-card">
          <span className="kpi-label">workflow-api Latency (p50 / p95)</span>
          <strong className="kpi-val">
            {auditSummary.metrics.workflow_p50_ms}ms / {auditSummary.metrics.workflow_p95_ms}ms
          </strong>
        </div>
        <div className="kpi-card">
          <span className="kpi-label">cascade-api Latency (p50)</span>
          <strong className="kpi-val">{auditSummary.metrics.cascade_p50_ms}ms</strong>
        </div>
        <div className="kpi-card">
          <span className="kpi-label">Cedar ALLOW / DENY</span>
          <strong className="kpi-val">
            <span className="text-allow">{auditSummary.metrics.cedar_allow_count} ALLOW</span> ·{" "}
            <span className="text-deny">{auditSummary.metrics.cedar_deny_count} DENY</span>
          </strong>
        </div>
        <div className="kpi-card success">
          <span className="kpi-label">Unit Cost / Tracked Flight</span>
          <strong className="kpi-val">
            ₹{auditSummary.metrics.cost_first_voice_inr.toFixed(2)} (cached ₹
            {auditSummary.metrics.cost_cached_voice_inr.toFixed(2)})
          </strong>
        </div>
      </div>

      <div className="panel-card">
        <div className="panel-head-row" style={{ marginBottom: 12 }}>
          <h3>DynamoDB Policy Decision Log ({records.length})</h3>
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
                    <strong>{rec.resource}</strong>
                  </td>
                  <td>
                    <span className={`status-pill ${rec.decision === "DENY" ? "deny" : "allow"}`}>
                      {rec.decision}
                    </span>
                  </td>
                  <td className="mono">{rec.policy_id}</td>
                  <td className="muted-sm">{rec.reason}</td>
                  <td className="muted-xs">{new Date(rec.created_at).toLocaleString()}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
