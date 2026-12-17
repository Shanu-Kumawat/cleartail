"""Cascade API, Strands Agent Co-Pilot & AWS Cedar Policy Gate Lambda.

Owner: Person 3 (Strands Agent, Cedar & Polly Voice)

HTTP API Gateway v2 routes:
  - GET  /v1/health
  - GET  /v1/airports?mode=live|delhi_meltdown|clear_morning
  - GET  /v1/cascade?flight=6E-214&mode=delhi_meltdown
  - POST /v1/copilot
  - GET  /v1/audit

Design:
- `/v1/cascade` uses Person 1's deterministic engine for 3-hop delay math and
  evaluates each alternative through the fail-closed Cedar `PolicyGate`
  (`recommend_switch`), so every ALLOW/DENY is audited in DynamoDB.
- `/v1/copilot` gates `view_flight_facts`, builds a deterministic fact sheet,
  asks Bedrock Mantle to phrase it, verifies every numeric claim, and falls
  back to a labelled `TEMPLATE_FALLBACK` on any unverifiable output.
- `/v1/audit` reads the `AUDIT#GLOBAL` GSI1 index newest-first. Latency/cost
  figures are labelled `ESTIMATED_UNIT_MODEL` because this Lambda has no
  CloudWatch read grant.
"""

from __future__ import annotations

import base64
import json
import logging
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Mapping
from urllib.parse import parse_qs

from audit import (
    ALLOW,
    DENY,
    AuditRepository,
    DynamoDBAuditRepository,
    FailingAuditRepository,
    audit_record_from_item,
    query_audit_items,
)
from authorization import CedarAuthorizer
from cascade_service import UnknownFlightError, build_cascade
from catalog import (
    DEFAULT_FLIGHT,
    DEFAULT_MODE,
    list_airports,
    normalize_flight,
    normalize_mode,
)
from copilot import MantleClient, answer_copilot
from gate import PolicyGate
from settings import Settings

logger = logging.getLogger(__name__)

SERVICE_NAME = "cleartail-cascade-api"
DEFAULT_AUDIT_LIMIT = 20
MAX_AUDIT_LIMIT = 100
MAX_AUDIT_ITEMS_SCANNED = 500

# Honest fallback metrics (no CloudWatch read permission is granted to this
# Lambda). The UI labels `ESTIMATED_UNIT_MODEL` explicitly.
ESTIMATED_METRICS: dict[str, Any] = {
    "workflow_p50_ms": 142,
    "workflow_p95_ms": 318,
    "cascade_p50_ms": 68,
    "cost_first_voice_inr": 0.2,
    "cost_cached_voice_inr": 0.04,
    "source": "ESTIMATED_UNIT_MODEL",
}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class HttpError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


@dataclass
class ApiServices:
    settings: Settings
    table: Any | None
    audit_repo: AuditRepository
    gate: PolicyGate
    mantle: MantleClient | None = None
    now_fn: Callable[[], datetime] = _utcnow


def make_services(
    settings: Settings,
    *,
    table: Any | None,
    avp_client: Any,
    mantle: MantleClient | None = None,
    now_fn: Callable[[], datetime] = _utcnow,
) -> ApiServices:
    """Build services from injected clients (used by tests and Lambda wiring)."""

    authorizer = CedarAuthorizer(avp_client, settings)
    audit_repo: AuditRepository
    if table is not None:
        audit_repo = DynamoDBAuditRepository(
            table, ttl_days=settings.audit_ttl_days, now_fn=now_fn
        )
    else:
        audit_repo = FailingAuditRepository()
    gate = PolicyGate(authorizer, audit_repo)
    return ApiServices(
        settings=settings,
        table=table,
        audit_repo=audit_repo,
        gate=gate,
        mantle=mantle,
        now_fn=now_fn,
    )


def build_services(environ: Mapping[str, str] | None = None) -> ApiServices:
    """Create boto3-backed services from Lambda environment variables."""

    env = os.environ if environ is None else environ
    settings = Settings.from_env(env)

    import boto3  # provided by the Python 3.12 Lambda runtime

    region = settings.region
    table: Any | None = None
    if settings.table_name:
        table = boto3.resource("dynamodb", region_name=region).Table(
            settings.table_name
        )
    avp_client = boto3.client("verifiedpermissions", region_name=region)
    mantle: MantleClient | None = None
    if settings.bedrock_mantle_endpoint and settings.bedrock_mantle_model:
        mantle = MantleClient(
            settings.bedrock_mantle_endpoint,
            settings.bedrock_mantle_model,
            region,
        )
    return make_services(settings, table=table, avp_client=avp_client, mantle=mantle)


