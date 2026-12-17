"""Local Cedar policy tests for ClearTail's Person 3 guardrails.

Owner: Person 3 (Strands Agent, Cedar & Polly Voice)

These tests evaluate `policies/cleartail.cedar` against `policies/schema.json`
using cedarpy (the local Cedar engine). They do NOT require AWS credentials.
Verified Permissions behavior is tested separately once the policy store is
provisioned by Person 2.

Entity/action UIDs use the `ClearTail::` namespace so these policies match the
live Verified Permissions policy store and GateHold workflow request shape:
switch facts live on ClearTail::FlightOption resource attributes, while budget,
METAR freshness, consent and quiet-hour facts live in action context.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import cedarpy
import pytest

POLICIES_DIR = Path(__file__).resolve().parents[1]
POLICY_FILE = POLICIES_DIR / "cleartail.cedar"
SCHEMA_FILE = POLICIES_DIR / "schema.json"
CASES_FILE = Path(__file__).resolve().parent / "fixtures" / "switch_cases.json"

COPILOT_PRINCIPAL = 'ClearTail::Agent::"cleartail-copilot"'
GATEHOLD_PRINCIPAL = 'ClearTail::Workflow::"gatehold"'
VIEW_ACTION = 'ClearTail::Action::"view_flight_facts"'
RECOMMEND_ACTION = 'ClearTail::Action::"recommend_switch"'
NOTIFY_ACTION = 'ClearTail::Action::"notify_pickup_contact"'
FINALIZE_ACTION = 'ClearTail::Action::"finalize_rebook"'
DEFAULT_RESOURCE_ID = "candidate-1"

EXPECTED_POLICY_IDS = (
    "permit-view-flight-facts",
    "permit-clean-rebook",
    "permit-consented-notify",
    "permit-verified-finalize",
    "forbid-fog-tainted-rebook",
    "forbid-over-budget-switch",
    "require-human-confirm-rebook",
    "forbid-unconsented-family-alert",
    "forbid-quiet-hours-alert",
    "forbid-stale-metar-advice",
)


@pytest.fixture(scope="module")
def schema() -> dict[str, Any]:
    return json.loads(SCHEMA_FILE.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def policy_text() -> str:
    return POLICY_FILE.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def policy_set(policy_text: str) -> cedarpy.PolicySet:
    return cedarpy.PolicySet.from_str(policy_text)


@pytest.fixture(scope="module")
def schema_handle(schema: dict[str, Any]) -> cedarpy.Schema:
    return cedarpy.Schema.from_json_str(json.dumps(schema))


@pytest.fixture(scope="module")
def fixture_data() -> dict[str, Any]:
    return json.loads(CASES_FILE.read_text(encoding="utf-8"))


@pytest.fixture
def clean_context(fixture_data: dict[str, Any]) -> dict[str, Any]:
    case = fixture_data["cases"]["vabb_clean_allow_recommendation_only"]
    return copy.deepcopy(case["context"])


@pytest.fixture
def clean_resource_attributes(fixture_data: dict[str, Any]) -> dict[str, Any]:
    case = fixture_data["cases"]["vabb_clean_allow_recommendation_only"]
    return copy.deepcopy(case["resource_attributes"])


@pytest.fixture
def clean_notify_context() -> dict[str, Any]:
    return {
        "family_alert_consent": True,
        "local_hour_ist": 9,
        "projected_delay_min": 60,
    }


def _entity_from_uid(uid: str) -> dict[str, Any]:
    entity_type, _, entity_id = uid.rpartition("::")
    return {
        "uid": {"type": entity_type, "id": entity_id.strip('"')},
        "attrs": {},
        "parents": [],
    }


def _flight_entity(resource_id: str, attrs: dict[str, Any]) -> dict[str, Any]:
    return {
        "uid": {"type": "ClearTail::FlightOption", "id": resource_id},
        "attrs": dict(attrs),
        "parents": [],
    }


def _authorize(
    *,
    policy_set: cedarpy.PolicySet,
    schema_handle: cedarpy.Schema,
    context: dict[str, Any],
    resource_attributes: dict[str, Any] | None = None,
    action: str = RECOMMEND_ACTION,
    principal: str = COPILOT_PRINCIPAL,
    resource_id: str = DEFAULT_RESOURCE_ID,
    resource: str | None = None,
) -> cedarpy.AuthzResult:
    request_resource = (
        resource
        if resource is not None
        else f'ClearTail::FlightOption::"{resource_id}"'
    )
    entities = [_entity_from_uid(principal)]
    if resource_attributes is not None:
        entities.append(_flight_entity(resource_id, resource_attributes))
    request = {
        "principal": principal,
        "action": action,
        "resource": request_resource,
        "context": context,
    }
    return cedarpy.is_authorized(request, policy_set, entities, schema_handle)


def _determining_policies(result: cedarpy.AuthzResult) -> list[str]:
    return sorted(result.diagnostics.id_annotations_by_reason.values())


# ---------------------------------------------------------------------------
# Policy set / schema integrity
# ---------------------------------------------------------------------------


def test_schema_and_policies_validate(policy_text: str, schema: dict[str, Any]) -> None:
    validation = cedarpy.validate_policies(policy_text, schema)
    assert validation.validation_passed is True
    assert validation.errors == []


def test_policy_set_has_narrow_permits_and_six_guardrail_forbids(
    policy_text: str,
) -> None:
    assert policy_text.count("permit (") == 4
    assert policy_text.count("forbid (") == 6
    assert "action in [" not in policy_text
    for policy_id in EXPECTED_POLICY_IDS:
        assert f'@id("{policy_id}")' in policy_text


def test_fixture_is_labelled_provisional(fixture_data: dict[str, Any]) -> None:
    assert fixture_data["fixture_status"] == "PROVISIONAL_CONTRACT_FIXTURE"
    for case in fixture_data["cases"].values():
        assert case["label"] == "REPLAY"


# ---------------------------------------------------------------------------
# Scenario A / B and switch guardrails
# ---------------------------------------------------------------------------


def test_vilk_fog_tainted_alternative_is_denied(
    policy_set: cedarpy.PolicySet,
    schema_handle: cedarpy.Schema,
    fixture_data: dict[str, Any],
) -> None:
    case = fixture_data["cases"]["vilk_fog_tainted_deny"]
    result = _authorize(
        policy_set=policy_set,
        schema_handle=schema_handle,
        context=case["context"],
        resource_attributes=case["resource_attributes"],
        resource_id=case["resource_id"],
    )
    assert result.allowed is False
    assert result.decision == cedarpy.Decision.Deny
    assert _determining_policies(result) == [case["expected_determining_policy"]]
    assert result.diagnostics.errors == []


def test_vabb_clean_alternative_is_allowed_for_recommendation_only(
    policy_set: cedarpy.PolicySet,
    schema_handle: cedarpy.Schema,
    fixture_data: dict[str, Any],
) -> None:
    case = fixture_data["cases"]["vabb_clean_allow_recommendation_only"]
    result = _authorize(
        policy_set=policy_set,
        schema_handle=schema_handle,
        context=case["context"],
        resource_attributes=case["resource_attributes"],
        resource_id=case["resource_id"],
    )
    assert result.allowed is True
    assert result.decision == cedarpy.Decision.Allow
    assert _determining_policies(result) == [case["expected_determining_policy"]]
    assert result.diagnostics.errors == []


@pytest.mark.parametrize(
    ("rvr_m", "expected_allowed", "expected_policy"),
    [
        (6000, True, "permit-clean-rebook"),
        (550, True, "permit-clean-rebook"),
        (549, False, "forbid-fog-tainted-rebook"),
        (175, False, "forbid-fog-tainted-rebook"),
        (0, False, "forbid-fog-tainted-rebook"),
    ],
)
def test_fog_rvr_threshold_boundary(
    policy_set: cedarpy.PolicySet,
    schema_handle: cedarpy.Schema,
    clean_context: dict[str, Any],
    clean_resource_attributes: dict[str, Any],
    rvr_m: int,
    expected_allowed: bool,
    expected_policy: str,
) -> None:
    attrs = {**clean_resource_attributes, "upstream_min_rvr_m": rvr_m}
    result = _authorize(
        policy_set=policy_set,
        schema_handle=schema_handle,
        context=clean_context,
        resource_attributes=attrs,
    )
    assert result.allowed is expected_allowed
    assert _determining_policies(result) == [expected_policy]


def test_touches_lvp_hub_true_is_denied_even_with_high_rvr(
    policy_set: cedarpy.PolicySet,
    schema_handle: cedarpy.Schema,
    clean_context: dict[str, Any],
    clean_resource_attributes: dict[str, Any],
) -> None:
    attrs = {**clean_resource_attributes, "touches_lvp_hub": True}
    result = _authorize(
        policy_set=policy_set,
        schema_handle=schema_handle,
        context=clean_context,
        resource_attributes=attrs,
    )
    assert result.allowed is False
    assert result.decision == cedarpy.Decision.Deny
    assert _determining_policies(result) == ["forbid-fog-tainted-rebook"]


@pytest.mark.parametrize(
    ("fare_delta_inr", "expected_allowed", "expected_policy"),
    [
        (4500, True, "permit-clean-rebook"),
        (4501, False, "forbid-over-budget-switch"),
        (999999, False, "forbid-over-budget-switch"),
    ],
)
def test_fare_budget_boundary(
    policy_set: cedarpy.PolicySet,
    schema_handle: cedarpy.Schema,
    clean_context: dict[str, Any],
    clean_resource_attributes: dict[str, Any],
    fare_delta_inr: int,
    expected_allowed: bool,
    expected_policy: str,
) -> None:
    attrs = {**clean_resource_attributes, "fare_delta_inr": fare_delta_inr}
    result = _authorize(
        policy_set=policy_set,
        schema_handle=schema_handle,
        context=clean_context,
        resource_attributes=attrs,
    )
    assert result.allowed is expected_allowed
    assert _determining_policies(result) == [expected_policy]


@pytest.mark.parametrize(
    ("metar_age_min", "expected_allowed", "expected_policy"),
    [
        (0, True, "permit-clean-rebook"),
        (90, True, "permit-clean-rebook"),
        (91, False, "forbid-stale-metar-advice"),
        (180, False, "forbid-stale-metar-advice"),
    ],
)
def test_stale_metar_advice_is_denied_with_explicit_policy(
    policy_set: cedarpy.PolicySet,
    schema_handle: cedarpy.Schema,
    clean_context: dict[str, Any],
    clean_resource_attributes: dict[str, Any],
    metar_age_min: int,
    expected_allowed: bool,
    expected_policy: str,
) -> None:
    context = {**clean_context, "metar_age_min": metar_age_min}
    result = _authorize(
        policy_set=policy_set,
        schema_handle=schema_handle,
        context=context,
        resource_attributes=clean_resource_attributes,
    )
    assert result.allowed is expected_allowed
    assert _determining_policies(result) == [expected_policy]


@pytest.mark.parametrize(
    ("location", "missing_field"),
    [
        ("resource", "upstream_min_rvr_m"),
        ("resource", "touches_lvp_hub"),
        ("resource", "fare_delta_inr"),
        ("context", "max_budget_inr"),
        ("context", "metar_age_min"),
    ],
)
def test_missing_required_switch_field_fails_closed(
    policy_set: cedarpy.PolicySet,
    schema_handle: cedarpy.Schema,
    clean_context: dict[str, Any],
    clean_resource_attributes: dict[str, Any],
    location: str,
    missing_field: str,
) -> None:
    context = {**clean_context}
    attrs = {**clean_resource_attributes}
    (attrs if location == "resource" else context).pop(missing_field)
    result = _authorize(
        policy_set=policy_set,
        schema_handle=schema_handle,
        context=context,
        resource_attributes=attrs,
    )
    assert result.allowed is False
    assert result.decision == cedarpy.Decision.NoDecision
    assert _determining_policies(result) == []
    assert result.diagnostics.errors


@pytest.mark.parametrize(
    ("location", "field", "bad_value"),
    [
        ("resource", "upstream_min_rvr_m", "6000"),
        ("resource", "touches_lvp_hub", "false"),
        ("resource", "fare_delta_inr", "2800"),
        ("context", "max_budget_inr", None),
        ("context", "metar_age_min", True),
    ],
)
def test_invalid_switch_field_type_fails_closed(
    policy_set: cedarpy.PolicySet,
    schema_handle: cedarpy.Schema,
    clean_context: dict[str, Any],
    clean_resource_attributes: dict[str, Any],
    location: str,
    field: str,
    bad_value: Any,
) -> None:
    context = {**clean_context}
    attrs = {**clean_resource_attributes}
    (attrs if location == "resource" else context)[field] = bad_value
    result = _authorize(
        policy_set=policy_set,
        schema_handle=schema_handle,
        context=context,
        resource_attributes=attrs,
    )
    assert result.allowed is False
    assert _determining_policies(result) == []
    assert result.diagnostics.errors


@pytest.mark.parametrize(
    ("location", "field", "bad_value"),
    [
        ("resource", "upstream_min_rvr_m", -1),
        ("resource", "fare_delta_inr", -1),
        ("context", "max_budget_inr", -1),
        ("context", "metar_age_min", -1),
    ],
)
def test_negative_switch_values_fail_closed(
    policy_set: cedarpy.PolicySet,
    schema_handle: cedarpy.Schema,
    clean_context: dict[str, Any],
    clean_resource_attributes: dict[str, Any],
    location: str,
    field: str,
    bad_value: int,
) -> None:
    context = {**clean_context}
    attrs = {**clean_resource_attributes}
    (attrs if location == "resource" else context)[field] = bad_value
    result = _authorize(
        policy_set=policy_set,
        schema_handle=schema_handle,
        context=context,
        resource_attributes=attrs,
    )
    assert result.allowed is False


# ---------------------------------------------------------------------------
# Policy 4 / 5: family + pickup notification consent and quiet hours
# ---------------------------------------------------------------------------


def test_consented_daytime_notification_is_allowed(
    policy_set: cedarpy.PolicySet,
    schema_handle: cedarpy.Schema,
    clean_notify_context: dict[str, Any],
) -> None:
    result = _authorize(
        policy_set=policy_set,
        schema_handle=schema_handle,
        context=clean_notify_context,
        action=NOTIFY_ACTION,
    )
    assert result.allowed is True
    assert result.decision == cedarpy.Decision.Allow
    assert _determining_policies(result) == ["permit-consented-notify"]


@pytest.mark.parametrize(
    ("local_hour_ist", "projected_delay_min", "expected_allowed", "expected_policy"),
    [
        (9, 60, True, "permit-consented-notify"),
        (23, 0, True, "permit-consented-notify"),
        (7, 0, True, "permit-consented-notify"),
        (7, 120, True, "permit-consented-notify"),
        (6, 121, True, "permit-consented-notify"),
        (0, 121, True, "permit-consented-notify"),
        (6, 120, False, "forbid-quiet-hours-alert"),
        (0, 60, False, "forbid-quiet-hours-alert"),
        (6, 0, False, "forbid-quiet-hours-alert"),
    ],
)
def test_quiet_hours_and_urgent_delay_boundary(
    policy_set: cedarpy.PolicySet,
    schema_handle: cedarpy.Schema,
    clean_notify_context: dict[str, Any],
    local_hour_ist: int,
    projected_delay_min: int,
    expected_allowed: bool,
    expected_policy: str,
) -> None:
    context = {
        **clean_notify_context,
        "local_hour_ist": local_hour_ist,
        "projected_delay_min": projected_delay_min,
    }
    result = _authorize(
        policy_set=policy_set,
        schema_handle=schema_handle,
        context=context,
        action=NOTIFY_ACTION,
    )
    assert result.allowed is expected_allowed
    assert _determining_policies(result) == [expected_policy]


def test_notification_without_consent_is_denied(
    policy_set: cedarpy.PolicySet,
    schema_handle: cedarpy.Schema,
    clean_notify_context: dict[str, Any],
) -> None:
    context = {**clean_notify_context, "family_alert_consent": False}
    result = _authorize(
        policy_set=policy_set,
        schema_handle=schema_handle,
        context=context,
        action=NOTIFY_ACTION,
    )
    assert result.allowed is False
    assert result.decision == cedarpy.Decision.Deny
    assert _determining_policies(result) == ["forbid-unconsented-family-alert"]


def test_missing_consent_and_quiet_hours_report_both_forbids(
    policy_set: cedarpy.PolicySet,
    schema_handle: cedarpy.Schema,
    clean_notify_context: dict[str, Any],
) -> None:
    context = {
        **clean_notify_context,
        "family_alert_consent": False,
        "local_hour_ist": 6,
        "projected_delay_min": 60,
    }
    result = _authorize(
        policy_set=policy_set,
        schema_handle=schema_handle,
        context=context,
        action=NOTIFY_ACTION,
    )
    assert result.allowed is False
    assert result.decision == cedarpy.Decision.Deny
    assert _determining_policies(result) == [
        "forbid-quiet-hours-alert",
        "forbid-unconsented-family-alert",
    ]


@pytest.mark.parametrize(
    "missing_field",
    ["family_alert_consent", "local_hour_ist", "projected_delay_min"],
)
def test_missing_required_notification_field_fails_closed(
    policy_set: cedarpy.PolicySet,
    schema_handle: cedarpy.Schema,
    clean_notify_context: dict[str, Any],
    missing_field: str,
) -> None:
    context = {**clean_notify_context}
    context.pop(missing_field)
    result = _authorize(
        policy_set=policy_set,
        schema_handle=schema_handle,
        context=context,
        action=NOTIFY_ACTION,
    )
    assert result.allowed is False
    assert result.decision == cedarpy.Decision.NoDecision
    assert _determining_policies(result) == []
    assert result.diagnostics.errors


@pytest.mark.parametrize(
    ("field", "bad_value"),
    [
        ("family_alert_consent", "true"),
        ("local_hour_ist", "9"),
        ("projected_delay_min", 60.5),
    ],
)
def test_invalid_notification_field_type_fails_closed(
    policy_set: cedarpy.PolicySet,
    schema_handle: cedarpy.Schema,
    clean_notify_context: dict[str, Any],
    field: str,
    bad_value: Any,
) -> None:
    context = {**clean_notify_context, field: bad_value}
    result = _authorize(
        policy_set=policy_set,
        schema_handle=schema_handle,
        context=context,
        action=NOTIFY_ACTION,
    )
    assert result.allowed is False
    assert result.decision == cedarpy.Decision.NoDecision
    assert result.diagnostics.errors


@pytest.mark.parametrize(
    ("field", "bad_value"),
    [
        ("local_hour_ist", -1),
        ("local_hour_ist", 24),
        ("projected_delay_min", -1),
    ],
)
def test_out_of_range_notification_values_fail_closed(
    policy_set: cedarpy.PolicySet,
    schema_handle: cedarpy.Schema,
    clean_notify_context: dict[str, Any],
    field: str,
    bad_value: int,
) -> None:
    context = {**clean_notify_context, field: bad_value}
    result = _authorize(
        policy_set=policy_set,
        schema_handle=schema_handle,
        context=context,
        action=NOTIFY_ACTION,
    )
    assert result.allowed is False


# ---------------------------------------------------------------------------
# Policy 3: server-verified human confirmation before finalization
# ---------------------------------------------------------------------------


def test_verified_gatehold_workflow_can_finalize(
    policy_set: cedarpy.PolicySet,
    schema_handle: cedarpy.Schema,
) -> None:
    result = _authorize(
        policy_set=policy_set,
        schema_handle=schema_handle,
        context={"human_confirmation_verified": True},
        action=FINALIZE_ACTION,
        principal=GATEHOLD_PRINCIPAL,
    )
    assert result.allowed is True
    assert result.decision == cedarpy.Decision.Allow
    assert _determining_policies(result) == ["permit-verified-finalize"]


@pytest.mark.parametrize(
    ("principal", "human_confirmation_verified"),
    [
        (GATEHOLD_PRINCIPAL, False),
        (COPILOT_PRINCIPAL, True),
        (COPILOT_PRINCIPAL, False),
    ],
)
def test_unverified_or_agent_finalize_is_denied(
    policy_set: cedarpy.PolicySet,
    schema_handle: cedarpy.Schema,
    principal: str,
    human_confirmation_verified: bool,
) -> None:
    result = _authorize(
        policy_set=policy_set,
        schema_handle=schema_handle,
        context={"human_confirmation_verified": human_confirmation_verified},
        action=FINALIZE_ACTION,
        principal=principal,
    )
    assert result.allowed is False
    assert result.decision == cedarpy.Decision.Deny
    assert _determining_policies(result) == ["require-human-confirm-rebook"]


def test_unknown_workflow_principal_cannot_finalize(
    policy_set: cedarpy.PolicySet,
    schema_handle: cedarpy.Schema,
) -> None:
    result = _authorize(
        policy_set=policy_set,
        schema_handle=schema_handle,
        context={"human_confirmation_verified": True},
        action=FINALIZE_ACTION,
        principal='ClearTail::Workflow::"some-other-workflow"',
    )
    assert result.allowed is False
    assert result.decision == cedarpy.Decision.Deny
    assert _determining_policies(result) == []


@pytest.mark.parametrize("principal", [GATEHOLD_PRINCIPAL, COPILOT_PRINCIPAL])
def test_missing_human_confirmation_field_fails_closed(
    policy_set: cedarpy.PolicySet,
    schema_handle: cedarpy.Schema,
    principal: str,
) -> None:
    result = _authorize(
        policy_set=policy_set,
        schema_handle=schema_handle,
        context={},
        action=FINALIZE_ACTION,
        principal=principal,
    )
    assert result.allowed is False
    assert result.decision == cedarpy.Decision.NoDecision
    assert result.diagnostics.errors


def test_non_boolean_human_confirmation_fails_closed(
    policy_set: cedarpy.PolicySet,
    schema_handle: cedarpy.Schema,
) -> None:
    result = _authorize(
        policy_set=policy_set,
        schema_handle=schema_handle,
        context={"human_confirmation_verified": "true"},
        action=FINALIZE_ACTION,
        principal=GATEHOLD_PRINCIPAL,
    )
    assert result.allowed is False
    assert result.decision == cedarpy.Decision.NoDecision
    assert result.diagnostics.errors


# ---------------------------------------------------------------------------
# Read-only fact access and default-deny behavior
# ---------------------------------------------------------------------------


def test_agent_can_view_flight_facts(
    policy_set: cedarpy.PolicySet,
    schema_handle: cedarpy.Schema,
) -> None:
    result = _authorize(
        policy_set=policy_set,
        schema_handle=schema_handle,
        context={},
        action=VIEW_ACTION,
    )
    assert result.allowed is True
    assert result.decision == cedarpy.Decision.Allow
    assert _determining_policies(result) == ["permit-view-flight-facts"]


def test_workflow_cannot_view_flight_facts(
    policy_set: cedarpy.PolicySet,
    schema_handle: cedarpy.Schema,
) -> None:
    result = _authorize(
        policy_set=policy_set,
        schema_handle=schema_handle,
        context={},
        action=VIEW_ACTION,
        principal=GATEHOLD_PRINCIPAL,
    )
    assert result.allowed is False


def test_agent_cannot_notify_with_extra_context(
    policy_set: cedarpy.PolicySet,
    schema_handle: cedarpy.Schema,
    clean_notify_context: dict[str, Any],
) -> None:
    result = _authorize(
        policy_set=policy_set,
        schema_handle=schema_handle,
        context={**clean_notify_context, "unexpected": True},
        action=NOTIFY_ACTION,
    )
    assert result.allowed is False
    assert _determining_policies(result) == []
    assert result.diagnostics.errors


def test_wrong_agent_principal_is_denied(
    policy_set: cedarpy.PolicySet,
    schema_handle: cedarpy.Schema,
    clean_context: dict[str, Any],
    clean_resource_attributes: dict[str, Any],
) -> None:
    result = _authorize(
        policy_set=policy_set,
        schema_handle=schema_handle,
        context=clean_context,
        resource_attributes=clean_resource_attributes,
        principal='ClearTail::Agent::"some-other-agent"',
    )
    assert result.allowed is False
    assert result.decision == cedarpy.Decision.Deny
    assert _determining_policies(result) == []


@pytest.mark.parametrize(
    ("action", "resource", "extra_context"),
    [
        (RECOMMEND_ACTION, 'ClearTail::Airport::"VABB"', {}),
        (RECOMMEND_ACTION, None, {"unexpected": 1}),
        (VIEW_ACTION, None, {"unexpected": 1}),
    ],
)
def test_unknown_resource_or_extra_context_fails_closed(
    policy_set: cedarpy.PolicySet,
    schema_handle: cedarpy.Schema,
    clean_context: dict[str, Any],
    clean_resource_attributes: dict[str, Any],
    action: str,
    resource: str | None,
    extra_context: dict[str, Any],
) -> None:
    context = {**clean_context, **extra_context}
    result = _authorize(
        policy_set=policy_set,
        schema_handle=schema_handle,
        context=context,
        resource_attributes=clean_resource_attributes,
        action=action,
        resource=resource,
    )
    assert result.allowed is False
    assert _determining_policies(result) == []
    assert result.diagnostics.errors


def test_unknown_action_is_denied(
    policy_set: cedarpy.PolicySet,
    schema_handle: cedarpy.Schema,
    clean_context: dict[str, Any],
    clean_resource_attributes: dict[str, Any],
) -> None:
    result = _authorize(
        policy_set=policy_set,
        schema_handle=schema_handle,
        context=clean_context,
        resource_attributes=clean_resource_attributes,
        action='ClearTail::Action::"book_flight"',
    )
    assert result.allowed is False
    assert _determining_policies(result) == []
    assert result.diagnostics.errors
