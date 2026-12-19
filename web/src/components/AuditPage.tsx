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
    (record) => decisionFilter === "ALL" || record.decision === decisionFilter
  );

  return (
    <div className="page-stack audit-page">
      <div className="page-header">
        <div>
          <h1>cedar audit ledger</h1>
          <p className="muted-sm">
            immutable policy decisions, workflow latency, and per-flight voice cost. every allow
            and deny is attributable to a cedar policy.
          </p>
        </div>
        <div className="header-actions">
          <span className="tag">{auditFromLiveApi ? "dynamodb live" : auditSummary.metrics.source}</span>
          <button type="button" className="btn-secondary" onClick={onRefreshAudit}>
            refresh audit
          </button>
        </div>
      </div>

      <div className="metric-ledger" aria-label="audit service metrics">
        <div>
          <span>workflow p50 / p95</span>
          <strong>{auditSummary.metrics.workflow_p50_ms}ms / {auditSummary.metrics.workflow_p95_ms}ms</strong>
        </div>
        <div>
          <span>cascade p50</span>
          <strong>{auditSummary.metrics.cascade_p50_ms}ms</strong>
        </div>
        <div>
          <span>cedar allow / deny</span>
          <strong>
            <span className="text-allow">{auditSummary.metrics.cedar_allow_count}</span>
            {" / "}
            <span className="text-deny">{auditSummary.metrics.cedar_deny_count}</span>
          </strong>
        </div>
        <div>
          <span>voice cost / flight</span>
          <strong>
            ₹{auditSummary.metrics.cost_first_voice_inr.toFixed(2)}
            <small> cached ₹{auditSummary.metrics.cost_cached_voice_inr.toFixed(2)}</small>
          </strong>
        </div>
      </div>

      <div className="ledger-toolbar">
        <span className="muted-xs">{records.length} policy decision records</span>
        <div className="filter-bar">
          {(["ALL", "ALLOW", "DENY"] as const).map((filter) => (
            <button
              key={filter}
              type="button"
              className={decisionFilter === filter ? "chip-filter active" : "chip-filter"}
              onClick={() => setDecisionFilter(filter)}
            >
              {filter.toLowerCase()}
            </button>
          ))}
        </div>
      </div>

      <div className="table-scroll audit-ledger-scroll">
        <table className="ops-table audit-ledger">
          <thead>
            <tr>
              <th>audit id</th>
              <th>action</th>
              <th>resource</th>
              <th>decision</th>
              <th>policy</th>
              <th>reason</th>
              <th>timestamp</th>
            </tr>
          </thead>
          <tbody>
            {records.map((record, index) => (
              <tr key={`${record.audit_id}-${index}`}>
                <td className="mono">{record.audit_id}</td>
                <td className="mono">{record.action}</td>
                <td><strong>{record.resource}</strong></td>
                <td>
                  <span className={`status-pill ${record.decision === "DENY" ? "deny" : "allow"}`}>
                    {record.decision}
                  </span>
                </td>
                <td className="mono">{record.policy_id}</td>
                <td className="muted-sm">{record.reason}</td>
                <td className="muted-xs">{new Date(record.created_at).toLocaleString()}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
