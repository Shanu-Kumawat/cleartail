"""Combined Cedar authorization + DynamoDB audit gate.

Owner: Person 3 (Strands Agent, Cedar & Polly Voice)

No ALLOW is returned to callers unless the audit row was successfully written.
If auditing an ALLOW fails, the outcome is downgraded to DENY with reason
`AUDIT_WRITE_FAILED` so no side effect can proceed unaudited.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from audit import AuditEntry, AuditRepository, normalize_hold_id, normalize_resource
from authorization import (
    ALLOW,
    DENY,
    AuthorizationDecision,
    CedarAuthorizer,
)

REASON_AUDIT_WRITE_FAILED = "AUDIT_WRITE_FAILED"


@dataclass(frozen=True)
class AuthorizationOutcome:
    decision: AuthorizationDecision
    audit_written: bool
    audit_error: str | None = None

    @property
    def allowed(self) -> bool:
        return self.decision.allowed

    def to_dict(self) -> dict[str, Any]:
        payload = self.decision.to_dict()
        payload["audit_written"] = self.audit_written
        if self.audit_error:
            payload["audit_error"] = self.audit_error
        return payload


class PolicyGate:
    """Authorizer + audit wrapper used by API handlers and tools."""

    def __init__(
        self,
        authorizer: CedarAuthorizer,
        audit_repository: AuditRepository,
    ) -> None:
        self._authorizer = authorizer
        self._audit_repository = audit_repository

    def view_flight_facts(
        self, resource_id: str, *, hold_id: str | None = None
    ) -> AuthorizationOutcome:
        return self._finish(
            self._authorizer.authorize_view_flight_facts(resource_id),
            hold_id=hold_id,
        )

    def recommend_switch(
        self,
        resource_id: str,
        *,
        hold_id: str | None = None,
        upstream_min_rvr_m: int,
        touches_lvp_hub: bool,
        fare_delta_inr: int,
        max_budget_inr: int,
        metar_age_min: int,
    ) -> AuthorizationOutcome:
        return self._finish(
            self._authorizer.authorize_recommend_switch(
                resource_id,
                upstream_min_rvr_m=upstream_min_rvr_m,
                touches_lvp_hub=touches_lvp_hub,
                fare_delta_inr=fare_delta_inr,
                max_budget_inr=max_budget_inr,
                metar_age_min=metar_age_min,
            ),
            hold_id=hold_id,
        )

    def notify_pickup_contact(
        self,
        resource_id: str,
        *,
        hold_id: str | None = None,
        family_alert_consent: bool,
        local_hour_ist: int,
        projected_delay_min: int,
    ) -> AuthorizationOutcome:
        return self._finish(
            self._authorizer.authorize_notify_pickup_contact(
                resource_id,
                family_alert_consent=family_alert_consent,
                local_hour_ist=local_hour_ist,
                projected_delay_min=projected_delay_min,
            ),
            hold_id=hold_id,
        )

    def workflow_finalize_rebook(
        self,
        resource_id: str,
        *,
        hold_id: str | None = None,
        verified_human_confirmation: bool,
    ) -> AuthorizationOutcome:
        """Server-side GateHold finalization only; never call from LLM tools."""

        return self._finish(
            self._authorizer.authorize_workflow_finalize_rebook(
                resource_id,
                verified_human_confirmation=verified_human_confirmation,
            ),
            hold_id=hold_id,
        )

    def _finish(
        self,
        decision: AuthorizationDecision,
        *,
        hold_id: str | None,
    ) -> AuthorizationOutcome:
        try:
            normalized_hold_id = normalize_hold_id(hold_id)
            entry = AuditEntry(
                hold_id=normalized_hold_id,
                action=decision.action,
                resource=normalize_resource(decision.resource_id),
                decision=decision.decision,
                policy_id=decision.policy_id,
                reason=decision.reason_code,
                engine=decision.engine,
            )
            self._audit_repository.write(entry)
        except Exception as exc:
            error = f"Audit write failed: {type(exc).__name__}"
            if decision.decision == ALLOW:
                denied = replace(
                    decision,
                    decision=DENY,
                    reason_code=REASON_AUDIT_WRITE_FAILED,
                    policy_id=None,
                    determining_policy_ids=(),
                    raw_determining_policy_ids=(),
                    error=error,
                )
                return AuthorizationOutcome(
                    decision=denied, audit_written=False, audit_error=error
                )
            return AuthorizationOutcome(
                decision=decision, audit_written=False, audit_error=error
            )
        return AuthorizationOutcome(decision=decision, audit_written=True)
