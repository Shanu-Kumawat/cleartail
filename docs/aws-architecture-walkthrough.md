# ClearTail AWS Architecture Walkthrough (Post-Hackathon Study Guide)

A step-by-step breakdown of everything deployed in `ClearTailStack` (`ap-southeast-2`), **why** each AWS design choice was made, and the real-world AWS bugs we hit and solved along the way.

---

## 1. Live Deployed Resources (`ap-southeast-2` · Sydney)

| Resource | Live Name / ID | Purpose |
| --- | --- | --- |
| **AWS Amplify Gen 3 Hosting** | `https://preview-7ok6--cleartail-iqbzlt.amplify.app` | Live zero-login HTTPS frontend (`scripts/deploy_web.sh` deploys in ~4 seconds, bypassing new-project CloudFront verification hold) |
| **API Gateway (HTTP API)** | `https://je81la0ru6.execute-api.ap-southeast-2.amazonaws.com` | Public zero-login HTTPS API fronting all Lambdas (cheaper & faster than REST API v1) |
| **Step Functions (Standard)** | `ClearTail-GateHold` | Durable two-gate `waitForTaskToken` workflow with timeout catch and X-Ray tracing |
| **Amazon Verified Permissions** | `P9LmZQoQwiyufbawGnSHtk` | Managed AWS Cedar Policy Store running 1 permit + 6 fail-closed `forbid` policies |
| **DynamoDB Single Table** | `ClearTailStack-ClearTailTableC7553B65-ITUYC7HWA1W2` | On-demand table (`PK`/`SK` + `GSI1` + automatic `ttl` expiry) for METAR, GateHold, Cedar audit, and Polly cache |
| **Private S3 Audio Bucket** | `cleartailstack-cleartailaudiobucket803345fc-xtegyrz4pgdx` | Stores cached Amazon Polly (`Kajal`) MP3 alerts (`BLOCK_ALL` public access, 30-day lifecycle expiry) |
| **Private S3 Web Bucket** | `cleartailstack-cleartailwebbucket9c66df90-fmeo8dwa2amk` | Ready for static SPA hosting behind CloudFront OAC (`-c useCloudFront=true`) or Amplify |
| **CloudWatch Dashboard** | `ClearTail-Operations` | Live Lambda p50/p95 latency, Cedar `ALLOW`/`DENY` EMF counters, Step Functions & METAR ingest health |
| **Silent-Schedule Alarm** | `MetarIngestSilentAlarm` | Fires via SNS if EventBridge `metar-ingest` stops executing for 45 minutes (`TreatMissingData=BREACHING`) |

---

## 2. How the Two-Gate Step Functions Workflow Works (`waitForTaskToken`)

Traditional backends use polling loops or cron jobs to wait for external events. Instead, `ClearTail-GateHold` uses **Step Functions `waitForTaskToken`**:

1. `POST /v1/gatehold` starts a new Standard execution (`StartExecution`) and writes a `HOLD#<id>` row to DynamoDB.
2. **Gate 1 (`WaitForWheelUp` — DATA token):** Step Functions invokes `workflow-api` with `sfn_action="register_gate1"` and a unique `$$.Task.Token`, then **pauses at $0 compute cost**.
   - `workflow-api` saves `gate1_token` under `GSI1PK = WATCH#VIDP` so `metar-ingest` can look up every watch waiting on Delhi fog recovery.
   - When live METAR recovery arrives (or `POST /v1/gatehold/{holdId}/recovery` is called in demo mode), Lambda calls `stepfunctions:SendTaskSuccess(taskToken, output)` to wake the workflow.
3. **Deterministic `Choice` State (`DelayExceedsThreshold`):**
   - If `projected_delay_min <= delay_threshold_min` → branches straight to **`GreenLightToLeave`** (SNS alert: head to airport).
   - If `projected_delay_min > delay_threshold_min` → enters **Gate 2 (`WaitForTravelerDecision` — HUMAN token)**.
4. **Gate 2 (`WaitForTravelerDecision` — HUMAN token + `States.Timeout` catch):**
   - Pauses until the traveler taps a choice (`POST /v1/gatehold/{holdId}/decision`), which calls `SendTaskSuccess`.
   - If nobody taps before `gate2_timeout_seconds` (45s in demo mode, 30m in production), Step Functions catches `States.Timeout` and runs **`SafeTimeoutReminder`** instead of failing silently.
