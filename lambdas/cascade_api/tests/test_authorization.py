from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from authorization import (
    ACTION_FINALIZE_REBOOK,
    ACTION_NOTIFY_PICKUP_CONTACT,
    ACTION_RECOMMEND_SWITCH,
    ACTION_VIEW_FLIGHT_FACTS,
    ALLOW,
    DENY,
    ENGINE_VERIFIED_PERMISSIONS,
    REASON_DEFAULT_DENY,
    REASON_INVALID_INPUT,
    REASON_POLICY_ENGINE_ERROR,
    REASON_POLICY_ENGINE_RESPONSE_INVALID,
    REASON_POLICY_STORE_NOT_CONFIGURED,
    CedarAuthorizer,
)
from settings import Settings

_UNSET = object()

POLICY_ID_MAP = {
    "raw-view": "permit-view-flight-facts",
    "raw-clean": "permit-clean-rebook",
    "raw-fog": "forbid-fog-tainted-rebook",
    "raw-over-budget": "forbid-over-budget-switch",
    "raw-consented-notify": "permit-consented-notify",
    "raw-unconsented": "forbid-unconsented-family-alert",
    "raw-quiet": "forbid-quiet-hours-alert",
    "raw-stale": "forbid-stale-metar-advice",
    "raw-verified-finalize": "permit-verified-finalize",
    "raw-human-confirm": "require-human-confirm-rebook",
}


