from __future__ import annotations

import copy
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

import pytest

TESTS_DIR = Path(__file__).resolve().parent
CASCADE_API_DIR = TESTS_DIR.parent
REPO_ROOT = CASCADE_API_DIR.parents[1]
ENGINE_SRC = REPO_ROOT / "engine" / "src"

for path in (CASCADE_API_DIR, ENGINE_SRC):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from settings import Settings  # noqa: E402

FIXED_NOW = datetime(2026, 12, 17, 4, 0, 0, tzinfo=timezone.utc)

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


def make_settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "policy_store_id": "store-test",
        "region": "ap-southeast-2",
        "table_name": "table-test",
        "audio_bucket": "audio-bucket",
        "alerts_topic_arn": "arn:aws:sns:ap-southeast-2:111122223333:ClearTailAlerts",
        "bedrock_mantle_endpoint": "https://bedrock-mantle.test/v1/chat/completions",
        "bedrock_mantle_model": "openai.gpt-oss-120b",
        "policy_id_map": dict(POLICY_ID_MAP),
        "audit_ttl_days": 30,
    }
    values.update(overrides)
    return Settings(**values)


def ticking_clock(start: datetime = FIXED_NOW, step_seconds: int = 1) -> Callable[[], datetime]:
    state = {"now": start}

    def _next() -> datetime:
        current = state["now"]
        state["now"] = current + timedelta(seconds=step_seconds)
        return current

    return _next


def avp_allow(raw_id: str) -> dict[str, Any]:
    return {
        "decision": "ALLOW",
        "determiningPolicies": [{"policyId": raw_id}],
        "errors": [],
    }


def avp_deny(raw_id: str | None = None) -> dict[str, Any]:
    return {
        "decision": "DENY",
        "determiningPolicies": [{"policyId": raw_id}] if raw_id else [],
        "errors": [],
    }


def _unwrap(value: Any) -> Any:
    if isinstance(value, dict):
        for key in ("long", "boolean", "string"):
            if key in value:
                return value[key]
    return value


def cedar_simulator(request: dict[str, Any]) -> dict[str, Any]:
    """Simulates the live ClearTail:: Cedar policy set using AVP request shape."""

    action = request["action"]["actionId"]
    principal = request["principal"]
    context_raw = request.get("context", {}).get("contextMap", {})
    context = {key: _unwrap(value) for key, value in context_raw.items()}

    resource_ident = request["resource"]
    resource_attrs: dict[str, Any] = {}
    for entity in request.get("entities", {}).get("entityList", []):
        if entity.get("identifier") == resource_ident:
            resource_attrs = {
                key: _unwrap(value)
                for key, value in entity.get("attributes", {}).items()
            }

    if action == "view_flight_facts":
        if principal.get("entityType") == "ClearTail::Agent":
            return avp_allow("raw-view")
        return avp_deny()

    if action == "recommend_switch":
        rvr = resource_attrs.get("upstream_min_rvr_m")
        touches = resource_attrs.get("touches_lvp_hub")
        fare = resource_attrs.get("fare_delta_inr")
        budget = context.get("max_budget_inr")
        age = context.get("metar_age_min")
        if not all(isinstance(v, int) and not isinstance(v, bool) for v in (rvr, fare, budget, age)):
            return avp_allow("raw-clean")
        if touches is not False:
            return avp_deny("raw-fog")
        if rvr < 550:
            return avp_deny("raw-fog")
        if fare > budget:
            return avp_deny("raw-over-budget")
        if age > 90:
            return avp_deny("raw-stale")
        return avp_allow("raw-clean")

    if action == "notify_pickup_contact":
        consent = context.get("family_alert_consent")
        hour = context.get("local_hour_ist")
        delay = context.get("projected_delay_min")
        if consent is not True:
            return avp_deny("raw-unconsented")
        if isinstance(hour, int) and hour < 7 and isinstance(delay, int) and delay <= 120:
            return avp_deny("raw-quiet")
        return avp_allow("raw-consented-notify")

    if action == "finalize_rebook":
        if (
            principal.get("entityType") == "ClearTail::Workflow"
            and context.get("human_confirmation_verified") is True
        ):
            return avp_allow("raw-verified-finalize")
        return avp_deny("raw-human-confirm")

    return avp_deny()


class FakeAVP:
    def __init__(
        self,
        handler: Callable[[dict[str, Any]], Any] | None = None,
        *,
        response: Any = None,
        error: Exception | None = None,
    ) -> None:
        self.handler = handler
        self.response = response
        self.error = error
        self.calls: list[dict[str, Any]] = []

    def is_authorized(self, **kwargs: Any) -> Any:
        self.calls.append(copy.deepcopy(kwargs))
        if self.error is not None:
            raise self.error
        if self.handler is not None:
            return self.handler(kwargs)
        if self.response is not None:
            return copy.deepcopy(self.response)
        return avp_deny()


