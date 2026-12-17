# ClearTail Cascade API — Person 3

This Lambda folder hosts the ClearTail Copilot API and its Cedar enforcement
layer. The runtime entry point is `handler.py`; the modules below are the
completed authorization/audit foundation:

| Module | Purpose |
| --- | --- |
| `settings.py` | Reads Lambda environment configuration without side effects. |
| `authorization.py` | Fail-closed adapter over `verifiedpermissions:IsAuthorized` for the live `ClearTail::` policy model. |
| `audit.py` | DynamoDB audit writer following `contracts/dynamodb-schema.md`. |
| `gate.py` | `PolicyGate`: combines authorization + audit; downgrades ANY allow whose audit write fails. |

`handler.py` is still the route stub while the REST endpoints, deterministic
tools, Strands agent, and fact verifier are implemented.

## Environment variables

| Variable | Required | Notes |
| --- | --- | --- |
| `POLICY_STORE_ID` | yes for ALLOW | Missing/blank makes every decision `DENY` (`POLICY_STORE_NOT_CONFIGURED`). |
| `AWS_REGION` | no | Defaults to `ap-southeast-2`. |
| `TABLE_NAME` | for audit | DynamoDB audit table. |
| `CEDAR_POLICY_ID_MAP` | recommended | JSON object mapping Verified Permissions generated policy IDs to logical IDs (e.g. `{"<raw>": "forbid-fog-tainted-rebook"}`). Unknown raw IDs are kept as-is. |
| `AUDIT_TTL_DAYS` | no | Defaults to 30. |
| `AUDIO_BUCKET`, `ALERTS_TOPIC_ARN` | voice | Used by the Polly voice handler. |
| `BEDROCK_MANTLE_ENDPOINT`, `BEDROCK_MANTLE_MODEL` | copilot | Live Mantle endpoint/model injected by CDK. |

## Trust boundary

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

## Tests

```powershell
python -m pytest policies/tests lambdas/cascade_api/tests
```

Tests use injected fake AVP clients, fake DynamoDB tables, and a fake audit
repository. No AWS credentials or network calls are needed. Coverage includes
request shape, policy-ID mapping, every fail-closed response path, input
validation, audit item shape/TTL, and audit-failure downgrade behavior.
