# ClearTail Cascade API — Person 3

This Lambda folder hosts the ClearTail Copilot API, deterministic cascade
computation, Cedar enforcement, and the audit read API. The runtime entry point
is `handler.py`.

| Module | Purpose |
| --- | --- |
| `settings.py` | Reads Lambda environment configuration without side effects. |
| `authorization.py` | Fail-closed adapter over `verifiedpermissions:IsAuthorized` for the live `ClearTail::` policy model. |
| `audit.py` | DynamoDB audit writer + GSI1 audit reader following `contracts/dynamodb-schema.md`. |
| `gate.py` | `PolicyGate`: combines authorization + audit; downgrades ANY allow whose audit write fails. |
| `catalog.py` | 11-airport catalog, curated flights, replay fixture loader, and labelled DynamoDB live snapshot reader. |
| `cascade_service.py` | Runs the time-aware `cleartail_engine.simulate_tail_cascade` replay/live timeline model (with the legacy scalar adapter only as a sparse-data compatibility fallback) and evaluates every alternative through `PolicyGate.recommend_switch`. |
| `copilot.py` | Cedar-gated fact explanation, minimal SigV4 Bedrock Mantle client, strict numeric-claim fact verifier, and deterministic EN/HI template fallback. |
| `handler.py` | API Gateway HTTP API v2 router for the five routes below. |
| `scripts/live_smoke.py` | Stdlib-only live smoke test for the deployed API (no AWS credentials needed). |

## Routes

| Method & path | Behaviour |
| --- | --- |
| `GET /v1/health` | Service metadata (`service`, `region`, `status`, `time_utc`, config flags). Never returns `stub_ok`. |
| `GET /v1/airports?mode=...` | 11 `AirportStatus` records. Modes: `live`, `delhi_meltdown`, `clear_morning`. Replay modes never touch DynamoDB. `live` queries `PK=AIRPORT#<ICAO>` newest-first per airport; missing/failed rows fall back with an explicit `REPLAY_ARCHIVE` label and `data_source_label`. |
| `GET /v1/cascade?flight=...&mode=...` | Deterministic 3-hop cascade (`projected_delay_min`, hops, `fog_lift_eta_ist`, provenance) plus `alternatives` where each candidate is authorized through Cedar `recommend_switch` and audited. Optional `hold_id` links audit rows to a GateHold; defaults to `NO_HOLD`. |
| `POST /v1/copilot` | `{query, lang: "en"\|"hi", flight, mode, hold_id?}`. Gates `view_flight_facts` first; if denied returns a safe message with `cedar_badge: "DENY"` and no flight facts. Otherwise builds the deterministic fact sheet, asks Bedrock Mantle, verifies every numeric token (Devanagari digits included) and rejects completion claims, and falls back to `TEMPLATE_FALLBACK` on any mismatch/throttle/error. |
| `GET /v1/audit?limit=...` | Reads `AUDIT#GLOBAL` from `GSI1` newest-first and returns `records` + `metrics`. Latency/cost values are estimates labelled `source: "ESTIMATED_UNIT_MODEL"` because this Lambda has no CloudWatch read grant. Query failure reports `audit_status: "unavailable"` with empty records, never fabricated data. |

Response shapes match `web/src/types/cleartail.ts` and `web/src/api/cleartailClient.ts`.
No endpoint emits `status: "stub_ok"`.

## Provenance and honesty

- Replay fixtures and fallback profiles are labelled `REPLAY_ARCHIVE`; only
  DynamoDB rows with `source == "LIVE_NOAA"` produce `LIVE_NOAA` weather
  provenance. Mixed live/replay responses report `MIXED_LIVE_AND_REPLAY` in
  `/v1/airports` and label the fallback portion in `data_source_label`.
- Tail rotation uses `PUBLISHED_ROTATION_MODEL`; explanation provenance is
  `BEDROCK_MANTLE` only after numeric verification passes, otherwise
  `TEMPLATE_FALLBACK`.
- Missing or stale live data never becomes unlabelled "live" telemetry.

## Cedar trust boundary

- The AI agent may call only `view_flight_facts`, `recommend_switch`, and
  `notify_pickup_contact` through `PolicyGate`.
- `workflow_finalize_rebook` is for server-side GateHold code only. Its
  `verified_human_confirmation` argument must come from verified GateHold state
  (Gate 2 task-token completion), never from an HTTP request body or LLM tool
  argument. The adapter always uses principal
  `ClearTail::Workflow::"gatehold"` for this action; the agent has no finalize
  method.
- All decision inputs are validated before any AWS call: non-negative integer
  `Long`s (booleans and floats rejected), real booleans, hour in `0..23`, and
  non-empty trimmed resource IDs with no control characters.
- `/v1/copilot` fact verification also allows numbers that appear in the fact
  sheet's `policy_rules` thresholds (550, 90, 7, 120, 4500) so the model can
  explain guardrails without inventing figures.

## Environment variables

| Variable | Required | Notes |
| --- | --- | --- |
| `POLICY_STORE_ID` | yes for ALLOW | Missing/blank makes every decision `DENY` (`POLICY_STORE_NOT_CONFIGURED`). |
| `AWS_REGION` | no | Defaults to `ap-southeast-2`. |
| `TABLE_NAME` | for audit | DynamoDB audit table. Without it, audit writes fail closed (`AUDIT_WRITE_FAILED` for ALLOW) and `/v1/audit` reports `unavailable`. |
| `CEDAR_POLICY_ID_MAP` | recommended | JSON object mapping Verified Permissions generated policy IDs to logical IDs (e.g. `{"<raw>": "forbid-fog-tainted-rebook"}`). Unknown raw IDs are kept as-is. Injected into Lambda envs by `infra/lib/cleartail-stack.ts`. |
| `AUDIT_TTL_DAYS` | no | Defaults to 30. |
| `AUDIO_BUCKET`, `ALERTS_TOPIC_ARN` | voice | Read by `polly_voice/handler.py` (same `commonEnv` in CDK). |
| `BEDROCK_MANTLE_ENDPOINT`, `BEDROCK_MANTLE_MODEL` | copilot | Live Mantle endpoint/model injected by CDK (live model: `google.gemma-3-27b-it`; `openai.gpt-oss-120b` spent all `max_tokens=350` on reasoning and returned `content: null`). If missing, `/v1/copilot` returns `TEMPLATE_FALLBACK` with `AI_NOT_CONFIGURED`; it never claims a model answer. |

