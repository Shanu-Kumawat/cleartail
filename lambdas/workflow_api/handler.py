"""GateHold Step Functions Controller & Task-Token Handler Lambda.

Owner: Person 2 (AWS CDK, Step Functions & Observability)

Handles BOTH:
1. HTTP API Gateway v2 routes:
   - POST /v1/gatehold                       -> Start Step Functions GateHold execution
   - GET  /v1/gatehold/{holdId}              -> Read live GateHold watch state & timeline
   - POST /v1/gatehold/{holdId}/recovery     -> Release Gate 1 waitForTaskToken (DATA / demo replay)
   - POST /v1/gatehold/{holdId}/decision     -> Release Gate 2 waitForTaskToken (HUMAN decision)
2. Internal AWS Step Functions tasks (invoked by GateHoldStateMachine):
   - sfn_action == "register_gate1"          -> Persist Gate 1 task token (WaitForWheelUp)
   - sfn_action == "register_gate2"          -> Persist Gate 2 task token (WaitForTravelerDecision)
   - sfn_action == "cedar_verify_and_notify" -> Check Amazon Verified Permissions (Cedar), log audit, publish SNS
   - sfn_action == "green_light"             -> Mark GREEN_LIGHT_TO_LEAVE & publish SNS
   - sfn_action == "timeout_reminder"        -> Mark TIMED_OUT_SAFE_REMINDER & publish SNS

All metrics are emitted via CloudWatch Embedded Metric Format (EMF) logs for zero hot-path overhead.
"""

from __future__ import annotations

import json
import os
import time
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

import boto3
from botocore.exceptions import ClientError

REGION = os.environ.get("AWS_REGION", "ap-southeast-2")
TABLE_NAME = os.environ.get("TABLE_NAME", "")
STATE_MACHINE_ARN = os.environ.get("STATE_MACHINE_ARN", "")
ALERTS_TOPIC_ARN = os.environ.get("ALERTS_TOPIC_ARN", "")
POLICY_STORE_ID = os.environ.get("POLICY_STORE_ID", "")


def _parse_policy_id_map(raw: str | None) -> dict[str, str]:
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return {str(k): str(v) for k, v in parsed.items()} if isinstance(parsed, dict) else {}
    except (TypeError, ValueError):
        return {}


CEDAR_POLICY_ID_MAP = _parse_policy_id_map(os.environ.get("CEDAR_POLICY_ID_MAP"))

_ddb = None
_sfn = None
_sns = None
_avp = None


def _get_table():
    global _ddb
    if _ddb is None:
        _ddb = boto3.resource("dynamodb", region_name=REGION)
    return _ddb.Table(TABLE_NAME)


def _get_sfn():
    global _sfn
    if _sfn is None:
        _sfn = boto3.client("stepfunctions", region_name=REGION)
    return _sfn


def _get_sns():
    global _sns
    if _sns is None:
        _sns = boto3.client("sns", region_name=REGION)
    return _sns


def _get_avp():
    global _avp
    if _avp is None:
        _avp = boto3.client("verifiedpermissions", region_name=REGION)
    return _avp


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _ttl(days: int = 7) -> int:
    return int(time.time()) + days * 86400


def _json_default(obj: Any) -> Any:
    if isinstance(obj, Decimal):
        return int(obj) if obj % 1 == 0 else float(obj)
    raise TypeError(f"Object of type {type(obj).__name__} is not JSON serializable")


def _emit_emf(metrics: dict[str, tuple[float, str]], dimensions: dict[str, str] | None = None) -> None:
    """Emit a CloudWatch Embedded Metric Format (EMF) log line."""
    dims = dimensions or {"Service": "ClearTailGateHold"}
    payload: dict[str, Any] = {
        "_aws": {
            "Timestamp": int(time.time() * 1000),
            "CloudWatchMetrics": [
                {
                    "Namespace": "ClearTail",
                    "Dimensions": [list(dims.keys())],
                    "Metrics": [{"Name": k, "Unit": unit} for k, (_, unit) in metrics.items()],
                }
            ],
        },
        **dims,
    }
    for k, (val, _) in metrics.items():
        payload[k] = val
    print(json.dumps(payload))


