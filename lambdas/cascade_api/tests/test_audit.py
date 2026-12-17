from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

from audit import (
    ALLOW,
    DEFAULT_HOLD_ID,
    DENY,
    INVALID_RESOURCE_LABEL,
    AuditEntry,
    DynamoDBAuditRepository,
    normalize_hold_id,
    normalize_resource,
)

FIXED_NOW = datetime(2026, 12, 18, 5, 30, 0, tzinfo=timezone.utc)


class FakeTable:
    def __init__(self, error: Exception | None = None) -> None:
        self.items: list[dict[str, Any]] = []
        self.error = error

    def put_item(self, *, Item: dict[str, Any]) -> dict[str, Any]:
        self.items.append(Item)
        if self.error is not None:
            raise self.error
        return {"ResponseMetadata": {"HTTPStatusCode": 200}}


def _entry(**overrides: Any) -> AuditEntry:
    values: dict[str, Any] = {
        "hold_id": "hold-123",
        "action": "recommend_switch",
        "resource": "QP-1402@2026-12-18",
        "decision": ALLOW,
        "policy_id": "permit-clean-rebook",
        "reason": "permit-clean-rebook",
        "engine": "AMAZON_VERIFIED_PERMISSIONS",
    }
    values.update(overrides)
    return AuditEntry(**values)


# ---------------------------------------------------------------------------
# Hold ID normalization
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("value", [None, "", "   "])
def test_missing_or_blank_hold_id_uses_no_hold_bucket(value: Any) -> None:
    assert normalize_hold_id(value) == DEFAULT_HOLD_ID


def test_hold_id_is_preserved_when_valid() -> None:
    assert normalize_hold_id("hold-123") == "hold-123"
    assert normalize_hold_id("HOLD#42") == "HOLD#42"


@pytest.mark.parametrize(
    "bad_hold_id",
    [
        123,
        True,
        ["hold-1"],
        " hold-1",
        "hold-1 ",
        "hold\n1",
        "hold\x001",
        "x" * 129,
    ],
)
def test_malformed_hold_id_is_rejected(bad_hold_id: Any) -> None:
    with pytest.raises(ValueError):
        normalize_hold_id(bad_hold_id)


@pytest.mark.parametrize(
    ("resource", "expected"),
    [
        ("QP-1402@2026-12-18", "QP-1402@2026-12-18"),
        ("", INVALID_RESOURCE_LABEL),
        (" QP-1402", INVALID_RESOURCE_LABEL),
        ("QP\n1402", INVALID_RESOURCE_LABEL),
        ("x" * 513, INVALID_RESOURCE_LABEL),
        (123, INVALID_RESOURCE_LABEL),
        (None, INVALID_RESOURCE_LABEL),
    ],
)
def test_normalize_resource_replaces_malformed_values(resource: Any, expected: str) -> None:
    assert normalize_resource(resource) == expected


# ---------------------------------------------------------------------------
# Audit entry validation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "overrides",
    [
        {"hold_id": ""},
        {"hold_id": " hold"},
        {"hold_id": "x" * 129},
        {"action": ""},
        {"action": 1},
        {"resource": ""},
        {"resource": "QP-1402\n"},
        {"decision": "APPROVE"},
        {"decision": "allow"},
        {"policy_id": ""},
        {"policy_id": " "},
        {"policy_id": 42},
        {"reason": ""},
        {"reason": "bad\nreason"},
        {"engine": ""},
        {"engine": None},
    ],
)
def test_audit_entry_rejects_malformed_fields(overrides: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        _entry(**overrides)


def test_audit_entry_allows_none_policy_id_for_default_deny() -> None:
    entry = _entry(decision=DENY, policy_id=None, reason="DEFAULT_DENY")
    assert entry.policy_id is None


# ---------------------------------------------------------------------------
# DynamoDB writer
# ---------------------------------------------------------------------------


def test_write_builds_contract_compliant_audit_item() -> None:
    table = FakeTable()
    repo = DynamoDBAuditRepository(table, now_fn=lambda: FIXED_NOW)

    stored = repo.write(_entry())

    assert table.items == [stored]
    assert stored == {
        "PK": "AUDIT#hold-123",
        "SK": "TS#2026-12-18T05:30:00+00:00",
        "GSI1PK": "AUDIT#GLOBAL",
        "GSI1SK": "TS#2026-12-18T05:30:00+00:00",
        "hold_id": "hold-123",
        "action": "recommend_switch",
        "resource": "QP-1402@2026-12-18",
        "decision": ALLOW,
        "policy_id": "permit-clean-rebook",
        "engine": "AMAZON_VERIFIED_PERMISSIONS",
        "reason": "permit-clean-rebook",
        "created_at": "2026-12-18T05:30:00+00:00",
        "ttl": int(FIXED_NOW.timestamp()) + 30 * 86400,
    }


def test_write_converts_non_utc_now_to_utc() -> None:
    table = FakeTable()
    ist_offset = timezone(timedelta(hours=5, minutes=30))
    local_now = FIXED_NOW.astimezone(ist_offset)
    repo = DynamoDBAuditRepository(table, now_fn=lambda: local_now)

    stored = repo.write(_entry())

    assert stored["SK"] == "TS#2026-12-18T05:30:00+00:00"
    assert stored["created_at"] == "2026-12-18T05:30:00+00:00"


def test_write_uses_configured_ttl_days() -> None:
    table = FakeTable()
    repo = DynamoDBAuditRepository(table, ttl_days=7, now_fn=lambda: FIXED_NOW)

    stored = repo.write(_entry())

    assert stored["ttl"] == int(FIXED_NOW.timestamp()) + 7 * 86400


def test_write_uses_none_marker_when_policy_id_is_none() -> None:
    table = FakeTable()
    repo = DynamoDBAuditRepository(table, now_fn=lambda: FIXED_NOW)

    stored = repo.write(_entry(decision=DENY, policy_id=None, reason="DEFAULT_DENY"))

    assert stored["decision"] == DENY
    assert stored["policy_id"] == "none"
    assert stored["reason"] == "DEFAULT_DENY"


def test_write_defaults_to_no_hold_for_hold_id() -> None:
    table = FakeTable()
    repo = DynamoDBAuditRepository(table, now_fn=lambda: FIXED_NOW)

    stored = repo.write(_entry(hold_id=DEFAULT_HOLD_ID))

    assert stored["PK"] == "AUDIT#NO_HOLD"
    assert stored["hold_id"] == "NO_HOLD"


@pytest.mark.parametrize("bad_ttl", [0, -1, True, False, "30", 30.0, None])
def test_repository_rejects_invalid_ttl(bad_ttl: Any) -> None:
    with pytest.raises(ValueError):
        DynamoDBAuditRepository(FakeTable(), ttl_days=bad_ttl)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "now_fn",
    [
        lambda: datetime(2026, 12, 18, 5, 30, 0),
        lambda: "2026-12-18T05:30:00+00:00",
        lambda: None,
    ],
)
def test_repository_rejects_naive_or_invalid_now(now_fn: Any) -> None:
    repo = DynamoDBAuditRepository(FakeTable(), now_fn=now_fn)

    with pytest.raises(ValueError):
        repo.write(_entry())


def test_write_propagates_dynamodb_errors() -> None:
    table = FakeTable(error=RuntimeError("table unavailable"))
    repo = DynamoDBAuditRepository(table, now_fn=lambda: FIXED_NOW)

    with pytest.raises(RuntimeError, match="table unavailable"):
        repo.write(_entry())
    assert len(table.items) == 1
