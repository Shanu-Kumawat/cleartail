# AGENTS.md: Instructions for AI Coding Agents Working in ClearTail

Read this before modifying any file in this repository.

## Project Context
**ClearTail** is a winter fog-cascade flight predictor and durable AWS Step Functions `GateHold` workflow deployed in `ap-southeast-2` (Sydney).

## Core Architectural Invariants (Never Break These)
1. **Code decides. AI explains. Cedar enforces.**
   - All METAR/RVR parsing, LVP runway queue math, 3-hop delay propagation, and fog-lift timing live strictly inside pure Python in `engine/src/cleartail_engine/` with **zero AWS SDK imports** so they remain 100% unit-testable offline.
   - Amazon Bedrock Mantle (`google.gemma-3-27b-it`) may **only** phrase explanations from deterministic engine and Cedar tool facts. Every numerical figure in an LLM response must be verified against tool output; on mismatch or throttle, return a labeled deterministic `TEMPLATE_FALLBACK`.
   - Every proposed side effect (`recommend_switch`, `notify_pickup_contact`) must pass through fail-closed **AWS Cedar** policies (`policies/cleartail.cedar`) and write an audit entry (`ALLOW` or `DENY`) to DynamoDB.
2. **Zero-login public demo.**
   - Never gate the primary landing page behind Cognito or sign-up. Visitors must be able to click directly into Live Now, Delhi CAT-III Meltdown Replay, and Clear Morning Replay.
3. **Radical data honesty.**
   - Always propagate provenance labels (`LIVE_NOAA`, `REPLAY_ARCHIVE`, `MIXED_LIVE_AND_REPLAY`, `PUBLISHED_ROTATION_MODEL`, `TEMPLATE_FALLBACK`) through API responses and UI badges. Never present simulated or replayed data as live telemetry.
4. **AWS infrastructure safety (`infra/`).**
   - Target `ap-southeast-2` (Sydney), Python 3.12 on `arm64` (Graviton).
   - **Never** set `reservedConcurrentExecutions` or `provisionedConcurrency` on Lambda functions (fails on projects with a concurrency limit of 10).
   - Keep S3 buckets private (`blockPublicAccess: BLOCK_ALL`), DynamoDB on-demand with TTL enabled, and IAM policies least-privilege.
   - Support a CloudFront toggle (`-c useCloudFront=true|false`) so the stack deploys cleanly alongside AWS Amplify Gen 3 hosting.

## Module Ownership
Stay within the relevant module unless cross-cutting integration is explicitly needed:
- Physics Engine & Ingest: `engine/`, `lambdas/metar_ingest/`, `contracts/fixtures/`
- Infra & GateHold: `infra/`, `lambdas/workflow_api/`, `scripts/`, `.github/`
- Cedar, Co-Pilot & Voice: `policies/`, `lambdas/cascade_api/`, `lambdas/polly_voice/`
- Frontend SPA: `web/`

## Verification Commands
Run the relevant checks after editing:
- Engine: `cd engine && uv run pytest`
- Policies & Lambdas: `uv run --with pytest --with "cedarpy==4.12.2" pytest policies/tests/ lambdas/cascade_api/tests/ lambdas/polly_voice/tests/`
- Ingest: `PYTHONPATH=engine/src:lambdas/metar_ingest uv run --with pytest pytest lambdas/metar_ingest/tests/`
- Workflow: `uv run --with pytest --with boto3 pytest lambdas/workflow_api/tests/`
- Infra: `cd infra && npm test && npx cdk synth --quiet`
- Web: `cd web && npm run build`
