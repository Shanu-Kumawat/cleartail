# ClearTail

> **The departure board looks at your sky. ClearTail tracks your plane's previous sky.**

Built for **WeMakeDevs x AWS Winter Hacks 2026** (Bharat Builds Tour · Event 03 · Dec 17-20, 2026).

Your 11 AM flight from Bangalore to Goa says *"On Time"* under blue skies, yet you are about to sit at the gate for hours because the physical aircraft operating your flight is trapped in 150m CAT-III fog in Delhi right now.

ClearTail combines three deterministic AWS mechanisms:
1. **Tail-Chain Cascade Engine (`engine/`):** Pure-Python METAR/SPECI/RVR parser across 11 Indian airports, time-varying fluid runway queue simulator with visibility-dependent effective capacity (down to zero in dense fog), and 3-hop aircraft rotation delay propagation. *Code decides; AI never invents a number.*
2. **`GateHold` Workflow (`infra/`, `lambdas/workflow_api/`):** Durable AWS Step Functions Standard state machine with two `waitForTaskToken` gates. Gate 1 pauses at zero compute cost until sustained live METAR recovery (or demo trigger); Gate 2 waits for explicit traveler confirmation with `States.Timeout` escalation.
3. **Bedrock Mantle Co-Pilot, Fail-Closed AWS Cedar & Polly Voice (`policies/`, `lambdas/cascade_api/`, `lambdas/polly_voice/`):** Bilingual English/Hindi Q&A backed by deterministic tools, strict numeric fact verification, 10 hardened AWS Cedar policies in Amazon Verified Permissions (blocking fog-tainted rebook recommendations), immutable DynamoDB audit logging, and Amazon Polly (`Kajal`) voice alerts cached in S3.

---

## Live Deployment (`ap-southeast-2` · Sydney)

Zero login required. Open the web app directly to explore **Fog Day Replay** (archived Dec 18-19 2025 North India fog cascade), **Live Now** (real NOAA METAR/TAF + Open-Meteo snapshots), and **Clear Morning Replay**.