def _response(status: int, body: dict[str, Any]) -> dict[str, Any]:
    return {
        "statusCode": status,
        "headers": {
            "content-type": "application/json",
            "cache-control": "no-store",
        },
        "body": json.dumps(body, default=_json_default),
    }


def _parse_body(event: dict[str, Any]) -> dict[str, Any]:
    raw = event.get("body")
    if not raw:
        return {}
    if isinstance(raw, dict):
        return raw
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {}


def _publish_sns(subject: str, message: dict[str, Any]) -> bool:
    if not ALERTS_TOPIC_ARN:
        return False
    try:
        _get_sns().publish(
            TopicArn=ALERTS_TOPIC_ARN,
            Subject=subject[:100],
            Message=json.dumps(message, default=_json_default),
        )
        return True
    except ClientError as exc:
        print(f"SNS publish warning: {exc}")
        return False


def _evaluate_cedar_action(
    action_id: str,
    resource_id: str,
    resource_attrs: dict[str, Any],
    context_attrs: dict[str, Any],
) -> dict[str, Any]:
    """Evaluate a Cedar policy via Amazon Verified Permissions (fail-closed)."""
    if not POLICY_STORE_ID:
        return {
            "decision": "DENY",
            "policy_id": "policy-store-unconfigured",
            "reason": "Fail-closed: POLICY_STORE_ID not configured.",
            "engine": "FAIL_CLOSED_GUARD",
        }

    def _to_avp_val(v: Any) -> dict[str, Any]:
        if isinstance(v, bool):
            return {"boolean": v}
        if isinstance(v, int):
            return {"long": v}
        return {"string": str(v)}

    avp_entities = [
        {
            "identifier": {"entityType": "ClearTail::Agent", "entityId": "cleartail-copilot"},
            "attributes": {},
        },
        {
            "identifier": {"entityType": "ClearTail::FlightOption", "entityId": resource_id},
            "attributes": {k: _to_avp_val(v) for k, v in resource_attrs.items()},
        },
    ]

    try:
        resp = _get_avp().is_authorized(
            policyStoreId=POLICY_STORE_ID,
            principal={"entityType": "ClearTail::Agent", "entityId": "cleartail-copilot"},
            action={"actionType": "ClearTail::Action", "actionId": action_id},
            resource={"entityType": "ClearTail::FlightOption", "entityId": resource_id},
            context={"contextMap": {k: _to_avp_val(v) for k, v in context_attrs.items()}},
            entities={"entityList": avp_entities},
        )
        decision = resp.get("decision", "DENY")
        determining = resp.get("determiningPolicies", [])
        raw_policy_id = determining[0]["policyId"] if determining else "default-deny"
        policy_id = CEDAR_POLICY_ID_MAP.get(raw_policy_id, raw_policy_id)
        return {
            "decision": decision,
            "policy_id": policy_id,
            "errors": resp.get("errors", []),
            "engine": "AMAZON_VERIFIED_PERMISSIONS",
        }
    except ClientError as exc:
        return {
            "decision": "DENY",
            "policy_id": "avp-error-fail-closed",
            "reason": f"Fail-closed due to Verified Permissions error: {exc.response['Error']['Code']}",
            "engine": "AMAZON_VERIFIED_PERMISSIONS",
        }


