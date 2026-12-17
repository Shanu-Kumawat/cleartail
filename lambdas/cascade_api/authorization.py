"""Fail-closed Amazon Verified Permissions authorization adapter.

Owner: Person 3 (Strands Agent, Cedar & Polly Voice)

This module builds action-specific Cedar requests for the live ClearTail::
policy store, calls `verifiedpermissions:IsAuthorized`, and converts every
outcome into a stable `AuthorizationDecision`.

Fail-closed guarantees:
- Missing policy store config, malformed input, SDK errors, timeouts, non-empty
  `errors`, unknown decisions, or malformed responses all return DENY.
- The agent can only call the three agent methods below. Finalization is
  exposed exclusively through `authorize_workflow_finalize_rebook`, which uses
  the server-side `ClearTail::Workflow::"gatehold"` principal. HTTP handlers
  must never pass a client-supplied confirmation boolean into that method.
- Input validation mirrors the Cedar schema and rejects missing/incorrectly
  typed/out-of-range facts before any AWS call.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from settings import Settings

ALLOW = "ALLOW"
DENY = "DENY"

ENGINE_VERIFIED_PERMISSIONS = "AMAZON_VERIFIED_PERMISSIONS"

ACTION_TYPE = "ClearTail::Action"
FLIGHT_OPTION_ENTITY_TYPE = "ClearTail::FlightOption"

ACTION_VIEW_FLIGHT_FACTS = "view_flight_facts"
ACTION_RECOMMEND_SWITCH = "recommend_switch"
ACTION_NOTIFY_PICKUP_CONTACT = "notify_pickup_contact"
ACTION_FINALIZE_REBOOK = "finalize_rebook"

REASON_INVALID_INPUT = "INVALID_INPUT"
REASON_POLICY_STORE_NOT_CONFIGURED = "POLICY_STORE_NOT_CONFIGURED"
REASON_POLICY_ENGINE_ERROR = "POLICY_ENGINE_ERROR"
REASON_POLICY_ENGINE_RESPONSE_INVALID = "POLICY_ENGINE_RESPONSE_INVALID"
REASON_DEFAULT_DENY = "DEFAULT_DENY"

_MAX_RESOURCE_ID_LENGTH = 256


@dataclass(frozen=True)
class EntityRef:
    """A Cedar entity UID split into the fields Verified Permissions expects."""

    entity_type: str
    entity_id: str

    def to_avp(self) -> dict[str, str]:
        return {"entityType": self.entity_type, "entityId": self.entity_id}


COPILOT_PRINCIPAL = EntityRef("ClearTail::Agent", "cleartail-copilot")
GATEHOLD_PRINCIPAL = EntityRef("ClearTail::Workflow", "gatehold")


@dataclass(frozen=True)
class AuthorizationDecision:
    decision: str
    action: str
    resource_id: str
    reason_code: str
    policy_id: str | None = None
    determining_policy_ids: tuple[str, ...] = ()
    raw_determining_policy_ids: tuple[str, ...] = ()
    engine: str = ENGINE_VERIFIED_PERMISSIONS
    error: str | None = None

    @property
    def allowed(self) -> bool:
        return self.decision == ALLOW

    def to_dict(self) -> dict[str, Any]:
        return {
            "decision": self.decision,
            "allowed": self.allowed,
            "action": self.action,
            "resource_id": self.resource_id,
            "reason_code": self.reason_code,
            "policy_id": self.policy_id,
            "determining_policy_ids": list(self.determining_policy_ids),
            "engine": self.engine,
            "error": self.error,
        }


def _is_long(value: Any) -> bool:
    # bool is a subclass of int in Python; Cedar Long must reject booleans.
    return type(value) is int


def _valid_resource_id(value: Any) -> bool:
    if type(value) is not str:
        return False
    if not value or value != value.strip() or len(value) > _MAX_RESOURCE_ID_LENGTH:
        return False
    return not any(ord(ch) < 32 for ch in value)


def _invalid_input(
    action: str, resource_id: Any, error: str
) -> AuthorizationDecision:
    return AuthorizationDecision(
        decision=DENY,
        action=action,
        resource_id=resource_id if isinstance(resource_id, str) else "",
        reason_code=REASON_INVALID_INPUT,
        error=error,
    )


def _to_avp_value(value: Any) -> dict[str, Any]:
    if type(value) is bool:
        return {"boolean": value}
    if type(value) is int:
        return {"long": value}
    if type(value) is str:
        return {"string": value}
    raise TypeError(f"Unsupported Cedar attribute type: {type(value).__name__}")


def _safe_exception_code(exc: Exception) -> str:
    response = getattr(exc, "response", None)
    if isinstance(response, Mapping):
        error = response.get("Error")
        if isinstance(error, Mapping):
            code = error.get("Code")
            if isinstance(code, str) and code.strip():
                return code.strip()
    return type(exc).__name__


class CedarAuthorizer:
    """Thin, fail-closed adapter around `verifiedpermissions:IsAuthorized`."""

    def __init__(self, client: Any, settings: Settings) -> None:
        self._client = client
        self._settings = settings

    # ------------------------------------------------------------------
    # Agent-callable actions
    # ------------------------------------------------------------------

    def authorize_view_flight_facts(self, resource_id: str) -> AuthorizationDecision:
        if not _valid_resource_id(resource_id):
            return _invalid_input(
                ACTION_VIEW_FLIGHT_FACTS,
                resource_id,
                "resource_id must be a non-empty string without control characters",
            )
        return self._evaluate(
            principal=COPILOT_PRINCIPAL,
            action_id=ACTION_VIEW_FLIGHT_FACTS,
            resource_id=resource_id,
            context={},
            resource_attributes=None,
        )

    def authorize_recommend_switch(
        self,
        resource_id: str,
        *,
        upstream_min_rvr_m: int,
        touches_lvp_hub: bool,
        fare_delta_inr: int,
        max_budget_inr: int,
        metar_age_min: int,
    ) -> AuthorizationDecision:
        if not _valid_resource_id(resource_id):
            return _invalid_input(
                ACTION_RECOMMEND_SWITCH,
                resource_id,
                "resource_id must be a non-empty string without control characters",
            )

        integer_fields = {
            "upstream_min_rvr_m": upstream_min_rvr_m,
            "fare_delta_inr": fare_delta_inr,
            "max_budget_inr": max_budget_inr,
            "metar_age_min": metar_age_min,
        }
        for field_name, value in integer_fields.items():
            if not _is_long(value) or value < 0:
                return _invalid_input(
                    ACTION_RECOMMEND_SWITCH,
                    resource_id,
                    f"{field_name} must be a non-negative integer",
                )
        if type(touches_lvp_hub) is not bool:
            return _invalid_input(
                ACTION_RECOMMEND_SWITCH,
                resource_id,
                "touches_lvp_hub must be a boolean",
            )

        return self._evaluate(
            principal=COPILOT_PRINCIPAL,
            action_id=ACTION_RECOMMEND_SWITCH,
            resource_id=resource_id,
            context={
                "max_budget_inr": max_budget_inr,
                "metar_age_min": metar_age_min,
            },
            resource_attributes={
                "upstream_min_rvr_m": upstream_min_rvr_m,
                "touches_lvp_hub": touches_lvp_hub,
                "fare_delta_inr": fare_delta_inr,
            },
        )

    def authorize_notify_pickup_contact(
        self,
        resource_id: str,
        *,
        family_alert_consent: bool,
        local_hour_ist: int,
        projected_delay_min: int,
    ) -> AuthorizationDecision:
        if not _valid_resource_id(resource_id):
            return _invalid_input(
                ACTION_NOTIFY_PICKUP_CONTACT,
                resource_id,
                "resource_id must be a non-empty string without control characters",
            )
        if type(family_alert_consent) is not bool:
            return _invalid_input(
                ACTION_NOTIFY_PICKUP_CONTACT,
                resource_id,
                "family_alert_consent must be a boolean",
            )
        if not _is_long(local_hour_ist) or not 0 <= local_hour_ist <= 23:
            return _invalid_input(
                ACTION_NOTIFY_PICKUP_CONTACT,
                resource_id,
                "local_hour_ist must be an integer between 0 and 23",
            )
        if not _is_long(projected_delay_min) or projected_delay_min < 0:
            return _invalid_input(
                ACTION_NOTIFY_PICKUP_CONTACT,
                resource_id,
                "projected_delay_min must be a non-negative integer",
            )

        return self._evaluate(
            principal=COPILOT_PRINCIPAL,
            action_id=ACTION_NOTIFY_PICKUP_CONTACT,
            resource_id=resource_id,
            context={
                "family_alert_consent": family_alert_consent,
                "local_hour_ist": local_hour_ist,
                "projected_delay_min": projected_delay_min,
            },
            resource_attributes=None,
        )

    # ------------------------------------------------------------------
    # Server-side workflow action (never exposed to the AI agent)
    # ------------------------------------------------------------------

    def authorize_workflow_finalize_rebook(
        self,
        resource_id: str,
        *,
        verified_human_confirmation: bool,
    ) -> AuthorizationDecision:
        """Authorize finalization for the GateHold workflow only.

        `verified_human_confirmation` must be derived from server-side GateHold
        state (Gate 2 task-token completion). It must never be copied from an
        HTTP request body or an LLM tool argument.
        """

        if not _valid_resource_id(resource_id):
            return _invalid_input(
                ACTION_FINALIZE_REBOOK,
                resource_id,
                "resource_id must be a non-empty string without control characters",
            )
        if type(verified_human_confirmation) is not bool:
            return _invalid_input(
                ACTION_FINALIZE_REBOOK,
                resource_id,
                "verified_human_confirmation must be a boolean",
            )

        return self._evaluate(
            principal=GATEHOLD_PRINCIPAL,
            action_id=ACTION_FINALIZE_REBOOK,
            resource_id=resource_id,
            context={"human_confirmation_verified": verified_human_confirmation},
            resource_attributes=None,
        )

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _deny(
        self,
        *,
        action_id: str,
        resource_id: str,
        reason_code: str,
        error: str | None = None,
        raw_ids: tuple[str, ...] = (),
        mapped_ids: tuple[str, ...] = (),
    ) -> AuthorizationDecision:
        return AuthorizationDecision(
            decision=DENY,
            action=action_id,
            resource_id=resource_id,
            reason_code=reason_code,
            policy_id=mapped_ids[0] if mapped_ids else None,
            determining_policy_ids=mapped_ids,
            raw_determining_policy_ids=raw_ids,
            error=error,
        )

    def _build_request(
        self,
        *,
        principal: EntityRef,
        action_id: str,
        resource_id: str,
        context: Mapping[str, Any],
        resource_attributes: Mapping[str, Any] | None,
    ) -> dict[str, Any]:
        entities: list[dict[str, Any]] = [
            {
                "identifier": principal.to_avp(),
                "attributes": {},
            }
        ]
        if resource_attributes is not None:
            entities.append(
                {
                    "identifier": {
                        "entityType": FLIGHT_OPTION_ENTITY_TYPE,
                        "entityId": resource_id,
                    },
                    "attributes": {
                        name: _to_avp_value(value)
                        for name, value in resource_attributes.items()
                    },
                }
            )
        return {
            "policyStoreId": self._settings.policy_store_id,
            "principal": principal.to_avp(),
            "action": {"actionType": ACTION_TYPE, "actionId": action_id},
            "resource": {
                "entityType": FLIGHT_OPTION_ENTITY_TYPE,
                "entityId": resource_id,
            },
            "context": {
                "contextMap": {
                    name: _to_avp_value(value) for name, value in context.items()
                }
            },
            "entities": {"entityList": entities},
        }

    def _evaluate(
        self,
        *,
        principal: EntityRef,
        action_id: str,
        resource_id: str,
        context: Mapping[str, Any],
        resource_attributes: Mapping[str, Any] | None,
    ) -> AuthorizationDecision:
        if not self._settings.policy_store_id:
            return self._deny(
                action_id=action_id,
                resource_id=resource_id,
                reason_code=REASON_POLICY_STORE_NOT_CONFIGURED,
                error="POLICY_STORE_ID is not configured",
            )

        request = self._build_request(
            principal=principal,
            action_id=action_id,
            resource_id=resource_id,
            context=context,
            resource_attributes=resource_attributes,
        )

        try:
            response = self._client.is_authorized(**request)
        except Exception as exc:  # fail closed on any SDK/network/timeout error
            return self._deny(
                action_id=action_id,
                resource_id=resource_id,
                reason_code=REASON_POLICY_ENGINE_ERROR,
                error=f"Verified Permissions call failed: {_safe_exception_code(exc)}",
            )

        return self._decision_from_response(action_id, resource_id, response)

    def _decision_from_response(
        self,
        action_id: str,
        resource_id: str,
        response: Any,
    ) -> AuthorizationDecision:
        def invalid(error: str) -> AuthorizationDecision:
            return self._deny(
                action_id=action_id,
                resource_id=resource_id,
                reason_code=REASON_POLICY_ENGINE_RESPONSE_INVALID,
                error=error,
            )

        if not isinstance(response, Mapping):
            return invalid("Verified Permissions response was not an object")

        errors = response.get("errors", [])
        if errors is None:
            errors = []
        if not isinstance(errors, list):
            return invalid("Verified Permissions response had malformed errors")
        if errors:
            return invalid("Verified Permissions returned policy evaluation errors")

        decision = response.get("decision")
        if decision not in (ALLOW, DENY):
            return invalid("Verified Permissions response had an unknown decision")

        determining = response.get("determiningPolicies", [])
        if determining is None:
            determining = []
        if not isinstance(determining, list):
            return invalid("Verified Permissions response had malformed determiningPolicies")

        raw_ids: list[str] = []
        for item in determining:
            if not isinstance(item, Mapping):
                return invalid("Verified Permissions determining policy was malformed")
            policy_id = item.get("policyId")
            if type(policy_id) is not str or not policy_id.strip():
                return invalid("Verified Permissions determining policy had no policyId")
            raw_ids.append(policy_id.strip())

        raw_tuple = tuple(raw_ids)
        if decision == ALLOW and not raw_tuple:
            return invalid("Verified Permissions ALLOW had no determining permit")

        mapped = tuple(
            sorted(
                {
                    self._settings.policy_id_map.get(raw_id, raw_id)
                    for raw_id in raw_tuple
                }
            )
        )

        if decision == DENY and not mapped:
            return self._deny(
                action_id=action_id,
                resource_id=resource_id,
                reason_code=REASON_DEFAULT_DENY,
            )

        return AuthorizationDecision(
            decision=decision,
            action=action_id,
            resource_id=resource_id,
            reason_code=mapped[0],
            policy_id=mapped[0] if mapped else None,
            determining_policy_ids=mapped,
            raw_determining_policy_ids=raw_tuple,
        )
