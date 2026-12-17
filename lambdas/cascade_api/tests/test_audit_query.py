from __future__ import annotations

import copy
from typing import Any

import pytest

from audit import audit_record_from_item, query_audit_items
from conftest import FakeTable


def _audit_item(
    suffix: str,
    *,
    decision: str = "ALLOW",
    action: str = "recommend_switch",
    resource: str = "QP-1402",
    policy_id: str | None = "permit-clean-rebook",
    reason: str = "permit-clean-rebook",
    hold_id: str = "NO_HOLD",
) -> dict[str, Any]:
    item: dict[str, Any] = {
        "PK": f"AUDIT#{hold_id}",
        "SK": f"TS#2026-12-17T04:00:{suffix}Z",
        "GSI1PK": "AUDIT#GLOBAL",
        "GSI1SK": f"TS#2026-12-17T04:00:{suffix}Z",
        "hold_id": hold_id,
        "action": action,
        "resource": resource,
        "decision": decision,
        "reason": reason,
        "engine": "AMAZON_VERIFIED_PERMISSIONS",
        "created_at": f"2026-12-17T04:00:{suffix}Z",
    }
    if policy_id is not None:
        item["policy_id"] = policy_id
    return item


def _seed(table: FakeTable) -> None:
    for suffix in ("01", "02", "03", "04", "05"):
        item = _audit_item(suffix)
        table.items[(item["PK"], item["SK"])] = item
    # Non-audit rows in the same table must never be returned.
    table.items[("VOICE#abc", "LANG#hi-IN")] = {
        "PK": "VOICE#abc",
        "SK": "LANG#hi-IN",
        "s3_key": "alerts/hi-IN/abc.mp3",
    }


def test_query_audit_items_returns_newest_first_and_paginates() -> None:
    table = FakeTable()
    _seed(table)

    items = query_audit_items(table, max_items=4)

    assert [item["SK"] for item in items] == [
        "TS#2026-12-17T04:00:05Z",
        "TS#2026-12-17T04:00:04Z",
        "TS#2026-12-17T04:00:03Z",
        "TS#2026-12-17T04:00:02Z",
    ]
    assert table.query_calls[0]["IndexName"] == "GSI1"
    assert table.query_calls[0]["ScanIndexForward"] is False
    assert table.query_calls[0]["ExpressionAttributeValues"] == {":gpk": "AUDIT#GLOBAL"}


def test_query_audit_items_follows_last_evaluated_key_across_pages() -> None:
    class PagedTable(FakeTable):
        def query(self, **kwargs: Any) -> dict[str, Any]:
            # Force DynamoDB-style server pagination by capping each page at 2
            # regardless of the requested Limit.
            capped = dict(kwargs)
            capped["Limit"] = min(int(kwargs.get("Limit", 2)), 2)
            response = super().query(**capped)
            items = response.get("Items", [])
            matching = [
                item
                for item in self.items.values()
                if item.get("GSI1PK") == "AUDIT#GLOBAL"
            ]
            start_key = kwargs.get("ExclusiveStartKey")
            start_sk = start_key.get("SK") if isinstance(start_key, dict) else None
            ordered = sorted(
                matching, key=lambda item: item.get("GSI1SK", ""), reverse=True
            )
            if isinstance(start_sk, str):
                for index, entry in enumerate(ordered):
                    if entry.get("SK") == start_sk:
                        ordered = ordered[index + 1 :]
                        break
            if 0 < len(ordered) > 2 and items:
                response["LastEvaluatedKey"] = {
                    "PK": items[-1]["PK"],
                    "SK": items[-1]["SK"],
                }
            else:
                response.pop("LastEvaluatedKey", None)
            return response

    table = PagedTable()
    _seed(table)

    items = query_audit_items(table, max_items=5)

    assert [item["SK"] for item in items] == [
        "TS#2026-12-17T04:00:05Z",
        "TS#2026-12-17T04:00:04Z",
        "TS#2026-12-17T04:00:03Z",
        "TS#2026-12-17T04:00:02Z",
        "TS#2026-12-17T04:00:01Z",
    ]
    assert len(table.query_calls) >= 3
    assert "ExclusiveStartKey" in table.query_calls[1]


def test_query_audit_items_caps_at_max_items_and_handles_empty() -> None:
    table = FakeTable()
    _seed(table)
    assert len(query_audit_items(table, max_items=100)) == 5
    empty = FakeTable()
    assert query_audit_items(empty, max_items=10) == []


def test_query_audit_items_error_and_malformed_cases() -> None:
    with pytest.raises(RuntimeError):
        query_audit_items(None)  # type: ignore[arg-type]

    class BadTable:
        def query(self, **kwargs: Any) -> Any:
            raise RuntimeError("ddb down")

    with pytest.raises(RuntimeError, match="ddb down"):
        query_audit_items(BadTable())

    class MalformedTable:
        def query(self, **kwargs: Any) -> Any:
            return {"Items": "not-a-list"}

    with pytest.raises(ValueError, match="malformed"):
        query_audit_items(MalformedTable())

    for bad in (0, -1, True, "5", 1.5):
        with pytest.raises(ValueError):
            query_audit_items(FakeTable(), max_items=bad)  # type: ignore[arg-type]


def test_audit_record_from_item_projects_contract_fields() -> None:
    item = _audit_item(
        "05",
        decision="DENY",
        resource="6E-519",
        policy_id="forbid-fog-tainted-rebook",
        reason="forbid-fog-tainted-rebook",
        hold_id="hold-9",
    )

    record = audit_record_from_item(item)

    assert record == {
        "audit_id": "AUDIT#hold-9",
        "action": "recommend_switch",
        "resource": "6E-519",
        "decision": "DENY",
        "policy_id": "forbid-fog-tainted-rebook",
        "reason": "forbid-fog-tainted-rebook",
        "created_at": "2026-12-17T04:00:05Z",
    }


def test_audit_record_from_item_handles_missing_and_malformed_fields() -> None:
    record = audit_record_from_item(
        {
            "PK": "AUDIT#from-pk",
            "SK": "TS#2026-12-17T04:00:05Z",
            "action": 123,
            "resource": None,
            "decision": "MAYBE",
            "reason": None,
        }
    )
    assert record == {
        "audit_id": "AUDIT#from-pk",
        "action": "",
        "resource": "",
        "decision": "DENY",
        "policy_id": "none",
        "reason": "",
        "created_at": "2026-12-17T04:00:05Z",
    }

    # POLICY_ID = none marker stored by the writer becomes a deterministic id.
    record_none = audit_record_from_item(
        _audit_item("01", decision="DENY", policy_id="none", reason="DEFAULT_DENY")
    )
    assert record_none["policy_id"] == "none"

    empty = audit_record_from_item({})
    assert empty["decision"] == "DENY"
    assert empty["audit_id"] == "AUDIT#NO_HOLD"


def test_query_audit_items_does_not_mutate_table_items() -> None:
    table = FakeTable()
    _seed(table)
    snapshot = copy.deepcopy(table.items)
    items = query_audit_items(table, max_items=3)
    items[0]["decision"] = "MUTATED"
    assert table.items == snapshot