def _write_audit(hold_id: str, action_id: str, resource_id: str, cedar_result: dict[str, Any]) -> None:
    ts = _now_iso()
    _get_table().put_item(
        Item={
            "PK": f"AUDIT#{hold_id}",
            "SK": f"TS#{ts}",
            "GSI1PK": "AUDIT#GLOBAL",
            "GSI1SK": f"TS#{ts}",
            "hold_id": hold_id,
            "action": action_id,
            "resource": resource_id,
            "decision": cedar_result["decision"],
            "policy_id": cedar_result.get("policy_id", "unknown"),
            "engine": cedar_result.get("engine", "AMAZON_VERIFIED_PERMISSIONS"),
            "reason": cedar_result.get("reason", ""),
            "created_at": ts,
            "ttl": _ttl(30),
        }
    )
    metric_name = "CedarAllowCount" if cedar_result["decision"] == "ALLOW" else "CedarDenyCount"
    _emit_emf({metric_name: (1, "Count")})


# ---------------------------------------------------------------------------
# Step Functions Internal Task Handlers
# ---------------------------------------------------------------------------


def _handle_sfn_task(event: dict[str, Any]) -> dict[str, Any]:
    sfn_action = event["sfn_action"]
    hold_id = event["hold_id"]
    now = _now_iso()
    table = _get_table()

    if sfn_action == "register_gate1":
        token = event["task_token"]
        upstream_airport = event.get("upstream_airport", "VIDP")
        table.update_item(
            Key={"PK": f"HOLD#{hold_id}", "SK": "META"},
            UpdateExpression=(
                "SET #st = :st, gate1_token = :tok, GSI1PK = :gpk, GSI1SK = :gsk, "
                "updated_at = :now, timeline = list_append(if_not_exists(timeline, :empty), :ev)"
            ),
            ExpressionAttributeNames={"#st": "status"},
            ExpressionAttributeValues={
                ":st": "WAITING_FOR_WHEEL_UP",
                ":tok": token,
                ":gpk": f"WATCH#{upstream_airport}",
                ":gsk": f"STATUS#WAITING_FOR_WHEEL_UP#{hold_id}",
                ":now": now,
                ":empty": [],
                ":ev": [
                    {
                        "at": now,
                        "state": "WAITING_FOR_WHEEL_UP",
                        "detail": f"HoldAtHome active. Gate 1 paused for live {upstream_airport} RVR/tail telemetry.",
                    }
                ],
            },
        )
        _publish_sns(
            f"ClearTail GateHold Active ({event.get('flight', '')})",
            {
                "hold_id": hold_id,
                "flight": event.get("flight"),
                "state": "WAITING_FOR_WHEEL_UP",
                "message": "Upstream CAT-III fog detected. Hold at home — we will alert you when your plane lifts off.",
            },
        )
        return {"registered": "gate1", "hold_id": hold_id}

    if sfn_action == "register_gate2":
        token = event["task_token"]
        delay_min = int(event.get("projected_delay_min", 135))
        table.update_item(
            Key={"PK": f"HOLD#{hold_id}", "SK": "META"},
            UpdateExpression=(
                "SET #st = :st, gate2_token = :tok, projected_delay_min = :d, "
                "updated_at = :now, timeline = list_append(if_not_exists(timeline, :empty), :ev) "
                "REMOVE gate1_token"
            ),
            ExpressionAttributeNames={"#st": "status"},
            ExpressionAttributeValues={
                ":st": "AWAITING_TRAVELER_DECISION",
                ":tok": token,
                ":d": delay_min,
                ":now": now,
                ":empty": [],
                ":ev": [
                    {
                        "at": now,
                        "state": "AWAITING_TRAVELER_DECISION",
                        "detail": f"Projected delay +{delay_min}m exceeds threshold. Gate 2 waiting for traveler tap.",
                    }
                ],
            },
        )
        return {"registered": "gate2", "hold_id": hold_id}

    if sfn_action == "cedar_verify_and_notify":
        decision_payload = event.get("traveler_decision", {})
        choice = decision_payload.get("choice", "switch")
        alt_flight = decision_payload.get("alternative_flight", "QP-1402")

        if choice == "keep":
            action_id = "keep_booking"
            target_flight = str(event.get("flight", alt_flight))
            cedar = {
                "decision": "ALLOW",
                "policy_id": "permit-hold-current-booking",
                "reason": "Traveler elected to hold existing booking; no rebook or family alert side effect.",
                "engine": "CLEAR_TAIL_NO_SIDE_EFFECT",
            }
            _write_audit(hold_id, action_id, target_flight, cedar)
            alt_flight = target_flight
        else:
            action_id = "notify_pickup_contact" if choice == "notify_family" else "recommend_switch"

            resource_attrs = {
                "upstream_min_rvr_m": int(decision_payload.get("upstream_min_rvr_m", 6000)),
                "touches_lvp_hub": bool(decision_payload.get("touches_lvp_hub", False)),
                "fare_delta_inr": int(decision_payload.get("fare_delta_inr", 2800)),
            }
            context_attrs = {
                "max_budget_inr": int(decision_payload.get("max_budget_inr", 4500)),
                "human_confirmed": True,
                "family_alert_consent": bool(decision_payload.get("family_alert_consent", True)),
                "local_hour_ist": int(decision_payload.get("local_hour_ist", 9)),
                "projected_delay_min": int(event.get("projected_delay_min", 135)),
                "metar_age_min": int(decision_payload.get("metar_age_min", 12)),
            }

            cedar = _evaluate_cedar_action(action_id, alt_flight, resource_attrs, context_attrs)
            _write_audit(hold_id, action_id, alt_flight, cedar)

        final_state = "ACTION_APPROVED_AND_NOTIFIED" if cedar["decision"] == "ALLOW" else "BLOCKED_BY_CEDAR"
        table.update_item(
            Key={"PK": f"HOLD#{hold_id}", "SK": "META"},
            UpdateExpression=(
                "SET #st = :st, cedar_result = :cr, updated_at = :now, "
                "timeline = list_append(if_not_exists(timeline, :empty), :ev) REMOVE gate2_token"
            ),
            ExpressionAttributeNames={"#st": "status"},
            ExpressionAttributeValues={
                ":st": final_state,
                ":cr": cedar,
                ":now": now,
                ":empty": [],
                ":ev": [
                    {
                        "at": now,
                        "state": final_state,
                        "detail": f"Cedar {cedar['decision']} ({cedar['policy_id']}) for {action_id} on {alt_flight}.",
                    }
                ],
            },
        )
        if cedar["decision"] == "ALLOW":
            _publish_sns(
                f"ClearTail Verified Action ({alt_flight})",
                {"hold_id": hold_id, "state": final_state, "cedar": cedar, "choice": choice},
            )
        return {"hold_id": hold_id, "status": final_state, "cedar": cedar}

    if sfn_action == "green_light":
        table.update_item(
            Key={"PK": f"HOLD#{hold_id}", "SK": "META"},
            UpdateExpression=(
                "SET #st = :st, updated_at = :now, "
                "timeline = list_append(if_not_exists(timeline, :empty), :ev) REMOVE gate1_token"
            ),
            ExpressionAttributeNames={"#st": "status"},
            ExpressionAttributeValues={
                ":st": "GREEN_LIGHT_TO_LEAVE",
                ":now": now,
                ":empty": [],
                ":ev": [
                    {
                        "at": now,
                        "state": "GREEN_LIGHT_TO_LEAVE",
                        "detail": "Incoming tail recovered / airborne — safe to head to airport.",
                    }
                ],
            },
        )
        _publish_sns(
            f"ClearTail Green Light ({event.get('flight', '')})",
            {"hold_id": hold_id, "state": "GREEN_LIGHT_TO_LEAVE", "flight": event.get("flight")},
        )
        return {"hold_id": hold_id, "status": "GREEN_LIGHT_TO_LEAVE"}

    if sfn_action == "timeout_reminder":
        table.update_item(
            Key={"PK": f"HOLD#{hold_id}", "SK": "META"},
            UpdateExpression=(
                "SET #st = :st, updated_at = :now, "
                "timeline = list_append(if_not_exists(timeline, :empty), :ev) REMOVE gate2_token"
            ),
            ExpressionAttributeNames={"#st": "status"},
            ExpressionAttributeValues={
                ":st": "TIMED_OUT_SAFE_REMINDER",
                ":now": now,
                ":empty": [],
                ":ev": [
                    {
                        "at": now,
                        "state": "TIMED_OUT_SAFE_REMINDER",
                        "detail": "No human tap before boarding buffer — sent safe fallback reminder.",
                    }
                ],
            },
        )
        _publish_sns(
            f"ClearTail Safe Reminder ({event.get('flight', '')})",
            {"hold_id": hold_id, "state": "TIMED_OUT_SAFE_REMINDER", "flight": event.get("flight")},
        )
        return {"hold_id": hold_id, "status": "TIMED_OUT_SAFE_REMINDER"}

    raise ValueError(f"Unknown sfn_action: {sfn_action}")


