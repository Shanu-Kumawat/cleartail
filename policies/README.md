# ClearTail Cedar Policies — Person 3

Fail-closed Cedar guardrails for the ClearTail AI Copilot. The core rule is:

> **Code decides. AI explains. Cedar enforces. A human confirms consequential actions.**

This directory is owned by Person 3. It contains the Cedar schema, policy
source, local `cedarpy` tests (no AWS access required), and policy
documentation.

## Current status

- The schema and policy set are aligned to the live `ClearTail::` namespace and
  the request shape used by the deployed Amazon Verified Permissions policy
  store and GateHold workflow.
- The live policy store (`ap-southeast-2`) now carries all **10 hardened Cedar
  policies** (4 narrow permits + 6 forbids, no blanket permit).
- Local Cedar tests pass: **69 passed** (`policies/tests`). Together with the
  mocked cascade API and voice tests the local suite is **425 passed**.
- CI installs `cedarpy==4.12.2` and runs `policies/tests`,
  `lambdas/cascade_api/tests`, `lambdas/polly_voice/tests`,
  `lambdas/metar_ingest/tests`, and `lambdas/workflow_api/tests`.
- The fail-closed Verified Permissions adapter, deterministic cascade engine
  wiring, Mantle copilot + fact verifier, DynamoDB audit writer/reader, and
  Polly voice handler live in `lambdas/cascade_api/` and `lambdas/polly_voice/`
  with mocked tests.
- `CEDAR_POLICY_ID_MAP` is injected into the Lambda environments (`cascade_api`,
  `polly_voice`, and `workflow_api`), and `PollyVoiceFn` has
  `verifiedpermissions:IsAuthorized`, so audit rows and API reason codes use
  the stable logical `@id`s.
- Live smoke test (`lambdas/cascade_api/scripts/live_smoke.py`) passed 7/7 on
  `https://je81la0ru6.execute-api.ap-southeast-2.amazonaws.com`: real Cedar
  DENY/ALLOW with audit rows, verified Mantle copilot answer, and Polly `Kajal`
  MP3 URL with cache hit.
- Live NOAA ingest (`metar_ingest`) is deployed and populating `PK=AIRPORT#<ICAO>`
  rows across all 11 airports, so `/v1/airports?mode=live` and
  `/v1/cascade?mode=live` serve live `LIVE_NOAA` telemetry (with explicit
  `REPLAY_ARCHIVE` fallback if any airport snapshot is absent).

## Policy model

Principals and resources use the `ClearTail::` namespace:

- Principal: `ClearTail::Agent::"cleartail-copilot"` (AI copilot)
- Principal: `ClearTail::Workflow::"gatehold"` (server-side GateHold workflow)
- Resource: `ClearTail::FlightOption::"<candidate_id>"` with required resource
  attributes `upstream_min_rvr_m: Long`, `touches_lvp_hub: Boolean`,
  `fare_delta_inr: Long`
- Action: `ClearTail::Action::"<action>"`

There is deliberately **no blanket permit**. Any action not matched by one of
the four narrow permits below is denied by Cedar's default-deny semantics.

### Narrow permits (4)

| @id | Principal / action | When it permits |
| --- | --- | --- |
| `permit-view-flight-facts` | `Agent::"cleartail-copilot"` → `view_flight_facts` | Read-only flight-fact retrieval. No side effects. |
| `permit-clean-rebook` | `Agent::"cleartail-copilot"` → `recommend_switch` | All safety facts are present and valid: `upstream_min_rvr_m >= 550`, `touches_lvp_hub == false`, `fare_delta_inr <= max_budget_inr`, `metar_age_min <= 90`, all non-negative. Authorizes a **recommendation only**, never booking/cancellation/finalization. |
| `permit-consented-notify` | `Agent::"cleartail-copilot"` → `notify_pickup_contact` | `family_alert_consent == true`, `local_hour_ist` in `0..23`, `projected_delay_min >= 0`, and either `local_hour_ist >= 7` or `projected_delay_min > 120`. |
| `permit-verified-finalize` | `Workflow::"gatehold"` → `finalize_rebook` | Server-verified `human_confirmation_verified == true`. The AI agent has no permit for this action. |

### Guardrail forbids (6)

