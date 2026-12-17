from __future__ import annotations

from typing import Any

from audit import ALLOW, DENY, INVALID_RESOURCE_LABEL, AuditEntry
from authorization import (
    ACTION_FINALIZE_REBOOK,
    ACTION_NOTIFY_PICKUP_CONTACT,
    ACTION_RECOMMEND_SWITCH,
    ACTION_VIEW_FLIGHT_FACTS,
    ENGINE_VERIFIED_PERMISSIONS,
    REASON_INVALID_INPUT,
    CedarAuthorizer,
)
from gate import REASON_AUDIT_WRITE_FAILED, AuthorizationOutcome, PolicyGate
from settings import Settings

POLICY_ID_MAP = {
    "raw-view": "permit-view-flight-facts",
    "raw-clean": "permit-clean-rebook",
    "raw-fog": "forbid-fog-tainted-rebook",
    "raw-consented-notify": "permit-consented-notify",
    "raw-verified-finalize": "permit-verified-finalize",
}


class FakeAuditRepository:
    def __init__(self, error: Exception | None = None) -> None:
        self.entries: list[AuditEntry] = []
        self.error = error

    def write(self, entry: AuditEntry) -> dict[str, Any]:
        self.entries.append(entry)
        if self.error is not None:
            raise self.error
        return {"ok": True}


