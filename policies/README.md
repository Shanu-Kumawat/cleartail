# ClearTail Cedar Policies — Person 3

Fail-closed Cedar guardrails for the ClearTail AI Copilot. The core rule is:

> **Code calculates. AI explains. Cedar authorizes. A human confirms consequential actions.**

This directory is owned by Person 3. It contains the Cedar schema, the policy
source, local tests using `cedarpy` (no AWS access required), and policy
documentation.

## Current status: complete locally

All four narrowly scoped permits and all six fail-closed guardrail forbids are
implemented and covered by real Cedar evaluation tests. There is deliberately
**no blanket permit**: any action with no matching `permit` is denied by
Cedar's default-deny semantics.

### Narrow permits

| Policy ID | Principal / action | When it permits |
| --- | --- | --- |
| `permit-view-flight-facts` | `Agent::"cleartail-copilot"` → `view_flight_facts` | Read-only flight-fact retrieval. No side effects. |
| `permit-clean-rebook` | `Agent::"cleartail-copilot"` → `recommend_switch` | All switch facts are present, non-negative, `upstream_min_rvr_m >= 550`, `touches_lvp_hub == false`, `fare_delta_inr <= max_budget_inr`, and `metar_age_min <= 90`. This authorizes a **recommendation only**, never booking/cancellation/finalization. |
| `permit-consented-notify` | `Agent::"cleartail-copilot"` → `notify_pickup_contact` | Consent is explicit, hour is in `0..23`, delay is non-negative, and either `local_hour_ist >= 7` or `projected_delay_min > 120`. |
| `permit-verified-finalize` | `Workflow::"gatehold"` → `finalize_rebook` | Server-verified `human_confirmation_verified == true`. The AI agent has no permit for this action. |

### Six fail-closed guardrail forbids

| # | Policy ID | Action | Denies when |
| --- | --- | --- | --- |
| 1 | `forbid-fog-tainted-rebook` | `recommend_switch` | `upstream_min_rvr_m < 550` **or** `touches_lvp_hub == true`. |
| 2 | `forbid-over-budget-switch` | `recommend_switch` | `fare_delta_inr > max_budget_inr`. Equal to budget is allowed. |
| 3 | `require-human-confirm-rebook` | `finalize_rebook` | The principal is the AI agent, **or** `human_confirmation_verified` is not explicitly `true`. Only `Workflow::"gatehold"` with verified confirmation can be permitted. |
| 4 | `forbid-unconsented-family-alert` | `notify_pickup_contact` | Consent is not explicitly `true` (false or absent in the condition). |
| 5 | `forbid-quiet-hours-alert` | `notify_pickup_contact` | `local_hour_ist < 7` **and** `projected_delay_min <= 120`. Before 07:00 IST, only delays greater than 120 minutes may alert. |
| 6 | `forbid-stale-metar-advice` | `recommend_switch` | `metar_age_min > 90`. |

Policy 3 implements the agreed safe model: the Agent is never permitted to
finalize a rebooking. Finalization is reserved for the server-side GateHold
workflow with server-verified human confirmation. The policy cannot tell where
a context value came from, so the adapter/API must never populate
`human_confirmation_verified` from client input.

## Schema (`policies/schema.json`)

The schema uses the empty Cedar namespace so the existing entity/action IDs
match the brief and the `contracts/fixtures/sample_cascade.json` conventions:

- Principals: `Agent::"cleartail-copilot"` and `Workflow::"gatehold"`
- Resource: `FlightOption::"<candidate_id>"` (e.g. `FlightOption::"6E-519@2026-12-18"`)
- Actions and action-specific context (all attributes are required):

| Action | Allowed principals | Context attributes |
| --- | --- | --- |
| `view_flight_facts` | `Agent` | none (empty record) |
| `recommend_switch` | `Agent` | `upstream_min_rvr_m: Long`, `touches_lvp_hub: Boolean`, `fare_delta_inr: Long`, `max_budget_inr: Long`, `metar_age_min: Long` |
| `notify_pickup_contact` | `Agent` | `family_alert_consent: Boolean`, `local_hour_ist: Long`, `projected_delay_min: Long` |
| `finalize_rebook` | `Agent`, `Workflow` | `human_confirmation_verified: Boolean` |

