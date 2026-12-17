# AGENTS.md — Instructions for AI Coding Agents Working in ClearTail

Read this before modifying any file in this repository.

## Project Context
**ClearTail** is a 4-person hackathon build for **WeMakeDevs × AWS Winter Hacks 2026** (Dec 17–20, 2026) deployed in `ap-south-1` (Mumbai).

## Core Architectural Invariants (Never Break These)
1. **Code decides. AI explains. Cedar enforces.**
   - All METAR/RVR parsing, LVP runway queue math, 3-hop delay propagation, and fog-lift timing live strictly inside pure Python in `engine/src/cleartail_engine/` with **zero AWS SDK imports** so they remain 100% unit-testable offline.
   - Amazon Bedrock / Strands Agents may **only** call deterministic tools and phrase explanations. Every numerical figure in an LLM response must be verified against tool output; on mismatch or throttle, return a labeled deterministic template fallback.
   - Every proposed side effect (`recommend_switch`, `notify_pickup_contact`) must pass through fail-closed **AWS Cedar** policies (`policies/cleartail.cedar`) and write an audit entry (`ALLOW` or `DENY`) to DynamoDB.
2. **Zero-login public demo.**
   - Never gate the primary landing page behind Cognito or sign-up. Judges must be able to click directly into Live Now, Delhi CAT-III Meltdown Replay, and Clear Morning Replay.
3. **Radical data honesty.**
   - Always propagate provenance labels (`LIVE_NOAA`, `REPLAY_ARCHIVE`, `PUBLISHED_ROTATION_MODEL`, `TEMPLATE_FALLBACK`) through API responses and UI badges. Never present simulated or replayed data as live telemetry.
4. **New-account AWS safety (`infra/`).**
   - Target `ap-south-1` (Mumbai), Python 3.12 on `arm64` (Graviton).
   - **Never** set `reservedConcurrentExecutions` or `provisionedConcurrency` on Lambda functions (fails on fresh AWS accounts with concurrency limit 10).
   - Keep S3 buckets private (`blockPublicAccess: BLOCK_ALL`), DynamoDB on-demand with TTL enabled, and IAM policies least-privilege.
   - Support a CloudFront toggle (`-c useCloudFront=true|false`) so the stack can deploy cleanly via API Gateway / Amplify if CloudFront is pending verification on a fresh account.

## Respect Teammate Ownership
When working for one teammate, stay within their owned folders unless explicitly asked:
- Person 1: `engine/`, `lambdas/metar_ingest/`, `contracts/fixtures/`
- Person 2: `infra/`, `lambdas/workflow_api/`, `scripts/`, `.github/`
- Person 3: `policies/`, `lambdas/cascade_api/`, `lambdas/polly_voice/`
- Person 4: `web/`

## Verification Commands
Run the relevant check after editing:
- Engine: `cd engine && uv run pytest`
- Infra: `cd infra && npm test && npx cdk synth`
- Web: `cd web && npm run build`

## Disclosure Rule
Hackathon rules require listing all AI coding tools used in `README.md` before submission. Keep commits clean, granular, and well-scoped.