5. **`CedarVerifyAndNotify`:** Before finalizing or sending a recommendation, `workflow-api` calls **`verifiedpermissions:IsAuthorized`** against all 6 fail-closed Cedar policies, writes an immutable audit row (`AUDIT#<holdId>`) to DynamoDB, and emits a CloudWatch EMF metric (`CedarAllowCount` or `CedarDenyCount`).

---

## 3. Five Real AWS Gotchas We Caught & Solved (Great Interview Material!)

1. **Bedrock `bedrock-runtime` Quota = 0 → Solved via `bedrock-mantle` SigV4:**
   - Fresh AWS projects frequently have `0` on-demand quota on `bedrock-runtime` (`ValidationException: Operation not allowed`).
   - Testing `https://bedrock-mantle.ap-southeast-2.api.aws/v1/chat/completions` signed with AWS SigV4 (service name `bedrock-mantle`, zero API keys) succeeded with **HTTP 200** across 38 open-weight models including `openai.gpt-oss-120b` and `qwen.qwen3-32b`.
2. **CloudFormation Circular Dependency (`WorkflowApiFn` ↔ `GateHoldStateMachine`):**
   - Passing `stateMachine.stateMachineArn` into `workflowApiFn`'s environment while the state machine invokes `workflowApiFn` creates a cycle (`Lambda -> StateMachine -> Role -> Lambda`) that CloudFormation rejects.
   - **Fix:** Give the state machine an explicit deterministic name (`ClearTail-GateHold`) and pass the static ARN string `arn:aws:states:${region}:${account}:stateMachine:ClearTail-GateHold` into the Lambda environment and IAM policy.
3. **Amazon Verified Permissions ARN Format Trap:**
   - Unlike DynamoDB or Lambda ARNs, Verified Permissions policy store ARNs omit the region (`arn:aws:verifiedpermissions::ACCOUNT:policy-store/ID`). Manually interpolating `${this.region}` caused `AccessDeniedException` on `IsAuthorized` (which our fail-closed code caught immediately!).
   - **Fix:** Always reference `this.policyStore.attrArn` from the CDK L1 construct.
4. **New-Project CloudFront Verification Hold (403):**
   - Fresh AWS projects temporarily block creating new CloudFront distributions until verification completes (`Your account must be verified before you can add new CloudFront resources`).
   - **Fix:** Kept CloudFront behind `-c useCloudFront=true` (defaulting to `false`) so the full API + Step Functions + Cedar stack deployed live on Day 1, and can flip on CloudFront in one command once verified.
5. **CloudWatch EMF (Embedded Metric Format) for Zero-Cost Custom Metrics:**
   - Instead of calling `cloudwatch:PutMetricData` synchronously on every request (which adds latency and API cost), `workflow-api` prints structured `_aws` JSON logs to stdout. CloudWatch automatically extracts `WorkflowApiLatencyMs`, `CedarAllowCount`, and `CedarDenyCount` into the `ClearTail` dashboard namespace.

---

## 4. Teammate Integration Values (Ready to Use)

- **Live API Base URL (for Person 4 `web/.env.local`):**
  `VITE_API_BASE_URL=https://je81la0ru6.execute-api.ap-southeast-2.amazonaws.com`
- **Live Bedrock Mantle Endpoint (for Person 3 `cascade_api`):**
  - Endpoint: `https://bedrock-mantle.ap-southeast-2.api.aws/v1/chat/completions` (SigV4 service: `bedrock-mantle`)
  - Verified model: `openai.gpt-oss-120b` (plus `mistral.ministral-3-8b-instruct`, `qwen.qwen3-32b`)
  - Already injected via Lambda env vars `BEDROCK_MANTLE_ENDPOINT` and `BEDROCK_MANTLE_MODEL`
- **Live Verified Permissions Policy Store (for Person 3 `cascade_api`):**
  - Env var `POLICY_STORE_ID=P9LmZQoQwiyufbawGnSHtk` (IAM `verifiedpermissions:IsAuthorized` already granted!)
- **Live Polly Voice (for Person 3 `polly_voice`):**
  - `VoiceId="Kajal"`, `Engine="neural"`, supports both `en-IN` and `hi-IN` (verified live in `ap-southeast-2`).
