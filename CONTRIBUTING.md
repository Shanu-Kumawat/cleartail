# Contributing to ClearTail

Guidelines for developing, testing, and deploying changes in the ClearTail monorepo.

---

## 1. Repository Ownership

| Area | Paths | Branch Prefix |
| --- | --- | --- |
| **Physics Engine & Live Ingest** | `engine/`, `lambdas/metar_ingest/`, `contracts/fixtures/` | `feat/p1-...` |
| **AWS CDK Infra & GateHold Workflow** | `infra/`, `lambdas/workflow_api/`, `scripts/`, `.github/` | `feat/p2-...` |
| **Cedar Policies, Co-Pilot & Polly Voice** | `policies/`, `lambdas/cascade_api/`, `lambdas/polly_voice/` | `feat/p3-...` |
| **Frontend SPA** | `web/` | `feat/p4-...` |

> Coordinate before changing field names in `contracts/openapi.yaml` or `contracts/dynamodb-schema.md` so API handlers, tests, and frontend types stay aligned.

---

## 2. Git & Pull Request Workflow

1. Branch off `main` for each logical unit of work:
   ```bash
   git checkout main && git pull
   git checkout -b feat/p1-metar-rvr-parser
   ```
2. Keep commits small and scoped using Conventional Commits (`feat(engine): ...`, `fix(infra): ...`, `test(policies): ...`).
3. Run the relevant local test suites before opening a pull request:
   - Engine: `cd engine && uv run pytest`
   - Policies, Cascade API & Polly Voice: `uv run --with pytest --with "cedarpy==4.12.2" pytest policies/tests/ lambdas/cascade_api/tests/ lambdas/polly_voice/tests/`
   - METAR Ingest: `PYTHONPATH=engine/src:lambdas/metar_ingest uv run --with pytest pytest lambdas/metar_ingest/tests/`
   - GateHold Workflow: `uv run --with pytest --with boto3 pytest lambdas/workflow_api/tests/`
   - Infrastructure: `cd infra && npm test && npx cdk synth --quiet`
   - Frontend: `cd web && npm run build`
4. Open a pull request into `main` and merge once all GitHub Actions CI checks pass.

---

## 3. Core Engineering & AWS Guardrails

- **Code decides, AI explains, Cedar enforces:** Keep all METAR/RVR parsing, fluid runway queue math, and 3-hop delay propagation inside pure Python (`engine/src/cleartail_engine/`) with zero AWS SDK imports.
- **Fact-verified LLM responses:** Every numeric value returned by Bedrock Mantle (`google.gemma-3-27b-it`) must verify against the deterministic engine fact sheet; fall back to a labeled `TEMPLATE_FALLBACK` on mismatch or error.
- **Fail-closed authorization:** Every recommendation and family notification passes through Amazon Verified Permissions (10 Cedar policies) with audit-before-allow logging in DynamoDB.
- **Explicit data provenance:** Always label data sources accurately (`LIVE_NOAA`, `REPLAY_ARCHIVE`, `MIXED_LIVE_AND_REPLAY`, `PUBLISHED_ROTATION_MODEL`, `TEMPLATE_FALLBACK`, `LIVE_OPENSKY_CALLSIGN_PROXY`).
- **AWS CDK safety (`ap-southeast-2`):** Target Python 3.12 on `arm64`, never set `reservedConcurrentExecutions` or `provisionedConcurrency`, keep S3 buckets private (`BLOCK_ALL`), enable DynamoDB TTL, and keep IAM grants least-privilege.
