"""Runtime settings for the ClearTail cascade API Lambda.

Owner: Person 3 (Strands Agent, Cedar & Polly Voice)

All values come from Lambda environment variables injected by the CDK stack.
The module deliberately performs no AWS calls and has no third-party imports so
it can be unit-tested locally.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Any, Mapping

DEFAULT_REGION = "ap-southeast-2"
DEFAULT_AUDIT_TTL_DAYS = 30


def _parse_policy_id_map(raw: str | None) -> dict[str, str]:
    """Parse CEDAR_POLICY_ID_MAP (JSON object of raw AVP id -> logical id).

    A missing or malformed map is not fatal: authorization still works, but
    audit reason codes fall back to the raw Verified Permissions policy ID.
    """

    if not raw:
        return {}
    try:
        parsed: Any = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    if not isinstance(parsed, dict):
        return {}
    result: dict[str, str] = {}
    for raw_id, logical_id in parsed.items():
        if (
            isinstance(raw_id, str)
            and raw_id.strip()
            and isinstance(logical_id, str)
            and logical_id.strip()
        ):
            result[raw_id.strip()] = logical_id.strip()
    return result


def _parse_positive_int(raw: str | None, default: int) -> int:
    if raw is None:
        return default
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return default
    return value if value > 0 else default


@dataclass(frozen=True)
class Settings:
    policy_store_id: str = ""
    region: str = DEFAULT_REGION
    table_name: str = ""
    audio_bucket: str = ""
    alerts_topic_arn: str = ""
    bedrock_mantle_endpoint: str = ""
    bedrock_mantle_model: str = ""
    policy_id_map: Mapping[str, str] = field(default_factory=dict)
    audit_ttl_days: int = DEFAULT_AUDIT_TTL_DAYS

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> "Settings":
        env = os.environ if environ is None else environ
        return cls(
            policy_store_id=(env.get("POLICY_STORE_ID") or "").strip(),
            region=(env.get("AWS_REGION") or DEFAULT_REGION).strip() or DEFAULT_REGION,
            table_name=(env.get("TABLE_NAME") or "").strip(),
            audio_bucket=(env.get("AUDIO_BUCKET") or "").strip(),
            alerts_topic_arn=(env.get("ALERTS_TOPIC_ARN") or "").strip(),
            bedrock_mantle_endpoint=(env.get("BEDROCK_MANTLE_ENDPOINT") or "").strip(),
            bedrock_mantle_model=(env.get("BEDROCK_MANTLE_MODEL") or "").strip(),
            policy_id_map=_parse_policy_id_map(env.get("CEDAR_POLICY_ID_MAP")),
            audit_ttl_days=_parse_positive_int(
                env.get("AUDIT_TTL_DAYS"), DEFAULT_AUDIT_TTL_DAYS
            ),
        )