class FakeAVPClient:
    def __init__(self, response: Any = _UNSET, error: Exception | None = None) -> None:
        self.response = (
            {"decision": DENY, "determiningPolicies": [], "errors": []}
            if response is _UNSET
            else response
        )
        self.error = error
        self.calls: list[dict[str, Any]] = []

    def is_authorized(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return self.response


class FakeClientError(Exception):
    def __init__(self, code: str = "AccessDeniedException") -> None:
        super().__init__("sensitive backend detail that must not leak")
        self.response = {
            "Error": {
                "Code": code,
                "Message": "sensitive backend detail that must not leak",
            }
        }


def _settings(**overrides: Any) -> Settings:
    base = Settings(
        policy_store_id="store-123",
        region="ap-southeast-2",
        table_name="table-123",
        audio_bucket="bucket-123",
        alerts_topic_arn="arn:aws:sns:ap-southeast-2:123:alerts",
        policy_id_map=POLICY_ID_MAP,
    )
    return replace(base, **overrides)


def _allow(raw_policy_id: str) -> dict[str, Any]:
    return {
        "decision": ALLOW,
        "determiningPolicies": [{"policyId": raw_policy_id}],
        "errors": [],
    }


def _deny(*raw_policy_ids: str) -> dict[str, Any]:
    return {
        "decision": DENY,
        "determiningPolicies": [{"policyId": raw} for raw in raw_policy_ids],
        "errors": [],
    }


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


def _notify_kwargs(**overrides: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "family_alert_consent": True,
        "local_hour_ist": 9,
        "projected_delay_min": 60,
    }
    values.update(overrides)
    return values


# ---------------------------------------------------------------------------
# Request shape and decision mapping
# ---------------------------------------------------------------------------


def test_recommend_switch_builds_exact_verified_permissions_request() -> None:
    client = FakeAVPClient(_allow("raw-clean"))
    authorizer = CedarAuthorizer(client, _settings())

    decision = authorizer.authorize_recommend_switch(
        "QP-1402@2026-12-18", **_switch_kwargs()
    )

    assert client.calls == [
        {
            "policyStoreId": "store-123",
            "principal": {
                "entityType": "ClearTail::Agent",
                "entityId": "cleartail-copilot",
            },
            "action": {
                "actionType": "ClearTail::Action",
                "actionId": "recommend_switch",
            },
            "resource": {
                "entityType": "ClearTail::FlightOption",
                "entityId": "QP-1402@2026-12-18",
            },
            "context": {
                "contextMap": {
                    "max_budget_inr": {"long": 4500},
                    "metar_age_min": {"long": 12},
                }
            },
            "entities": {
                "entityList": [
                    {
                        "identifier": {
                            "entityType": "ClearTail::Agent",
                            "entityId": "cleartail-copilot",
                        },
                        "attributes": {},
                    },
                    {
                        "identifier": {
                            "entityType": "ClearTail::FlightOption",
                            "entityId": "QP-1402@2026-12-18",
                        },
                        "attributes": {
                            "upstream_min_rvr_m": {"long": 6000},
                            "touches_lvp_hub": {"boolean": False},
                            "fare_delta_inr": {"long": 2800},
                        },
                    },
                ]
            },
        }
    ]
    assert decision.decision == ALLOW
    assert decision.allowed is True
    assert decision.action == ACTION_RECOMMEND_SWITCH
    assert decision.resource_id == "QP-1402@2026-12-18"
    assert decision.reason_code == "permit-clean-rebook"
    assert decision.policy_id == "permit-clean-rebook"
    assert decision.determining_policy_ids == ("permit-clean-rebook",)
    assert decision.raw_determining_policy_ids == ("raw-clean",)
    assert decision.engine == ENGINE_VERIFIED_PERMISSIONS
    assert decision.error is None


def test_fog_tainted_deny_maps_to_logical_forbid_policy() -> None:
    client = FakeAVPClient(_deny("raw-fog"))
    authorizer = CedarAuthorizer(client, _settings())

    decision = authorizer.authorize_recommend_switch(
        "6E-519@2026-12-18",
        **_switch_kwargs(
            upstream_min_rvr_m=175,
            touches_lvp_hub=True,
            fare_delta_inr=2000,
        ),
    )

    assert decision.decision == DENY
    assert decision.allowed is False
    assert decision.reason_code == "forbid-fog-tainted-rebook"
    assert decision.policy_id == "forbid-fog-tainted-rebook"
    assert decision.determining_policy_ids == ("forbid-fog-tainted-rebook",)
    assert decision.raw_determining_policy_ids == ("raw-fog",)
    assert decision.error is None


def test_notify_pickup_contact_sends_context_without_resource_attributes() -> None:
    client = FakeAVPClient(_allow("raw-consented-notify"))
    authorizer = CedarAuthorizer(client, _settings())

    decision = authorizer.authorize_notify_pickup_contact(
        "QP-1402@2026-12-18",
        **_notify_kwargs(local_hour_ist=6, projected_delay_min=121),
    )

    call = client.calls[0]
    assert call["principal"] == {
        "entityType": "ClearTail::Agent",
        "entityId": "cleartail-copilot",
    }
    assert call["action"] == {
        "actionType": "ClearTail::Action",
        "actionId": "notify_pickup_contact",
    }
    assert call["resource"] == {
        "entityType": "ClearTail::FlightOption",
        "entityId": "QP-1402@2026-12-18",
    }
    assert call["context"] == {
        "contextMap": {
            "family_alert_consent": {"boolean": True},
            "local_hour_ist": {"long": 6},
            "projected_delay_min": {"long": 121},
        }
    }
    assert call["entities"] == {
        "entityList": [
            {
                "identifier": {
                    "entityType": "ClearTail::Agent",
                    "entityId": "cleartail-copilot",
                },
                "attributes": {},
            }
        ]
    }
    assert decision.allowed is True
    assert decision.reason_code == "permit-consented-notify"


def test_notify_deny_maps_forbid_policy() -> None:
    client = FakeAVPClient(_deny("raw-unconsented", "raw-quiet"))
    authorizer = CedarAuthorizer(client, _settings())

    decision = authorizer.authorize_notify_pickup_contact(
        "QP-1402@2026-12-18",
        **_notify_kwargs(
            family_alert_consent=False,
            local_hour_ist=6,
            projected_delay_min=60,
        ),
    )

    assert decision.allowed is False
    assert decision.decision == DENY
    assert decision.determining_policy_ids == (
        "forbid-quiet-hours-alert",
        "forbid-unconsented-family-alert",
    )
    assert decision.policy_id == "forbid-quiet-hours-alert"
    assert decision.reason_code == "forbid-quiet-hours-alert"


def test_view_flight_facts_sends_empty_context() -> None:
    client = FakeAVPClient(_allow("raw-view"))
    authorizer = CedarAuthorizer(client, _settings())

    decision = authorizer.authorize_view_flight_facts("QP-1402@2026-12-18")

    call = client.calls[0]
    assert call["action"] == {
        "actionType": "ClearTail::Action",
        "actionId": "view_flight_facts",
    }
    assert call["context"] == {"contextMap": {}}
    assert len(call["entities"]["entityList"]) == 1
    assert decision.allowed is True
    assert decision.policy_id == "permit-view-flight-facts"


def test_workflow_finalize_uses_server_principal_and_maps_allow() -> None:
    client = FakeAVPClient(_allow("raw-verified-finalize"))
    authorizer = CedarAuthorizer(client, _settings())

    decision = authorizer.authorize_workflow_finalize_rebook(
        "QP-1402@2026-12-18",
        verified_human_confirmation=True,
    )

    call = client.calls[0]
    assert call["principal"] == {
        "entityType": "ClearTail::Workflow",
        "entityId": "gatehold",
    }
    assert call["action"] == {
        "actionType": "ClearTail::Action",
        "actionId": "finalize_rebook",
    }
    assert call["context"] == {
        "contextMap": {"human_confirmation_verified": {"boolean": True}}
    }
    assert decision.allowed is True
    assert decision.reason_code == "permit-verified-finalize"


def test_workflow_finalize_denied_when_confirmation_not_verified() -> None:
    client = FakeAVPClient(_deny("raw-human-confirm"))
    authorizer = CedarAuthorizer(client, _settings())

    decision = authorizer.authorize_workflow_finalize_rebook(
        "QP-1402@2026-12-18",
        verified_human_confirmation=False,
    )

    assert decision.allowed is False
    assert decision.reason_code == "require-human-confirm-rebook"
    assert decision.policy_id == "require-human-confirm-rebook"


def test_unknown_raw_policy_id_falls_back_to_raw_id() -> None:
    client = FakeAVPClient(_deny("raw-generated-id-unknown"))
    authorizer = CedarAuthorizer(client, _settings())

    decision = authorizer.authorize_view_flight_facts("QP-1402")

    assert decision.allowed is False
    assert decision.policy_id == "raw-generated-id-unknown"
    assert decision.reason_code == "raw-generated-id-unknown"


def test_decision_to_dict_is_json_friendly() -> None:
    client = FakeAVPClient(_allow("raw-clean"))
    authorizer = CedarAuthorizer(client, _settings())
    decision = authorizer.authorize_recommend_switch("QP-1402", **_switch_kwargs())

    payload = decision.to_dict()
    assert payload == {
        "decision": ALLOW,
        "allowed": True,
        "action": ACTION_RECOMMEND_SWITCH,
        "resource_id": "QP-1402",
        "reason_code": "permit-clean-rebook",
        "policy_id": "permit-clean-rebook",
        "determining_policy_ids": ["permit-clean-rebook"],
        "engine": ENGINE_VERIFIED_PERMISSIONS,
        "error": None,
    }


# ---------------------------------------------------------------------------
# Fail-closed configuration, input validation and engine errors
# ---------------------------------------------------------------------------


def test_missing_policy_store_fails_closed_without_calling_engine() -> None:
    client = FakeAVPClient(_allow("raw-view"))
    authorizer = CedarAuthorizer(client, _settings(policy_store_id=""))

    decision = authorizer.authorize_view_flight_facts("QP-1402")

    assert decision.allowed is False
    assert decision.decision == DENY
    assert decision.reason_code == REASON_POLICY_STORE_NOT_CONFIGURED
    assert decision.policy_id is None
    assert client.calls == []


@pytest.mark.parametrize(
    "resource_id",
    ["", "   ", " QP-1402", "QP-1402 ", "QP\n1402", "x" * 257, 123, None],
)
def test_invalid_resource_id_fails_closed_without_calling_engine(
    resource_id: Any,
) -> None:
    client = FakeAVPClient(_allow("raw-view"))
    authorizer = CedarAuthorizer(client, _settings())

    decision = authorizer.authorize_view_flight_facts(resource_id)

    assert decision.allowed is False
    assert decision.reason_code == REASON_INVALID_INPUT
    assert decision.policy_id is None
    assert decision.error
    assert client.calls == []


@pytest.mark.parametrize(
    "overrides",
    [
        {"upstream_min_rvr_m": -1},
        {"upstream_min_rvr_m": True},
        {"upstream_min_rvr_m": "6000"},
        {"upstream_min_rvr_m": 6000.0},
        {"touches_lvp_hub": 1},
        {"touches_lvp_hub": "false"},
        {"touches_lvp_hub": None},
        {"fare_delta_inr": -1},
        {"fare_delta_inr": 2800.5},
        {"max_budget_inr": None},
        {"max_budget_inr": "4500"},
        {"metar_age_min": -1},
        {"metar_age_min": False},
    ],
)
def test_invalid_switch_input_fails_closed_without_calling_engine(
    overrides: dict[str, Any],
) -> None:
    client = FakeAVPClient(_allow("raw-clean"))
    authorizer = CedarAuthorizer(client, _settings())

    decision = authorizer.authorize_recommend_switch(
        "QP-1402", **_switch_kwargs(**overrides)
    )

    assert decision.allowed is False
    assert decision.decision == DENY
    assert decision.reason_code == REASON_INVALID_INPUT
    assert decision.policy_id is None
    assert decision.error
    assert client.calls == []


@pytest.mark.parametrize(
    "overrides",
    [
        {"family_alert_consent": "true"},
        {"family_alert_consent": 1},
        {"local_hour_ist": -1},
        {"local_hour_ist": 24},
        {"local_hour_ist": "9"},
        {"local_hour_ist": True},
        {"projected_delay_min": -1},
        {"projected_delay_min": 60.5},
    ],
)
def test_invalid_notification_input_fails_closed_without_calling_engine(
    overrides: dict[str, Any],
) -> None:
    client = FakeAVPClient(_allow("raw-consented-notify"))
    authorizer = CedarAuthorizer(client, _settings())

    decision = authorizer.authorize_notify_pickup_contact(
        "QP-1402", **_notify_kwargs(**overrides)
    )

    assert decision.allowed is False
    assert decision.reason_code == REASON_INVALID_INPUT
    assert decision.error
    assert client.calls == []


@pytest.mark.parametrize("bad_value", ["true", 1, None, []])
def test_invalid_finalize_confirmation_fails_closed_without_calling_engine(
    bad_value: Any,
) -> None:
    client = FakeAVPClient(_allow("raw-verified-finalize"))
    authorizer = CedarAuthorizer(client, _settings())

    decision = authorizer.authorize_workflow_finalize_rebook(
        "QP-1402", verified_human_confirmation=bad_value
    )

    assert decision.allowed is False
    assert decision.reason_code == REASON_INVALID_INPUT
    assert decision.action == ACTION_FINALIZE_REBOOK
    assert client.calls == []


def test_generic_sdk_exception_fails_closed_without_leaking_message() -> None:
    client = FakeAVPClient(error=RuntimeError("secret ARN or prompt contents"))
    authorizer = CedarAuthorizer(client, _settings())

    decision = authorizer.authorize_view_flight_facts("QP-1402")

    assert decision.allowed is False
    assert decision.reason_code == REASON_POLICY_ENGINE_ERROR
    assert decision.policy_id is None
    assert decision.error == "Verified Permissions call failed: RuntimeError"
    assert "secret" not in (decision.error or "")


def test_client_error_code_is_exposed_but_not_message() -> None:
    client = FakeAVPClient(error=FakeClientError())
    authorizer = CedarAuthorizer(client, _settings())

    decision = authorizer.authorize_view_flight_facts("QP-1402")

    assert decision.allowed is False
    assert decision.reason_code == REASON_POLICY_ENGINE_ERROR
    assert decision.error == "Verified Permissions call failed: AccessDeniedException"
    assert "sensitive" not in (decision.error or "")


def test_timeout_like_exception_fails_closed() -> None:
    client = FakeAVPClient(error=TimeoutError("read timed out"))
    authorizer = CedarAuthorizer(client, _settings())

    decision = authorizer.authorize_recommend_switch("QP-1402", **_switch_kwargs())

    assert decision.allowed is False
    assert decision.reason_code == REASON_POLICY_ENGINE_ERROR
    assert decision.error == "Verified Permissions call failed: TimeoutError"


@pytest.mark.parametrize(
    "response",
    [
        None,
        "ALLOW",
        [],
        {},
        {"decision": "MAYBE", "determiningPolicies": []},
        {"decision": "allow", "determiningPolicies": [{"policyId": "raw-clean"}]},
        {"decision": ALLOW, "determiningPolicies": []},
        {"decision": ALLOW, "determiningPolicies": None},
        {"decision": ALLOW, "determiningPolicies": "raw-clean"},
        {"decision": ALLOW, "determiningPolicies": [{}]},
        {"decision": ALLOW, "determiningPolicies": [{"policyId": ""}]},
        {"decision": ALLOW, "determiningPolicies": [{"policyId": 123}]},
        {
            "decision": ALLOW,
            "determiningPolicies": [{"policyId": "raw-clean"}],
            "errors": [{"errorDescription": "something failed"}],
        },
        {
            "decision": DENY,
            "determiningPolicies": [],
            "errors": [{"errorDescription": "something failed"}],
        },
        {
            "decision": DENY,
            "determiningPolicies": [],
            "errors": "not-a-list",
        },
    ],
)
def test_malformed_or_error_responses_fail_closed(response: Any) -> None:
    client = FakeAVPClient(response)
    authorizer = CedarAuthorizer(client, _settings())

    decision = authorizer.authorize_view_flight_facts("QP-1402")

    assert decision.allowed is False
    assert decision.decision == DENY
    assert decision.reason_code == REASON_POLICY_ENGINE_RESPONSE_INVALID
    assert decision.policy_id is None
    assert decision.error


def test_default_deny_without_determining_policy() -> None:
    client = FakeAVPClient({"decision": DENY, "determiningPolicies": [], "errors": []})
    authorizer = CedarAuthorizer(client, _settings())

    decision = authorizer.authorize_view_flight_facts("QP-1402")

    assert decision.allowed is False
    assert decision.decision == DENY
    assert decision.reason_code == REASON_DEFAULT_DENY
    assert decision.policy_id is None
    assert decision.determining_policy_ids == ()
    assert decision.error is None


def test_none_errors_and_missing_determining_policies_are_tolerated() -> None:
    client = FakeAVPClient({"decision": DENY, "errors": None})
    authorizer = CedarAuthorizer(client, _settings())

    decision = authorizer.authorize_view_flight_facts("QP-1402")

    assert decision.allowed is False
    assert decision.reason_code == REASON_DEFAULT_DENY


def test_empty_response_errors_list_is_valid() -> None:
    client = FakeAVPClient(
        {
            "decision": ALLOW,
            "determiningPolicies": [{"policyId": "raw-clean"}],
            "errors": [],
        }
    )
    authorizer = CedarAuthorizer(client, _settings())

    decision = authorizer.authorize_recommend_switch("QP-1402", **_switch_kwargs())

    assert decision.allowed is True
    assert decision.reason_code == "permit-clean-rebook"