| # | @id | Action | Denies when |
| --- | --- | --- | --- |
| 1 | `forbid-fog-tainted-rebook` | `recommend_switch` | `upstream_min_rvr_m < 550` **or** `touches_lvp_hub == true`. |
| 2 | `forbid-over-budget-switch` | `recommend_switch` | `fare_delta_inr > max_budget_inr`. Equal to budget is allowed. |
| 3 | `require-human-confirm-rebook` | `finalize_rebook` | Principal is the AI agent, **or** `human_confirmation_verified` is not explicitly `true`. |
| 4 | `forbid-unconsented-family-alert` | `notify_pickup_contact` | Consent is not explicitly `true` (false or absent). |
| 5 | `forbid-quiet-hours-alert` | `notify_pickup_contact` | `local_hour_ist < 7` **and** `projected_delay_min <= 120`. Before 07:00 IST, only delays greater than 120 minutes may alert. |
| 6 | `forbid-stale-metar-advice` | `recommend_switch` | `metar_age_min > 90`. |

Policy 3 models finalization as a server-side workflow action. Cedar cannot
verify the origin of a context value, so the API/adapter must never populate
`human_confirmation_verified` from client input or LLM tool arguments. The
adapter exposes finalization only through a dedicated method that uses the
`Workflow::"gatehold"` principal and requires a boolean derived from
server-side GateHold state.

## Schema (`policies/schema.json`)

All attributes on `FlightOption` and all action context attributes are
required. Facts for `recommend_switch` live on the `FlightOption` resource;
budget/METAR freshness live in action context. Consent/quiet-hour facts live in
`notify_pickup_contact` context.

| Action | Allowed principals | Resource attributes | Context attributes |
| --- | --- | --- | --- |
| `view_flight_facts` | `Agent` | any `FlightOption` | none (empty record) |
| `recommend_switch` | `Agent` | `upstream_min_rvr_m`, `touches_lvp_hub`, `fare_delta_inr` | `max_budget_inr`, `metar_age_min` |
| `notify_pickup_contact` | `Agent` | any `FlightOption` | `family_alert_consent`, `local_hour_ist`, `projected_delay_min` |
| `finalize_rebook` | `Agent`, `Workflow` | any `FlightOption` | `human_confirmation_verified` |

`Agent` is listed for `finalize_rebook` in the schema so an agent request is
explicitly denied by `require-human-confirm-rebook` (with a determining policy
ID) rather than only rejected as a malformed request. It is still never
permitted: `permit-verified-finalize` matches only `Workflow::"gatehold"`.

## Fail-closed behavior and boundaries

- Every attribute read in a policy is guarded with `has`, and every permit
  repeats its safety checks, so missing or malformed data cannot fall through
  to an unconditional allow. The adapter still validates all types, presence,
  and ranges before calling `IsAuthorized`; malformed input becomes `DENY` and
  is audited.
- Locally, a missing/wrongly typed required attribute makes Cedar request
  construction or entity parsing fail (`Decision.NoDecision` with diagnostics
  errors). The live adapter never forwards an unvalidated request and treats
  provider `errors`, unknown decisions, SDK exceptions, timeouts, or malformed
  responses as `DENY`.
- Because the live policy store currently runs with validation mode `OFF` and
  no schema attached, request validation in the adapter is the primary guard
  against missing fields; the policy conditions provide the second layer.
- In Cedar, `forbid` overrides `permit`.
- Boundaries:
  - RVR `549` → DENY, `550` → ALLOW (when all other checks pass).
  - `touches_lvp_hub: true` → DENY even with high RVR.
  - `fare_delta_inr == max_budget_inr` → ALLOW; `fare_delta_inr > max_budget_inr` → DENY.
  - `metar_age_min == 90` → ALLOW; `metar_age_min == 91` → DENY with `forbid-stale-metar-advice`.
  - Quiet hours: hour `6` with delay `120` → DENY; hour `6` with delay `121` → ALLOW; hour `7` with delay `0` → ALLOW.
  - Negative numbers, booleans/strings in numeric fields, floats in `Long`
    fields, hours outside `0..23`, unexpected context attributes, unknown
    principals/actions/resource types fail closed.

## Local tests

Tests in `policies/tests/test_policies.py` evaluate the actual Cedar policy
text with `cedarpy==4.12.2` (pinned in `policies/pyproject.toml`). They need no
AWS credentials. The fixture in
`policies/tests/fixtures/switch_cases.json` is marked
`PROVISIONAL_CONTRACT_FIXTURE` and labelled `REPLAY`; it will be replaced by
Person 1's canonical engine/candidate output when that contract is agreed.

Coverage includes: schema/policy validation, policy-set shape (4 permits, 6
forbids, no blanket permit), VILK/VABB scenarios, all threshold boundaries,
consent and quiet-hours combinations, forged/unverified finalization attempts,
missing fields, wrong types, out-of-range values, extra context, unknown
actions/resource types/principals, and actions without a permit.