# ---------------------------------------------------------------------------
# HTTP API Gateway v2 Handlers
# ---------------------------------------------------------------------------


def _start_gatehold(body: dict[str, Any]) -> dict[str, Any]:
    hold_id = f"gh-{uuid.uuid4().hex[:10]}"
    flight = str(body.get("flight", "6E-214")).upper()
    upstream_airport = str(body.get("upstream_airport", "VIDP")).upper()
    threshold_min = int(body.get("delay_threshold_min", 90))
    demo_mode = bool(body.get("demo_mode", True))
    gate1_timeout = 300 if demo_mode else 10800
    gate2_timeout = int(body.get("gate2_timeout_seconds", 45 if demo_mode else 1800))
    now = _now_iso()

    sfn_input = {
        "hold_id": hold_id,
        "flight": flight,
        "upstream_airport": upstream_airport,
        "delay_threshold_min": threshold_min,
        "demo_mode": demo_mode,
        "gate1_timeout_seconds": gate1_timeout,
        "gate2_timeout_seconds": gate2_timeout,
    }

    exec_resp = _get_sfn().start_execution(
        stateMachineArn=STATE_MACHINE_ARN,
        name=hold_id,
        input=json.dumps(sfn_input),
    )

    _get_table().put_item(
        Item={
            "PK": f"HOLD#{hold_id}",
            "SK": "META",
            "GSI1PK": f"WATCH#{upstream_airport}",
            "GSI1SK": f"STATUS#STARTING#{hold_id}",
            "hold_id": hold_id,
            "flight": flight,
            "upstream_airport": upstream_airport,
            "delay_threshold_min": threshold_min,
            "demo_mode": demo_mode,
            "status": "STARTING",
            "execution_arn": exec_resp["executionArn"],
            "created_at": now,
            "updated_at": now,
            "timeline": [
                {
                    "at": now,
                    "state": "STARTING",
                    "detail": f"Started Step Functions GateHold for {flight} (demo_mode={demo_mode}).",
                }
            ],
            "ttl": _ttl(7),
        }
    )
    _emit_emf({"GateHoldStartedCount": (1, "Count")})

    return _response(
        201,
        {
            "hold_id": hold_id,
            "flight": flight,
            "upstream_airport": upstream_airport,
            "demo_mode": demo_mode,
            "execution_arn": exec_resp["executionArn"],
            "status": "STARTING",
        },
    )