class FakeTable:
    """Minimal DynamoDB Table fake: put/get + airport and GSI1 audit queries."""

    def __init__(
        self,
        *,
        put_error: Exception | None = None,
        query_error: Exception | None = None,
        fail_put_pk_prefix: str | None = None,
    ) -> None:
        self.items: dict[tuple[str, str], dict[str, Any]] = {}
        self.put_calls: list[dict[str, Any]] = []
        self.query_calls: list[dict[str, Any]] = []
        self.put_error = put_error
        self.query_error = query_error
        self.fail_put_pk_prefix = fail_put_pk_prefix

    def put_item(self, *, Item: dict[str, Any]) -> dict[str, Any]:
        self.put_calls.append(copy.deepcopy(Item))
        if self.put_error is not None:
            raise self.put_error
        if self.fail_put_pk_prefix and str(Item.get("PK", "")).startswith(
            self.fail_put_pk_prefix
        ):
            raise RuntimeError("write rejected")
        self.items[(Item["PK"], Item["SK"])] = copy.deepcopy(Item)
        return {"ResponseMetadata": {"HTTPStatusCode": 200}}

    def get_item(self, *, Key: dict[str, Any]) -> dict[str, Any]:
        item = self.items.get((Key["PK"], Key["SK"]))
        return {"Item": copy.deepcopy(item)} if item is not None else {}

    def query(self, **kwargs: Any) -> dict[str, Any]:
        self.query_calls.append(copy.deepcopy(kwargs))
        if self.query_error is not None:
            raise self.query_error
        values = kwargs.get("ExpressionAttributeValues", {})
        index = kwargs.get("IndexName")
        reverse = not kwargs.get("ScanIndexForward", True)
        limit = kwargs.get("Limit")

        if index == "GSI1" and values.get(":gpk") == "AUDIT#GLOBAL":
            matching = [
                copy.deepcopy(item)
                for item in self.items.values()
                if item.get("GSI1PK") == "AUDIT#GLOBAL"
            ]
            matching.sort(key=lambda item: item.get("GSI1SK", ""), reverse=reverse)
            # Honour ExclusiveStartKey for pagination tests: continue strictly
            # after the item with the given Sort Key.
            start_key = kwargs.get("ExclusiveStartKey")
            if isinstance(start_key, dict):
                start_sk = start_key.get("SK")
                if isinstance(start_sk, str):
                    for index, entry in enumerate(matching):
                        if entry.get("SK") == start_sk:
                            matching = matching[index + 1 :]
                            break
            page = matching[:limit] if isinstance(limit, int) else matching
            response: dict[str, Any] = {"Items": page}
            if isinstance(limit, int) and len(matching) > limit:
                response["LastEvaluatedKey"] = {
                    "PK": page[-1]["PK"],
                    "SK": page[-1]["SK"],
                }
            return response

        if index:
            return {"Items": []}

        pk_value = values.get(":pk")
        matching = [
            copy.deepcopy(item)
            for item in self.items.values()
            if item.get("PK") == pk_value
        ]
        matching.sort(key=lambda item: item.get("SK", ""), reverse=reverse)
        page = matching[:limit] if isinstance(limit, int) else matching
        return {"Items": page}

    def audit_puts(self) -> list[dict[str, Any]]:
        return [item for item in self.put_calls if str(item.get("PK", "")).startswith("AUDIT#")]


@pytest.fixture
def clock() -> Callable[[], datetime]:
    return ticking_clock()


@pytest.fixture
def table() -> FakeTable:
    return FakeTable()


@pytest.fixture
def avp() -> FakeAVP:
    return FakeAVP(cedar_simulator)


@pytest.fixture
def services(table: FakeTable, avp: FakeAVP, clock: Callable[[], datetime]):
    from handler import make_services

    return make_services(
        make_settings(),
        table=table,
        avp_client=avp,
        mantle=None,
        now_fn=clock,
    )


def api_event(
    method: str,
    path: str,
    *,
    query: dict[str, str] | None = None,
    raw_query: str | None = None,
    body: Any = None,
    raw_body: str | None = None,
    base64_encode: bool = False,
) -> dict[str, Any]:
    event: dict[str, Any] = {
        "rawPath": path,
        "requestContext": {"http": {"method": method}},
        "headers": {"content-type": "application/json"},
    }
    if query is not None:
        event["queryStringParameters"] = dict(query)
    if raw_query is not None:
        event["rawQueryString"] = raw_query
    if body is not None:
        raw_body = __import__("json").dumps(body)
    if raw_body is not None:
        if base64_encode:
            import base64

            event["body"] = base64.b64encode(raw_body.encode("utf-8")).decode("ascii")
            event["isBase64Encoded"] = True
        else:
            event["body"] = raw_body
    return event
