"""DynamoDB audit repository for Cedar ALLOW/DENY decisions.

Owner: Person 3 (Strands Agent, Cedar & Polly Voice)

Follows `contracts/dynamodb-schema.md`:
  PK      = AUDIT#<hold_id>
  SK      = TS#<ISO_UTC>
  GSI1PK  = AUDIT#GLOBAL
  GSI1SK  = TS#<ISO_UTC>
  ttl     = created_at + 30 days (default)

`AuditRepository` is the interface consumed by the policy gate; the concrete
DynamoDB writer accepts an injected table resource so tests stay offline.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Mapping, Protocol

ALLOW = "ALLOW"
DENY = "DENY"
DEFAULT_HOLD_ID = "NO_HOLD"
INVALID_RESOURCE_LABEL = "INVALID_RESOURCE"
DEFAULT_TTL_DAYS = 30

_MAX_HOLD_ID_LENGTH = 128
_MAX_FIELD_LENGTH = 256
_MAX_RESOURCE_LENGTH = 512


def _valid_text(value: Any, *, max_length: int) -> bool:
    if type(value) is not str:
        return False
    if not value or value != value.strip() or len(value) > max_length:
        return False
    return not any(ord(ch) < 32 for ch in value)


def normalize_hold_id(hold_id: str | None) -> str:
    """Return a safe partition-key component for the hold identifier.

    Requests without a GateHold use the documented `NO_HOLD` bucket. Invalid
    explicit values raise ValueError and are handled by the policy gate as an
    audit failure (fail closed for ALLOW).
    """

    if hold_id is None:
        return DEFAULT_HOLD_ID
    if type(hold_id) is not str:
        raise ValueError("hold_id must be a string or None")
    if not hold_id.strip():
        return DEFAULT_HOLD_ID
    if not _valid_text(hold_id, max_length=_MAX_HOLD_ID_LENGTH):
        raise ValueError("hold_id is malformed")
    return hold_id


def normalize_resource(resource: Any) -> str:
    """Return a safe audit resource label for malformed request identifiers.

    Denied malformed requests still need an audit trail. Replacing an invalid
    resource string with a fixed label keeps the row valid without echoing
    control characters or oversized input into DynamoDB.
    """

    if _valid_text(resource, max_length=_MAX_RESOURCE_LENGTH):
        return resource
    return INVALID_RESOURCE_LABEL


@dataclass(frozen=True)
class AuditEntry:
    hold_id: str
    action: str
    resource: str
    decision: str
    policy_id: str | None
    reason: str
    engine: str = "AMAZON_VERIFIED_PERMISSIONS"

    def __post_init__(self) -> None:
        if not _valid_text(self.hold_id, max_length=_MAX_HOLD_ID_LENGTH):
            raise ValueError("hold_id is malformed")
        if not _valid_text(self.action, max_length=_MAX_FIELD_LENGTH):
            raise ValueError("action is malformed")
        if not _valid_text(self.resource, max_length=_MAX_RESOURCE_LENGTH):
            raise ValueError("resource is malformed")
        if self.decision not in (ALLOW, DENY):
            raise ValueError("decision must be ALLOW or DENY")
        if self.policy_id is not None and not _valid_text(
            self.policy_id, max_length=_MAX_FIELD_LENGTH
        ):
            raise ValueError("policy_id is malformed")
        if not _valid_text(self.reason, max_length=_MAX_FIELD_LENGTH):
            raise ValueError("reason is malformed")
        if not _valid_text(self.engine, max_length=_MAX_FIELD_LENGTH):
            raise ValueError("engine is malformed")


class AuditRepository(Protocol):
    def write(self, entry: AuditEntry) -> Mapping[str, Any]:
        """Persist an audit entry and return the stored item."""
        ...


class DynamoDBAuditRepository:
    """Writes Cedar decisions to the shared DynamoDB audit ledger."""

    def __init__(
        self,
        table: Any,
        *,
        ttl_days: int = DEFAULT_TTL_DAYS,
        now_fn: Callable[[], datetime] | None = None,
    ) -> None:
        if type(ttl_days) is not int or ttl_days <= 0:
            raise ValueError("ttl_days must be a positive integer")
        self._table = table
        self._ttl_days = ttl_days
        self._now_fn = now_fn or (lambda: datetime.now(timezone.utc))

    def _now(self) -> datetime:
        now = self._now_fn()
        if not isinstance(now, datetime) or now.tzinfo is None:
            raise ValueError("now_fn must return a timezone-aware datetime")
        return now.astimezone(timezone.utc)

    def write(self, entry: AuditEntry) -> Mapping[str, Any]:
        now = self._now()
        timestamp = now.isoformat()
        ttl = int(now.timestamp()) + self._ttl_days * 86400
        item: dict[str, Any] = {
            "PK": f"AUDIT#{entry.hold_id}",
            "SK": f"TS#{timestamp}",
            "GSI1PK": "AUDIT#GLOBAL",
            "GSI1SK": f"TS#{timestamp}",
            "hold_id": entry.hold_id,
            "action": entry.action,
            "resource": entry.resource,
            "decision": entry.decision,
            "policy_id": entry.policy_id or "none",
            "engine": entry.engine,
            "reason": entry.reason,
            "created_at": timestamp,
            "ttl": ttl,
        }
        self._table.put_item(Item=item)
        return item