def _get_gatehold(hold_id: str) -> dict[str, Any]:
    res = _get_table().get_item(Key={"PK": f"HOLD#{hold_id}", "SK": "META"})
    item = res.get("Item")
    if not item:
        return _response(404, {"error": f"GateHold '{hold_id}' not found"})

    # Never leak raw Step Functions task tokens to the browser
    safe = {k: v for k, v in item.items() if k not in {"gate1_token", "gate2_token", "PK", "SK", "GSI1PK", "GSI1SK"}}
    safe["awaiting_gate1_data"] = bool(item.get("gate1_token"))
    safe["awaiting_gate2_human"] = bool(item.get("gate2_token"))
    return _response(200, safe)


def _release_gate1(hold_id: str, body: dict[str, Any]) -> dict[str, Any]:
    """Release Gate 1 (WaitForWheelUp) using stored waitForTaskToken."""
    res = _get_table().get_item(Key={"PK": f"HOLD#{hold_id}", "SK": "META"})
    item = res.get("Item")
    if not item or not item.get("gate1_token"):
        return _response(409, {"error": "GateHold is not currently paused at Gate 1 (WaitForWheelUp)"})

    projected_delay_min = int(body.get("projected_delay_min", 135))
    rvr_m = int(body.get("rvr_m", 125))
    output = {
        "projected_delay_min": projected_delay_min,
        "rvr_m": rvr_m,
        "telemetry_source": str(body.get("telemetry_source", "REPLAY_ARCHIVE")),
    }
    _get_sfn().send_task_success(taskToken=item["gate1_token"], output=json.dumps(output))
    _emit_emf({"Gate1ReleasedCount": (1, "Count")})
    return _response(200, {"hold_id": hold_id, "gate_released": "gate1", "telemetry": output})