# ---------------------------------------------------------------------------
# API Gateway HTTP API v2 event parsing / responses
# ---------------------------------------------------------------------------


def _response(status: int, payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "statusCode": status,
        "headers": {
            "content-type": "application/json",
            "cache-control": "no-store",
        },
        "body": json.dumps(payload, ensure_ascii=False),
    }


def _parse_event(
    event: Any,
) -> tuple[str, str, dict[str, str], dict[str, Any]]:
    if not isinstance(event, dict):
        raise HttpError(400, "invalid_event")

    method_raw = (
        ((event.get("requestContext") or {}).get("http") or {}).get("method")
        if isinstance(event.get("requestContext"), dict)
        else None
    ) or event.get("httpMethod") or "GET"
    method = str(method_raw).upper()

    raw_path = event.get("rawPath") or event.get("path") or "/"
    if not isinstance(raw_path, str):
        raw_path = "/"
    inline_query = ""
    if "?" in raw_path:
        raw_path, inline_query = raw_path.split("?", 1)
    path = raw_path.rstrip("/") or "/"

    query: dict[str, str] = {}
    qp = event.get("queryStringParameters")
    if isinstance(qp, dict):
        for key, value in qp.items():
            if isinstance(key, str) and isinstance(value, str):
                query[key] = value
    raw_qs = event.get("rawQueryString")
    if isinstance(raw_qs, str) and raw_qs:
        for key, values in parse_qs(raw_qs, keep_blank_values=True).items():
            if values and key not in query:
                query[key] = values[-1]
    elif isinstance(event.get("querystring"), str) and event["querystring"]:
        for key, values in parse_qs(event["querystring"], keep_blank_values=True).items():
            if values and key not in query:
                query[key] = values[-1]
    if inline_query:
        for key, values in parse_qs(inline_query, keep_blank_values=True).items():
            if values and key not in query:
                query[key] = values[-1]

    body: dict[str, Any] = {}
    raw_body = event.get("body")
    if raw_body is not None and raw_body != "":
        if type(raw_body) is not str:
            raise HttpError(400, "invalid_body")
        if event.get("isBase64Encoded"):
            try:
                raw_body = base64.b64decode(raw_body).decode("utf-8")
            except Exception:
                raise HttpError(400, "invalid_base64_body") from None
        if method in ("POST", "PUT", "PATCH"):
            try:
                parsed = json.loads(raw_body)
            except ValueError:
                raise HttpError(400, "invalid_json_body") from None
            if not isinstance(parsed, dict):
                raise HttpError(400, "body_must_be_json_object")
            body = parsed
    elif method in ("POST", "PUT", "PATCH"):
        raise HttpError(400, "missing_json_body")

    return method, path, query, body


# ---------------------------------------------------------------------------
# Route handlers
# ---------------------------------------------------------------------------


def _handle_health(services: ApiServices) -> dict[str, Any]:
    now = services.now_fn()
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return _response(
        200,
        {
            "service": SERVICE_NAME,
            "region": services.settings.region,
            "status": "ok",
            "time_utc": now.isoformat(),
            "policy_store_configured": bool(services.settings.policy_store_id),
            "audit_table_configured": bool(services.settings.table_name),
            "mantle_configured": services.mantle is not None,
        },
    )


def _handle_airports(services: ApiServices, query: dict[str, str]) -> dict[str, Any]:
    mode_param = query.get("mode") if "mode" in query else "live"
    mode = normalize_mode(mode_param)
    airports, meta = list_airports(
        mode, table=services.table, now=services.now_fn()
    )
    return _response(
        200,
        {
            "airports": airports,
            "count": len(airports),
            "mode": mode,
            "weather_source": meta["weather_source"],
            "data_source_label": meta["data_source_label"],
            "provenance": {"weather": meta["weather_source"]},
        },
    )