* **Live Web App (AWS Amplify Gen 3 Production):** [`https://cleartail-iqbzlt.amplify.app`](https://cleartail-iqbzlt.amplify.app)
* **API Gateway HTTP API:** `https://je81la0ru6.execute-api.ap-southeast-2.amazonaws.com`
* **Step Functions State Machine:** `ClearTail-GateHold` (Standard workflow with two `waitForTaskToken` gates + X-Ray tracing)
* **Amazon Verified Permissions (Managed Cedar):** Policy Store `P9LmZQoQwiyufbawGnSHtk` (4 narrow permits + 6 fail-closed `forbid` policies, mapped to logical `@id`s via `CEDAR_POLICY_ID_MAP`)
* **Shared ARM64 Python 3.12 Lambda Layer:** `ClearTailSharedLayer` (`cleartail_engine` + `cleartail_fixtures` + `httpx`, built via `scripts/build_layer.py`)
* **Bedrock Mantle (SigV4 LLM Endpoint):** `https://bedrock-mantle.ap-southeast-2.api.aws/v1/chat/completions` (`google.gemma-3-27b-it`, verified in both English and Hindi with strict numeric fact verification)
* **CloudWatch Operations Dashboard:** `ClearTail-Operations` (+ 45-minute silent-ingest alarm)
* **Architecture & AWS Engineering Decisions:** [`docs/aws-architecture-walkthrough.md`](./docs/aws-architecture-walkthrough.md)

---

## Measured Live AWS Metrics & Unit Economics

Measured directly from the live `ap-southeast-2` stack (`scripts/measure_metrics.py`, `lambdas/cascade_api/scripts/live_smoke.py`, and GitHub Actions CI):

| Metric | Measured Value | Source |
| --- | --- | --- |
| Live NOAA METAR Ingest (`MetarIngestFn`) | `501` snapshots across `11/11` airports in `18.9s` (`99 MB` peak RAM) | Live Lambda invoke + CloudWatch EMF |
| Live Weather Coverage (`/v1/airports?mode=live`) | `11/11` `LIVE_NOAA` (`TIME_AWARE_QUEUE_MODEL`) | Live API Gateway + DynamoDB |
| Step Functions `ClearTail-GateHold` Executions | `9 / 9` `SUCCEEDED` (`0` failed) | `ClearTail-GateHold` execution history |
| Managed Cedar Audit Ledger (`AUDIT#GLOBAL`) | `156` audited decisions (`109` `ALLOW`, `47` `DENY`) | Live DynamoDB GSI1 |
| Live API Smoke Test (`live_smoke.py`) | `7 / 7` PASS (`0` warnings, `0` failures) | Live HTTP API (`ap-southeast-2`) |
| Automated Test Suite (CI) | `494` Python tests + `6` CDK assertions + Vite production build | GitHub Actions (`ClearTail CI`) |
| Estimated Unit Cost per Tracked Flight (first voice synth) | `$0.002381` (`₹0.20` at `₹86/USD`) | `ap-southeast-2` list rates (`ESTIMATED_UNIT_MODEL`) |
| Estimated Unit Cost per Tracked Flight (S3 cached voice) | `$0.000461` (`₹0.04` at `₹86/USD`) | `ap-southeast-2` list rates (`ESTIMATED_UNIT_MODEL`) |

---

## Architecture (Single CDK Stack · `ap-southeast-2`)

```text
Browser (Zero-Login React/Vite SPA)
   │ HTTPS
   ▼
AWS Amplify Gen 3 Hosting (+ optional CloudFront + Private S3 OAC)
   │ HTTPS
   ▼
API Gateway (HTTP API)
   ├──► cascade-api   (Python 3.12 arm64 · engine + Bedrock Mantle + AVP Cedar)
   ├──► workflow-api  (Step Functions ClearTail-GateHold + AVP Cedar + EMF)
   └──► polly-voice   (Polly Kajal hi-IN/en-IN cached in private S3 + AVP Cedar SNS)

EventBridge Schedule (15 min) ──► metar-ingest ──► DynamoDB Single Table (TTL + GSI1)
Step Functions Standard (GateHold) ──► AVP Cedar Gate ──► DynamoDB Audit + SNS
```

---

## Monorepo Layout

| Folder | Module | Responsibility |
| --- | --- | --- |
| `contracts/` | Shared Contracts | OpenAPI 3.1 spec, DynamoDB single-table schema, and archived replay fixtures |
| `engine/` & `lambdas/metar_ingest/` | Physics Engine & Ingest | Pure-Python METAR/RVR parser, time-aware runway queue, 3-hop DAG, live NOAA/Open-Meteo ingest |
| `infra/` & `lambdas/workflow_api/` | AWS CDK & GateHold | Single CDK stack (`ap-southeast-2`), Step Functions `ClearTail-GateHold`, CloudWatch/X-Ray, Amplify deploy |
| `policies/`, `lambdas/cascade_api/`, `lambdas/polly_voice/` | Cedar, Co-Pilot & Voice | 10 hardened AWS Cedar policies, Bedrock Mantle co-pilot + numeric fact verifier, Polly `Kajal` |
| `web/` | Frontend SPA | Zero-login React/Vite UI (Flight Check, City Weather, Flight Alerts, Ask Helper, Safety Log, API Explorer) |

See [`CONTRIBUTING.md`](./CONTRIBUTING.md) for local development workflow and [`docs/aws-architecture-walkthrough.md`](./docs/aws-architecture-walkthrough.md) for AWS design details.

---

## Quick Start (Local Development & Verification)

### 1. Pure-Python Physics Engine
```bash
cd engine
uv sync --dev
uv run pytest
```

### 2. Cedar Policies, Cascade API, Polly Voice, Ingest & Workflow Tests
```bash
uv run --with pytest --with "cedarpy==4.12.2" pytest policies/tests/ lambdas/cascade_api/tests/ lambdas/polly_voice/tests/
PYTHONPATH=engine/src:lambdas/metar_ingest uv run --with pytest pytest lambdas/metar_ingest/tests/
uv run --with pytest --with boto3 pytest lambdas/workflow_api/tests/
```

### 3. AWS CDK Infrastructure
```bash
cd infra
npm install
npm test
npx cdk synth --quiet
```

### 4. Frontend SPA
```bash
cd web
npm install
npm run dev
```
Set `VITE_API_BASE_URL` in `web/.env.local` to target a custom API Gateway URL (defaults to the live `ap-southeast-2` API with offline contract fallback).

### 5. Live End-to-End Smoke Test (No AWS Credentials Required)
```bash
python3 lambdas/cascade_api/scripts/live_smoke.py
```

---

## Honest Limits & AI Tools Disclosure

* **Weather & Rotation Provenance:** Live mode reads real NOAA/AWC METAR/TAF and Open-Meteo feeds. Replay modes use real archived IEM/ASOS METAR progressions (`REPLAY_ARCHIVE`). Because airlines do not publish live physical tail assignments, aircraft rotation chains use a curated `PUBLISHED_ROTATION_MODEL` (explicitly labeled across API responses and UI screens). Optional OpenSky airspace data is used only as a bounded Indian-airspace callsign proxy (`LIVE_OPENSKY_CALLSIGN_PROXY`) and never claimed as confirmed physical tail tracking.
* **Calibration Assumptions:** Airport departure capacities and time-of-day demand banks are transparent engineering assumptions documented inside the replay packs and exposed with sensitivity ranges (`[low, high]`).
* **AI Coding Tools Used:** **OpenCode** and **DeepSeek** were used during development, testing, and debugging. At runtime, ClearTail invokes **Amazon Bedrock Mantle** (`google.gemma-3-27b-it`) strictly for bilingual explanation phrasing behind a deterministic numeric fact verifier, with an explicitly labeled `TEMPLATE_FALLBACK` on any mismatch or provider error.