def _release_gate2(hold_id: str, body: dict[str, Any]) -> dict[str, Any]:
    """Release Gate 2 (WaitForTravelerDecision) with human choice."""
    res = _get_table().get_item(Key={"PK": f"HOLD#{hold_id}", "SK": "META"})
    item = res.get("Item")
    if not item or not item.get("gate2_token"):
        return _response(409, {"error": "GateHold is not currently paused at Gate 2 (WaitForTravelerDecision)"})

    decision = {
        "choice": str(body.get("choice", "switch")),
        "alternative_flight": str(body.get("alternative_flight", "QP-1402")).upper(),
        "upstream_min_rvr_m": int(body.get("upstream_min_rvr_m", 6000)),
        "touches_lvp_hub": bool(body.get("touches_lvp_hub", False)),
        "fare_delta_inr": int(body.get("fare_delta_inr", 2800)),
        "max_budget_inr": int(body.get("max_budget_inr", 4500)),
        "family_alert_consent": bool(body.get("family_alert_consent", True)),
        "local_hour_ist": int(body.get("local_hour_ist", 9)),
        "metar_age_min": int(body.get("metar_age_min", 12)),
    }
    _get_sfn().send_task_success(taskToken=item["gate2_token"], output=json.dumps(decision))
    _emit_emf({"Gate2ReleasedCount": (1, "Count")})
    return _response(200, {"hold_id": hold_id, "gate_released": "gate2", "decision": decision})


def handler(event: dict[str, Any], context: object) -> dict[str, Any]:
    t0 = time.perf_counter()
    try:
        # 1. Step Functions internal task invocation
        if "sfn_action" in event:
            return _handle_sfn_task(event)

        # 2. API Gateway HTTP API v2 invocation
        method = event.get("requestContext", {}).get("http", {}).get("method", "GET").upper()
        raw_path = event.get("rawPath", "")
        path_params = event.get("pathParameters") or {}
        hold_id = path_params.get("holdId", "")
        body = _parse_body(event)

        if method == "POST" and raw_path == "/v1/gatehold":
            return _start_gatehold(body)
        if method == "GET" and hold_id and raw_path.endswith(f"/v1/gatehold/{hold_id}"):
            return _get_gatehold(hold_id)
        if method == "POST" and hold_id and raw_path.endswith("/recovery"):
            return _release_gate1(hold_id, body)
        if method == "POST" and hold_id and raw_path.endswith("/decision"):
            return _release_gate2(hold_id, body)

        return _response(404, {"error": f"Route not found: {method} {raw_path}"})
    finally:
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
        _emit_emf({"WorkflowApiLatencyMs": (elapsed_ms, "Milliseconds")})
