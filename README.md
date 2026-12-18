# ClearTail

> **The departure board looks at your sky. ClearTail tracks your plane's previous sky.**

Built for **WeMakeDevs × AWS Winter Hacks 2026** (Bharat Builds Tour · Event 03 · Dec 17–20, 2026).

Your 11 AM flight from Bangalore to Goa says *"On Time"* under blue skies — yet you're about to sit at the gate for 4 hours because the physical aircraft operating your flight is trapped in 150m CAT-III fog in Delhi right now.

ClearTail combines three deterministic AWS mechanisms:
1. **Tail-Chain Cascade Engine (`engine/`):** Parses live NOAA METAR/RVR feeds across 11 Indian airports, models time-varying runway queues with visibility-dependent effective capacity (down to zero in the densest fog), and propagates delay across a 3-hop aircraft rotation graph. *Code decides; AI never invents a number.*
2. **`GateHold` Workflow (`infra/`, `lambdas/workflow_api/`):** Durable AWS Step Functions state machine with two `waitForTaskToken` gates — Gate 1 released by sustained live METAR recovery or an explicitly-labelled airborne-callsign proxy, Gate 2 released by traveler confirmation with timeout escalation.
3. **Bedrock Mantle Co-Pilot + Fail-Closed Cedar Policies (`policies/`, `lambdas/cascade_api/`):** Natural-language English/Hindi Q&A backed by deterministic tools and 10 hardened AWS Cedar rules (e.g., blocking recommendations for fog-tainted alternative flights) + Amazon Polly (`Kajal`) bilingual pickup alerts.

---

## Monorepo Layout & Ownership

| Folder | Owner | Responsibility |
| --- | --- | --- |
| `contracts/` | Shared (frozen Thu 23:00 IST) | OpenAPI spec, DynamoDB single-table schema, and replay JSON fixtures |
| `engine/` & `lambdas/metar_ingest/` | **Person 1** | Pure-Python METAR/RVR parser, LVP queue + 3-hop DAG, live NOAA/Open-Meteo ingest |
| `infra/` & `lambdas/workflow_api/` | **Person 2** | Single AWS CDK stack (`ap-southeast-2`), Step Functions `GateHold`, CloudWatch/X-Ray |
| `policies/`, `lambdas/cascade_api/`, `lambdas/polly_voice/` | **Person 3** | 10 hardened AWS Cedar policies, Bedrock Mantle copilot + strict numeric verifier, Polly `Kajal` |
| `web/` | **Person 4** | Zero-login React/Vite UI (3 screens + 3-hop graph) & 2:50 YouTube demo video |

See [`CONTRIBUTING.md`](./CONTRIBUTING.md) for branching rules, sync checkpoints, and Winter Hacks eligibility checks, and [`AGENTS.md`](./AGENTS.md) for AI coding agent conventions.

---

## Quick Start (Local Development)

### 1. Pure-Python Engine (Person 1 & 3)
```bash
cd engine
uv sync --dev
uv run pytest
```

### 2. AWS CDK Infrastructure (Person 2)
```bash
cd infra
npm install
npm test
npx cdk synth
```

### 3. Day-1 AWS Account Quota Smoke Test (Person 2)
Run this before coding against Bedrock or CloudFront on a new AWS account:
```bash
AWS_PROFILE=personal uv run --with boto3 --with "botocore[crt]" --with httpx python scripts/aws_quota_smoke_test.py
```

### Live Deployed Endpoints (`ap-southeast-2` · Sydney)
* **Live Web App (AWS Amplify Gen 3 Preview):** `https://preview-7ok6--cleartail-iqbzlt.amplify.app`
* **API Gateway HTTP API:** `https://je81la0ru6.execute-api.ap-southeast-2.amazonaws.com`
* **Step Functions State Machine:** `ClearTail-GateHold` (live two-gate `waitForTaskToken` workflow)
* **Amazon Verified Permissions (Managed Cedar):** Policy Store `P9LmZQoQwiyufbawGnSHtk` (4 narrow permits + 6 fail-closed `forbid` policies, mapped to logical `@id`s via `CEDAR_POLICY_ID_MAP`)
* **Shared ARM64 Python 3.12 Lambda Layer:** `ClearTailSharedLayer` (`cleartail_engine` + `cleartail_fixtures` + `httpx` pre-bundled via `scripts/build_layer.py`)
* **CloudWatch Operations Dashboard:** `ClearTail-Operations`
* **Bedrock Mantle (SigV4 LLM Endpoint):** `https://bedrock-mantle.ap-southeast-2.api.aws/v1/chat/completions` (`google.gemma-3-27b-it` verified HTTP 200 in both English & Hindi with strict numeric fact-verification)
* **Detailed Architecture & Gotchas Walkthrough:** [`docs/aws-architecture-walkthrough.md`](./docs/aws-architecture-walkthrough.md)

### 4. Frontend Shell (Person 4)
```bash
cd web
npm install
npm run dev
```
Runs against `contracts/fixtures/sample_cascade.json` out of the box. Set `VITE_API_BASE_URL` in `web/.env.local` to point at the deployed API Gateway HTTP API.

---

## Architecture (Single CDK Stack · `ap-southeast-2` Sydney)

```text
Browser (Zero-Login React/Vite)
   │ HTTPS
   ▼
CloudFront + S3 (or Amplify / API GW fallback)
   │
   ▼
API Gateway (HTTP API)
   ├──► cascade-api   (Python 3.12 arm64 · engine + Mantle + Cedar)
   ├──► workflow-api  (Step Functions GateHold start + SendTaskSuccess)
   └──► polly-voice   (Polly Kajal HI/EN cached in S3 by SHA-256 hash)

EventBridge Scheduler (15 min) ──► metar-ingest ──► DynamoDB Single Table (TTL + GSI)
Step Functions Standard (GateHold) ──► Cedar Gate ──► Polly + SNS
```

---

## Honest Limits & AI Tools Disclosure
* Live weather uses real, free NOAA METAR/TAF and Open-Meteo feeds; aircraft tail rotation chains use a curated `PUBLISHED_ROTATION_MODEL` (clearly labeled on every screen) until integrated with airline ops feeds.
* **AI Coding Tools Used:** *(Update before Sunday submission with every AI coding assistant used by the team, plus Amazon Bedrock Mantle at runtime with deterministic template fallback.)*
