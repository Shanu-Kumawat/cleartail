"""Unit tests for lambdas/workflow_api/handler.py (offline, zero AWS calls).

Owner: Person 2 (AWS CDK, Step Functions & Observability)
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest

HANDLER_PATH = Path(__file__).resolve().parents[1] / "handler.py"
spec = importlib.util.spec_from_file_location("workflow_api_handler", HANDLER_PATH)
assert spec and spec.loader
wf = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wf)


class FakeTable:
    def __init__(self) -> None:
        self.items: dict[tuple[str, str], dict] = {}
        self.audits: list[dict] = []

    def put_item(self, Item: dict) -> dict:
        if Item["PK"].startswith("AUDIT#"):
            self.audits.append(Item)
        else:
            self.items[(Item["PK"], Item["SK"])] = dict(Item)
        return {}

    def get_item(self, Key: dict) -> dict:
        item = self.items.get((Key["PK"], Key["SK"]))
        return {"Item": dict(item)} if item else {}

    def update_item(self, Key: dict, UpdateExpression: str, ExpressionAttributeValues: dict, **kwargs) -> dict:
        item = self.items.setdefault((Key["PK"], Key["SK"]), {"PK": Key["PK"], "SK": Key["SK"]})
        if ":st" in ExpressionAttributeValues:
            item["status"] = ExpressionAttributeValues[":st"]
        if ":tok" in ExpressionAttributeValues:
            if "gate1_token = :tok" in UpdateExpression:
                item["gate1_token"] = ExpressionAttributeValues[":tok"]
            elif "gate2_token = :tok" in UpdateExpression:
                item["gate2_token"] = ExpressionAttributeValues[":tok"]
        if "REMOVE gate1_token" in UpdateExpression:
            item.pop("gate1_token", None)
        if "REMOVE gate2_token" in UpdateExpression:
            item.pop("gate2_token", None)
        if ":cr" in ExpressionAttributeValues:
            item["cedar_result"] = ExpressionAttributeValues[":cr"]
        return {}


@pytest.fixture
def mocks(monkeypatch: pytest.MonkeyPatch):
    table = FakeTable()
    sfn = MagicMock()
    sfn.start_execution.return_value = {"executionArn": "arn:aws:states:ap-southeast-2:123:execution:ClearTail-GateHold:test"}
    sns = MagicMock()
    avp = MagicMock()

    monkeypatch.setattr(wf, "TABLE_NAME", "test-table")
    monkeypatch.setattr(wf, "STATE_MACHINE_ARN", "arn:aws:states:ap-southeast-2:123:stateMachine:ClearTail-GateHold")
    monkeypatch.setattr(wf, "ALERTS_TOPIC_ARN", "arn:aws:sns:ap-southeast-2:123:alerts")
    monkeypatch.setattr(wf, "POLICY_STORE_ID", "ps-test-123")
    monkeypatch.setattr(wf, "_get_table", lambda: table)
    monkeypatch.setattr(wf, "_get_sfn", lambda: sfn)
    monkeypatch.setattr(wf, "_get_sns", lambda: sns)
    monkeypatch.setattr(wf, "_get_avp", lambda: avp)
    return table, sfn, sns, avp


def _http_event(method: str, path: str, body: dict | None = None, path_params: dict | None = None) -> dict:
    return {
        "rawPath": path,
        "requestContext": {"http": {"method": method}},
        "pathParameters": path_params or {},
        "body": json.dumps(body) if body is not None else None,
    }


def test_start_gatehold_and_never_leaks_task_tokens(mocks) -> None:
    table, sfn, _, _ = mocks
    resp = wf.handler(_http_event("POST", "/v1/gatehold", {"flight": "6E-214", "demo_mode": True}), None)
    assert resp["statusCode"] == 201
    hold_id = json.loads(resp["body"])["hold_id"]
    sfn.start_execution.assert_called_once()

    # Step Functions registers Gate 1 task token
    wf.handler({"sfn_action": "register_gate1", "hold_id": hold_id, "flight": "6E-214", "task_token": "SECRET-TOKEN-1"}, None)

    # GET must hide raw token and expose boolean flag instead
    get_resp = wf.handler(_http_event("GET", f"/v1/gatehold/{hold_id}", path_params={"holdId": hold_id}), None)
    assert get_resp["statusCode"] == 200
    payload = json.loads(get_resp["body"])
    assert "gate1_token" not in payload
    assert "SECRET-TOKEN-1" not in get_resp["body"]
    assert payload["awaiting_gate1_data"] is True
    assert payload["status"] == "WAITING_FOR_WHEEL_UP"


def test_gate1_recovery_and_gate2_cedar_deny_writes_audit(mocks) -> None:
    table, sfn, sns, avp = mocks
    avp.is_authorized.return_value = {"decision": "DENY", "determiningPolicies": [{"policyId": "pol-fog-deny"}], "errors": []}

    resp = wf.handler(_http_event("POST", "/v1/gatehold", {"flight": "6E-214"}), None)
    hold_id = json.loads(resp["body"])["hold_id"]

    wf.handler({"sfn_action": "register_gate1", "hold_id": hold_id, "task_token": "TOK-1"}, None)
    r1 = wf.handler(
        _http_event("POST", f"/v1/gatehold/{hold_id}/recovery", {"projected_delay_min": 135, "rvr_m": 125}, {"holdId": hold_id}),
        None,
    )
    assert r1["statusCode"] == 200
    sfn.send_task_success.assert_called_once()

    wf.handler({"sfn_action": "register_gate2", "hold_id": hold_id, "projected_delay_min": 135, "task_token": "TOK-2"}, None)
    r2 = wf.handler(
        _http_event(
            "POST",
            f"/v1/gatehold/{hold_id}/decision",
            {"choice": "switch", "alternative_flight": "6E-519", "upstream_min_rvr_m": 175, "touches_lvp_hub": True},
            {"holdId": hold_id},
        ),
        None,
    )
    assert r2["statusCode"] == 200

    res = wf.handler(
        {
            "sfn_action": "cedar_verify_and_notify",
            "hold_id": hold_id,
            "flight": "6E-214",
            "projected_delay_min": 135,
            "traveler_decision": {"choice": "switch", "alternative_flight": "6E-519", "upstream_min_rvr_m": 175, "touches_lvp_hub": True},
        },
        None,
    )
    assert res["status"] == "BLOCKED_BY_CEDAR"
    assert res["cedar"]["decision"] == "DENY"
    assert len(table.audits) == 1
    assert table.audits[0]["policy_id"] == "pol-fog-deny"


def test_cedar_fails_closed_when_policy_store_missing(mocks, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(wf, "POLICY_STORE_ID", "")
    result = wf._evaluate_cedar_action("recommend_switch", "QP-1402", {}, {})
    assert result["decision"] == "DENY"
    assert result["policy_id"] == "policy-store-unconfigured"


def test_keep_booking_choice_allows_without_switch_forbid(mocks) -> None:
    table, _, _, avp = mocks
    resp = wf.handler(_http_event("POST", "/v1/gatehold", {"flight": "6E-214"}), None)
    hold_id = json.loads(resp["body"])["hold_id"]

    res = wf.handler(
        {
            "sfn_action": "cedar_verify_and_notify",
            "hold_id": hold_id,
            "flight": "6E-214",
            "projected_delay_min": 135,
            "traveler_decision": {
                "choice": "keep",
                "alternative_flight": "6E-214",
                "upstream_min_rvr_m": 125,
                "touches_lvp_hub": False,
            },
        },
        None,
    )
    assert res["status"] == "ACTION_APPROVED_AND_NOTIFIED"
    assert res["cedar"]["decision"] == "ALLOW"
    assert res["cedar"]["policy_id"] == "permit-hold-current-booking"
    avp.is_authorized.assert_not_called()
    assert len(table.audits) == 1
    assert table.audits[0]["action"] == "keep_booking"