class FakeAVPClient:
    def __init__(self, response: Any) -> None:
        self.response = response
        self.calls: list[dict[str, Any]] = []

    def is_authorized(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        return self.response


def _settings() -> Settings:
    return Settings(
        policy_store_id="store-123",
        region="ap-southeast-2",
        policy_id_map=POLICY_ID_MAP,
    )


def _allow(raw_policy_id: str) -> dict[str, Any]:
    return {
        "decision": ALLOW,
        "determiningPolicies": [{"policyId": raw_policy_id}],
        "errors": [],
    }


def _deny(raw_policy_id: str) -> dict[str, Any]:
    return {
        "decision": DENY,
        "determiningPolicies": [{"policyId": raw_policy_id}],
        "errors": [],
    }


def _gate(
    response: dict[str, Any],
    *,
    repo_error: Exception | None = None,
) -> tuple[PolicyGate, FakeAVPClient, FakeAuditRepository]:
    client = FakeAVPClient(response)
    repo = FakeAuditRepository(repo_error)
    gate = PolicyGate(CedarAuthorizer(client, _settings()), repo)
    return gate, client, repo


def _switch_kwargs(**overrides: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "upstream_min_rvr_m": 6000,
        "touches_lvp_hub": False,
        "fare_delta_inr": 2800,
        "max_budget_inr": 4500,
        "metar_age_min": 12,
    }
    values.update(overrides)
    return values


# ---------------------------------------------------------------------------
# Audit success paths
# ---------------------------------------------------------------------------


def test_allowed_recommendation_writes_exact_audit_entry() -> None:
    gate, _, repo = _gate(_allow("raw-clean"))

    outcome = gate.recommend_switch(
        "QP-1402@2026-12-18",
        hold_id="hold-123",
        **_switch_kwargs(),
    )

    assert isinstance(outcome, AuthorizationOutcome)
    assert outcome.allowed is True
    assert outcome.audit_written is True
    assert outcome.audit_error is None
    assert outcome.decision.action == ACTION_RECOMMEND_SWITCH
    assert outcome.decision.reason_code == "permit-clean-rebook"
    assert repo.entries == [
        AuditEntry(
            hold_id="hold-123",
            action="recommend_switch",
            resource="QP-1402@2026-12-18",
            decision=ALLOW,
            policy_id="permit-clean-rebook",
            reason="permit-clean-rebook",
            engine=ENGINE_VERIFIED_PERMISSIONS,
        )
    ]


def test_fog_denial_is_audited_with_forbid_policy_reason() -> None:
    gate, _, repo = _gate(_deny("raw-fog"))

    outcome = gate.recommend_switch(
        "6E-519@2026-12-18",
        hold_id="hold-456",
        **_switch_kwargs(
            upstream_min_rvr_m=175,
            touches_lvp_hub=True,
            fare_delta_inr=2000,
        ),
    )

    assert outcome.allowed is False
    assert outcome.decision.decision == DENY
    assert outcome.decision.reason_code == "forbid-fog-tainted-rebook"
    assert outcome.audit_written is True
    assert repo.entries == [
        AuditEntry(
            hold_id="hold-456",
            action="recommend_switch",
            resource="6E-519@2026-12-18",
            decision=DENY,
            policy_id="forbid-fog-tainted-rebook",
            reason="forbid-fog-tainted-rebook",
            engine=ENGINE_VERIFIED_PERMISSIONS,
        )
    ]


def test_missing_hold_id_audits_under_no_hold_bucket() -> None:
    gate, _, repo = _gate(_allow("raw-view"))

    outcome = gate.view_flight_facts("QP-1402@2026-12-18")

    assert outcome.allowed is True
    assert outcome.audit_written is True
    assert repo.entries[0].hold_id == "NO_HOLD"
    assert repo.entries[0].action == ACTION_VIEW_FLIGHT_FACTS


def test_notify_wrapper_audits_notify_action() -> None:
    gate, client, repo = _gate(_allow("raw-consented-notify"))

    outcome = gate.notify_pickup_contact(
        "QP-1402@2026-12-18",
        hold_id="hold-789",
        family_alert_consent=True,
        local_hour_ist=9,
        projected_delay_min=60,
    )

    assert outcome.allowed is True
    assert outcome.audit_written is True
    assert client.calls[0]["action"]["actionId"] == ACTION_NOTIFY_PICKUP_CONTACT
    assert repo.entries[0].action == ACTION_NOTIFY_PICKUP_CONTACT
    assert repo.entries[0].policy_id == "permit-consented-notify"


def test_workflow_finalize_wrapper_uses_gatehold_principal_and_audits() -> None:
    gate, client, repo = _gate(_allow("raw-verified-finalize"))

    outcome = gate.workflow_finalize_rebook(
        "QP-1402@2026-12-18",
        hold_id="hold-999",
        verified_human_confirmation=True,
    )

    assert outcome.allowed is True
    assert outcome.audit_written is True
    assert client.calls[0]["principal"] == {
        "entityType": "ClearTail::Workflow",
        "entityId": "gatehold",
    }
    assert repo.entries[0].action == ACTION_FINALIZE_REBOOK
    assert repo.entries[0].policy_id == "permit-verified-finalize"


def test_to_dict_includes_clean_audit_status() -> None:
    gate, _, _ = _gate(_allow("raw-clean"))
    outcome = gate.recommend_switch("QP-1402", **_switch_kwargs())

    payload = outcome.to_dict()

    assert payload["allowed"] is True
    assert payload["decision"] == ALLOW
    assert payload["audit_written"] is True
    assert "audit_error" not in payload


# ---------------------------------------------------------------------------
# Audit failure handling
# ---------------------------------------------------------------------------


def test_allow_is_downgraded_when_audit_write_fails() -> None:
    gate, _, repo = _gate(
        _allow("raw-clean"),
        repo_error=RuntimeError("secret table detail"),
    )

    outcome = gate.recommend_switch(
        "QP-1402@2026-12-18",
        hold_id="hold-123",
        **_switch_kwargs(),
    )

    assert len(repo.entries) == 1
    assert outcome.allowed is False
    assert outcome.decision.decision == DENY
    assert outcome.decision.reason_code == REASON_AUDIT_WRITE_FAILED
    assert outcome.decision.policy_id is None
    assert outcome.decision.determining_policy_ids == ()
    assert outcome.decision.raw_determining_policy_ids == ()
    assert outcome.decision.error == "Audit write failed: RuntimeError"
    assert outcome.audit_written is False
    assert outcome.audit_error == "Audit write failed: RuntimeError"
    assert "secret" not in (outcome.audit_error or "")

    payload = outcome.to_dict()
    assert payload["allowed"] is False
    assert payload["decision"] == DENY
    assert payload["reason_code"] == REASON_AUDIT_WRITE_FAILED
    assert payload["policy_id"] is None
    assert payload["determining_policy_ids"] == []
    assert payload["audit_written"] is False
    assert payload["audit_error"] == "Audit write failed: RuntimeError"


def test_deny_remains_deny_when_audit_write_fails_but_reports_failure() -> None:
    gate, _, repo = _gate(
        _deny("raw-fog"),
        repo_error=RuntimeError("table unavailable"),
    )

    outcome = gate.recommend_switch(
        "6E-519@2026-12-18",
        hold_id="hold-456",
        **_switch_kwargs(
            upstream_min_rvr_m=175,
            touches_lvp_hub=True,
            fare_delta_inr=2000,
        ),
    )

    assert len(repo.entries) == 1
    assert outcome.allowed is False
    assert outcome.decision.reason_code == "forbid-fog-tainted-rebook"
    assert outcome.decision.policy_id == "forbid-fog-tainted-rebook"
    assert outcome.decision.error is None
    assert outcome.audit_written is False
    assert outcome.audit_error == "Audit write failed: RuntimeError"


def test_invalid_hold_id_downgrades_allow_without_writing_audit() -> None:
    gate, _, repo = _gate(_allow("raw-clean"))

    outcome = gate.recommend_switch(
        "QP-1402",
        hold_id=" hold-123",
        **_switch_kwargs(),
    )

    assert repo.entries == []
    assert outcome.allowed is False
    assert outcome.decision.decision == DENY
    assert outcome.decision.reason_code == REASON_AUDIT_WRITE_FAILED
    assert outcome.decision.policy_id is None
    assert outcome.decision.error == "Audit write failed: ValueError"
    assert outcome.audit_written is False


def test_invalid_hold_id_keeps_deny_without_writing_audit() -> None:
    gate, _, repo = _gate(_deny("raw-fog"))

    outcome = gate.recommend_switch(
        "6E-519",
        hold_id="hold\n456",
        **_switch_kwargs(
            upstream_min_rvr_m=175,
            touches_lvp_hub=True,
            fare_delta_inr=2000,
        ),
    )

    assert repo.entries == []
    assert outcome.allowed is False
    assert outcome.decision.reason_code == "forbid-fog-tainted-rebook"
    assert outcome.audit_written is False
    assert outcome.audit_error == "Audit write failed: ValueError"


# ---------------------------------------------------------------------------
# Malformed request identifiers are still audited
# ---------------------------------------------------------------------------


def test_malformed_resource_is_denied_without_engine_call_and_audited_safely() -> None:
    gate, client, repo = _gate(_allow("raw-view"))

    outcome = gate.view_flight_facts(" QP-1402", hold_id="hold-123")

    assert client.calls == []
    assert outcome.allowed is False
    assert outcome.decision.reason_code == REASON_INVALID_INPUT
    assert outcome.audit_written is True
    assert repo.entries == [
        AuditEntry(
            hold_id="hold-123",
            action="view_flight_facts",
            resource=INVALID_RESOURCE_LABEL,
            decision=DENY,
            policy_id=None,
            reason=REASON_INVALID_INPUT,
            engine=ENGINE_VERIFIED_PERMISSIONS,
        )
    ]


def test_non_string_resource_is_audited_with_invalid_label() -> None:
    gate, client, repo = _gate(_allow("raw-view"))

    outcome = gate.view_flight_facts(123, hold_id="hold-123")  # type: ignore[arg-type]

    assert client.calls == []
    assert outcome.allowed is False
    assert outcome.audit_written is True
    assert repo.entries[0].resource == INVALID_RESOURCE_LABEL
    assert outcome.decision.resource_id == ""