`Agent` is listed for `finalize_rebook` in the schema so a request from the
agent can be explicitly denied by `require-human-confirm-rebook` (with a
determining policy ID) rather than only rejected as a malformed request. It is
still never permitted: `permit-verified-finalize` only matches
`Workflow::"gatehold"`.

Facts live in the action-specific `context` rather than resource attributes.
The Verified Permissions adapter must still validate types, presence, and
ranges before calling `IsAuthorized`; malformed inputs are rejected as `DENY`
and audited with a stable reason code. Missing or invalid safety data is never
coerced into a safe value.

## Fail-closed behavior and boundary semantics

- Required context attributes are validated against the schema by `cedarpy`
  and, once wired, by Verified Permissions. Locally, a missing or wrongly typed
  attribute makes request construction fail (`Decision.NoDecision`); the
  adapter must treat `NoDecision`, validation errors, and exceptions as `DENY`.
- Because context attributes are required, a missing value is usually rejected
  during request validation before policy conditions run. A present but unsafe
  value (for example `family_alert_consent: false`) reaches the policy and
  returns the specific determining forbid policy ID.
- The narrow permits repeat the safety checks, so even if a forbid condition
  errors out on malformed data, there is no unconditional permit to fall back
  on.
- In Cedar, `forbid` overrides `permit`, and any request not matched by a
  `permit` is denied by default.
- Boundaries:
  - RVR `549` → DENY, `550` → ALLOW (when all other checks pass).
  - `touches_lvp_hub: true` → DENY even with high RVR.
  - `fare_delta_inr == max_budget_inr` → ALLOW; `fare_delta_inr > max_budget_inr` → DENY.
  - `metar_age_min == 90` → ALLOW; `metar_age_min == 91` → DENY with `forbid-stale-metar-advice`.
  - Quiet hours: 06:59/07:00 boundary is modeled by `local_hour_ist`; `6` with delay `120` → DENY, `6` with delay `121` → ALLOW, `7` with delay `0` → ALLOW.
  - Negative numbers, booleans/strings in numeric fields, floats in `Long`
    fields, hours outside `0..23`, and unexpected context attributes fail
    closed.

## Local tests

Tests live in `policies/tests/test_policies.py` and evaluate the real Cedar
policy text with `cedarpy==4.12.2` (pinned in `policies/pyproject.toml`). They
need no AWS credentials. The fixture in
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
.venv\Scripts\python -m pytest policies/tests
```

POSIX equivalent:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install "cedarpy==4.12.2" "pytest>=8.3.0"
.venv/bin/python -m pytest policies/tests
```

CI note: `.github/workflows/ci.yml` currently runs
`engine/.venv/bin/pytest policies/tests/` without installing `cedarpy`. Person 2
owns `.github/` and needs to add a `cedarpy` install step (or run the command
above) before this job will pass in CI.

## Demonstration: VILK DENY → VABB ALLOW (recommendation only)

The provisional fixture models the two required scenarios:

- **VILK (Lucknow) alternative, 11:45:** `upstream_min_rvr_m = 175`,
  `touches_lvp_hub = true`, `fare_delta_inr = 2000`, `max_budget_inr = 4500`
  → **DENY**, determining policy `forbid-fog-tainted-rebook`.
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
that annotation as the determining policy. Verified Permissions returns
service-generated policy IDs in `determiningPolicies`, so deployment must
maintain a mapping from those policy IDs (or configured policy names) to the
stable logical IDs above. The authorization adapter will expose the logical ID
as the stable reason code and audit all ALLOW and DENY decisions.

## Pending before deployment (needs Person 2 coordination)

- Verified Permissions policy store ID, region, schema/policy deployment, and
  the generated-policy-ID → logical-ID mapping.
- IAM permission for `verifiedpermissions:IsAuthorized` on the calling Lambda
  role (not in the CDK stack yet).
- Adapter trust boundaries: server-side construction of
  `human_confirmation_verified` (from GateHold state) and
  `local_hour_ist` (IST), plus strict validation of all context fields.
- Region conflict: brief/playbook target `ap-south-1`; repo infra currently
  targets `ap-southeast-2`. Local Cedar tests are region-independent.
- CI needs `cedarpy==4.12.2` installed before running `policies/tests`.