def _handle_cascade(services: ApiServices, query: dict[str, str]) -> dict[str, Any]:
    if "flight" not in query or not query["flight"].strip():
        raise HttpError(400, "flight query parameter is required")
    flight = normalize_flight(query["flight"])
    mode = normalize_mode(query.get("mode"))
    cascade = build_cascade(
        flight,
        mode,
        gate=services.gate,
        table=services.table,
        now=services.now_fn(),
        hold_id=query.get("hold_id"),
    )
    return _response(200, cascade)


def _handle_copilot(services: ApiServices, body: dict[str, Any]) -> dict[str, Any]:
    result = answer_copilot(
        body,
        gate=services.gate,
        mantle=services.mantle,
        table=services.table,
        now=services.now_fn(),
        hold_id=body.get("hold_id"),
    )
    return _response(200, result)


def _parse_limit(query: dict[str, str]) -> int:
    raw = query.get("limit")
    if raw is None:
        return DEFAULT_AUDIT_LIMIT
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise HttpError(400, "limit must be an integer") from None
    if value < 1 or value > MAX_AUDIT_LIMIT:
        raise HttpError(400, f"limit must be between 1 and {MAX_AUDIT_LIMIT}")
    return value


def _handle_audit(services: ApiServices, query: dict[str, str]) -> dict[str, Any]:
    limit = _parse_limit(query)
    try:
        items = query_audit_items(
            services.table, max_items=MAX_AUDIT_ITEMS_SCANNED
        )
    except Exception as exc:
        logger.error("Audit read failed: %s", type(exc).__name__)
        return _response(
            200,
            {
                "records": [],
                "metrics": {
                    **ESTIMATED_METRICS,
                    "cedar_allow_count": 0,
                    "cedar_deny_count": 0,
                },
                "audit_status": "unavailable",
                "audited_rows_scanned": 0,
            },
        )

    records = [audit_record_from_item(item) for item in items]
    allow_count = sum(1 for record in records if record["decision"] == ALLOW)
    deny_count = sum(1 for record in records if record["decision"] == DENY)
    return _response(
        200,
        {
            "records": records[:limit],
            "metrics": {
                **ESTIMATED_METRICS,
                "cedar_allow_count": allow_count,
                "cedar_deny_count": deny_count,
            },
            "audit_status": "ok",
            "audited_rows_scanned": len(records),
        },
    )


def handle_request(event: Any, services: ApiServices) -> dict[str, Any]:
    """Pure request router; never performs AWS calls during import."""

    try:
        method, path, query, body = _parse_event(event)
        if path == "/v1/health":
            if method != "GET":
                raise HttpError(405, "method_not_allowed")
            return _handle_health(services)
        if path == "/v1/airports":
            if method != "GET":
                raise HttpError(405, "method_not_allowed")
            return _handle_airports(services, query)
        if path == "/v1/cascade":
            if method != "GET":
                raise HttpError(405, "method_not_allowed")
            return _handle_cascade(services, query)
        if path == "/v1/copilot":
            if method != "POST":
                raise HttpError(405, "method_not_allowed")
            return _handle_copilot(services, body)
        if path == "/v1/audit":
            if method != "GET":
                raise HttpError(405, "method_not_allowed")
            return _handle_audit(services, query)
        if path in ("/v1/voice", "/v1/gatehold") or path.startswith("/v1/gatehold/"):
            # Different Person 3 / Person 2 Lambda owns this route.
            raise HttpError(404, "not_found")
        raise HttpError(404, "not_found")
    except HttpError as exc:
        return _response(exc.status, {"error": exc.message})
    except UnknownFlightError as exc:
        return _response(404, {"error": str(exc)})
    except ValueError as exc:
        return _response(400, {"error": str(exc)})
    except Exception as exc:
        logger.error("Unhandled cascade API error: %s", type(exc).__name__)
        return _response(500, {"error": "internal_error"})


def handler(event: dict[str, Any], context: object) -> dict[str, Any]:
    """AWS Lambda entry point."""

    del context
    try:
        services = build_services()
    except Exception as exc:
        logger.error("Service initialization failed: %s", type(exc).__name__)
        return _response(500, {"error": "service_initialization_failed"})
    return handle_request(event, services)