From the repository root, with Python 3.12+:

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install "cedarpy==4.12.2" "pytest>=8.3.0"
.venv\Scripts\python -m pytest policies/tests lambdas/cascade_api/tests
```

POSIX equivalent:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install "cedarpy==4.12.2" "pytest>=8.3.0"
.venv/bin/python -m pytest policies/tests lambdas/cascade_api/tests
```

CI note: `.github/workflows/ci.yml` installs `cedarpy==4.12.2` and runs
`pytest policies/tests lambdas/cascade_api/tests lambdas/polly_voice/tests`
(plus the other team suites).

## Demonstration: VILK DENY → VABB ALLOW (recommendation only)

- **VILK (Lucknow) alternative, 11:45:** `upstream_min_rvr_m = 175`,
  `touches_lvp_hub = true`, `fare_delta_inr = 2000`, `max_budget_inr = 4500`,
  `metar_age_min = 12` → **DENY**, determining policy
  `forbid-fog-tainted-rebook`.
- **VABB (Mumbai) alternative, 12:15:** `upstream_min_rvr_m = 6000`,
  `touches_lvp_hub = false`, `fare_delta_inr = 2800`, `max_budget_inr = 4500`,
  `metar_age_min = 12` → **ALLOW** for `recommend_switch` only, determining
  policy `permit-clean-rebook`. This is **not** authorization to book; human
  confirmation remains mandatory.

Note: the brief's Scenario A lists fare delta ₹2,000 for VILK while
`contracts/fixtures/sample_cascade.json` lists ₹1,900. The provisional policy
fixture uses the brief's value; both produce the same DENY due to fog.

## Policy IDs and audit reason codes

Each policy has an `@id("...")` annotation. Local `cedarpy` evaluation returns
those annotations as determining policies. Amazon Verified Permissions returns
service-generated policy IDs in `determiningPolicies`.

The cascade API adapter accepts `CEDAR_POLICY_ID_MAP`, a JSON object mapping
generated Verified Permissions policy IDs to logical IDs such as
`forbid-fog-tainted-rebook`. If a raw ID is absent from the map, it is preserved
as the reason code so nothing is silently mislabelled. The CDK stack injects
this env var into the Lambda environments using the deployed
`CfnPolicy.attrPolicyId` values; `workflow_api` applies the same mapping when
writing GateHold audit rows.

Every Cedar outcome, ALLOW or DENY, is written to DynamoDB by
`PolicyGate`. If writing the audit row fails, an ALLOW is downgraded to DENY
with reason `AUDIT_WRITE_FAILED`; no side effect proceeds unaudited.

## Deployment status and remaining coordination

1. **Deployed hardened policies:** the live policy store in `ap-southeast-2`
   has the four narrow permits and six forbids from `policies/cleartail.cedar`
   (no blanket permit), replacing the earlier 1-permit + 6-forbid set.
2. **Policy ID mapping:** `CEDAR_POLICY_ID_MAP` is injected into the
   `cascade_api`, `polly_voice`, and `workflow_api` Lambda environments.
3. **CI:** `cedarpy==4.12.2` is installed and the policy, cascade API, and
   Polly voice test suites run in CI.
4. **Packaging:** the copilot uses a minimal SigV4 Bedrock Mantle client and
   needs no `strands-agents` package in the Lambda bundle. The shared layer
   bundles `httpx`; `boto3` is provided by the Python 3.12 Lambda runtime;
   `cedarpy` is local-test only.
5. **Region:** all live resources target `ap-southeast-2` (Sydney).
6. **Voice AVP grant:** `PollyVoiceFn` has `verifiedpermissions:IsAuthorized`
   on the policy store; a consented family SNS alert has been verified live.
7. **Live smoke proof:** `/v1/cascade?flight=6E-214&mode=delhi_meltdown` returns
   VILK alternative `6E-519` DENY (`forbid-fog-tainted-rebook`) and VABB
   alternative `QP-1402` ALLOW (`permit-clean-rebook`), both audited, and
   `/v1/voice` returns a `Kajal` MP3 URL with `cache_hit: true` on repeat.
   `python lambdas/cascade_api/scripts/live_smoke.py` checks these (7/7 passing).
8. **Live NOAA ingest:** `metar_ingest` is deployed and populating
   `PK=AIRPORT#<ICAO>` rows across all 11 tracked airports (`11/11 LIVE_NOAA`),
   falling back with an explicit `REPLAY_ARCHIVE` label only if an airport row
   is missing.