The Copilot uses a minimal SigV4-signed OpenAI-compatible client for Bedrock
Mantle (`service = "bedrock-mantle"`, `httpx` from the shared layer). It does
not require the `strands-agents` package in the Lambda bundle. Request failures
are logged by exception type or HTTP status code only (never response bodies)
and produce a labelled `TEMPLATE_FALLBACK`; any 2xx JSON response with
`choices[0].message.content` (string or text parts) or legacy
`choices[0].text` is accepted, and empty/non-JSON/error payloads fall back.

## Fail-closed outcomes

Every failure returns `DENY` with a stable reason:

| Reason | Cause |
| --- | --- |
| `INVALID_INPUT` | Missing or malformed input detected locally. |
| `POLICY_STORE_NOT_CONFIGURED` | `POLICY_STORE_ID` blank; engine not called. |
| `POLICY_ENGINE_ERROR` | SDK/network/timeout exception; only the error code/type is exposed, never the raw message. |
| `POLICY_ENGINE_RESPONSE_INVALID` | Non-empty `errors`, unknown decision, malformed `determiningPolicies`, or ALLOW with no determining permit. |
| `DEFAULT_DENY` | Engine returned DENY with no determining policy. |
| `<logical policy id>` | Engine allowed or denied via a mapped determining policy. |
| `AUDIT_WRITE_FAILED` | Engine allowed, but the audit row could not be written; the outcome is downgraded to DENY. |

Audit rows are always attempted for both ALLOW and DENY, including locally
rejected malformed input (malformed resource IDs are audited under
`INVALID_RESOURCE`). A malformed `hold_id` is not silently rewritten: an ALLOW
is downgraded to `AUDIT_WRITE_FAILED`, and a DENY remains DENY with
`audit_written: false`.

Audit item shape:

```text
PK=AUDIT#<hold_id>  SK=TS#<ISO_UTC>
GSI1PK=AUDIT#GLOBAL GSI1SK=TS#<ISO_UTC>
hold_id, action, resource, decision, policy_id, engine, reason, created_at, ttl
```

No `hold_id` uses the `NO_HOLD` bucket.

## Copilot verification rules

- Engine/Cedar facts come only from deterministic tools (`catalog` +
  `cascade_service` + `gate`); the model is never asked to compute numbers.
- Every numeric token in the model answer must exist in the fact sheet after
  canonicalising commas/leading zeros and converting Devanagari digits.
- Phrases claiming a booking, ticket change, payment, or alert delivery are
  rejected as `DISALLOWED_CLAIM`.
- Empty, oversized, malformed, throttled, or exception-raising model calls fall
  back to the deterministic EN/HI template.

## Live smoke test

`scripts/live_smoke.py` uses only the Python standard library and calls the
public API Gateway URL — no AWS credentials required. It has been verified
7/7 against the live `ap-southeast-2` deployment:

```powershell
python lambdas/cascade_api/scripts/live_smoke.py
```

It prints PASS/WARN/FAIL per check and exits non-zero on any FAIL:

- `/v1/health`: `status == "ok"`, never `stub_ok`; policy store and audit table
  configured; warns if Mantle is unconfigured.
- `/v1/airports?mode=delhi_meltdown`: 11 airports, all labelled `REPLAY_ARCHIVE`.
- `/v1/cascade?flight=6E-214&mode=delhi_meltdown`: `6E-519` DENY with
  `forbid-fog-tainted-rebook`, `QP-1402` ALLOW with `permit-clean-rebook`, both
  **with `cedar_audit_written: true`** (an unmapped raw AVP policy ID is
  reported with a `CEDAR_POLICY_ID_MAP` hint).
- `/v1/audit`: both fresh audit rows present (retries for GSI eventual
  consistency) and `metrics.source == "ESTIMATED_UNIT_MODEL"`.
- `/v1/copilot`: `BEDROCK_MANTLE` only when `verification.accepted == true`;
  a labelled `TEMPLATE_FALLBACK` is a WARN, while `CEDAR_VIEW_DENIED` is a FAIL.
- `/v1/voice`: first call returns a Kajal `en-IN` HTTPS `.mp3` URL with
  `fallback_browser_tts: false`; the identical second call must return
  `cache_hit: true`.

Flags: `--base-url`, `--timeout`, `--region`, `--skip-copilot`, `--skip-voice`,
`--audit-retries`, `--audit-retry-delay`, and `--family-alert` (off by default;
publishes a **real** SNS message and checks the Cedar-gated `family_alert`
result). There are tests for the evaluator logic in `tests/test_live_smoke.py`.

## Tests

```powershell
python -m pytest policies/tests lambdas/cascade_api/tests lambdas/polly_voice/tests
```

Tests use injected fake AVP clients, fake DynamoDB tables, fake Mantle
responses, and fake S3/Polly/SNS clients. No AWS credentials or network calls
are needed. Local suite count after the time-aware engine integration: **425 passed**
(69 Cedar + 288 cascade API + 68 voice).
