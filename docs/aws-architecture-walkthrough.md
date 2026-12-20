# ClearTail AWS Architecture & Engineering Decisions

A technical breakdown of the live `ClearTailStack` deployment in `ap-southeast-2` (Sydney), why each AWS service choice was made, and key production engineering issues solved during implementation.

---

## 1. Live Deployed Resources (`ap-southeast-2` · Sydney)

| Resource | Live Name / ID | Purpose |
| --- | --- | --- |
| **AWS Amplify Gen 3 Hosting** | `https://cleartail-iqbzlt.amplify.app` | Production zero-login HTTPS frontend (`scripts/deploy_web.sh production`) |
| **API Gateway (HTTP API)** | `https://je81la0ru6.execute-api.ap-southeast-2.amazonaws.com` | Low-latency public HTTPS API fronting all Lambda routes |
| **Step Functions (Standard)** | `ClearTail-GateHold` | Durable two-gate `waitForTaskToken` workflow with `States.Timeout` catch and X-Ray tracing |
| **Amazon Verified Permissions** | `P9LmZQoQwiyufbawGnSHtk` | Managed AWS Cedar Policy Store running 10 hardened policies (4 narrow permits + 6 fail-closed forbids) |
| **DynamoDB Single Table** | `ClearTailStack-ClearTailTableC7553B65-ITUYC7HWA1W2` | On-demand table (`PK`/`SK` + `GSI1` + automatic `ttl`) for live METAR history, GateHold watches, Cedar audit rows, and Polly cache |
| **Private S3 Audio Bucket** | `cleartailstack-cleartailaudiobucket803345fc-xtegyrz4pgdx` | Cached Amazon Polly (`Kajal`) MP3 alerts (`BLOCK_ALL` public access, presigned URLs, 30-day lifecycle expiry) |
| **Private S3 Web Bucket** | `cleartailstack-cleartailwebbucket9c66df90-fmeo8dwa2amk` | Optional static SPA origin behind CloudFront OAC (`-c useCloudFront=true`) |
| **Shared Lambda Layer** | `ClearTailSharedLayer` | ARM64 Python 3.12 layer bundling `cleartail_engine`, replay fixtures, and `httpx` |
| **CloudWatch Dashboard** | `ClearTail-Operations` | Live Lambda p50/p95 latency, Cedar `ALLOW`/`DENY` EMF counters, Step Functions, and METAR ingest health |
| **Silent-Schedule Alarm** | `MetarIngestSilentAlarm` | Fires via SNS if EventBridge `MetarIngestFn` stops executing for 45 minutes (`TreatMissingData=BREACHING`) |

---

## 2. Two-Gate Step Functions Workflow (`waitForTaskToken`)

Rather than polling in a loop or running idle containers while waiting for fog to lift, `ClearTail-GateHold` pauses durably using **Step Functions `waitForTaskToken`**:

1. `POST /v1/gatehold` starts a Standard execution (`StartExecution`) and writes a `HOLD#<id>` metadata item to DynamoDB.
2. **Gate 1 (`WaitForWheelUp`, data token):** Step Functions invokes `WorkflowApiFn` (`sfn_action="register_gate1"`) with a unique `$$.Task.Token` and pauses at zero compute cost.
   - `WorkflowApiFn` indexes `gate1_token` under `GSI1PK = WATCH#<ICAO>` so `MetarIngestFn` can query active watches per upstream airport.
   - Scheduled live ingest skips `demo_mode: true` watches so interactive demo runs are never interrupted; real watches (`demo_mode: false`) release automatically via `stepfunctions:SendTaskSuccess` once two successive METAR reports confirm visibility recovery (or an explicitly labeled OpenSky callsign proxy indicates departure).
3. **Deterministic `Choice` State (`DelayExceedsThreshold`):**
   - If `projected_delay_min <= delay_threshold_min`, the workflow branches to `GreenLightToLeave` and publishes a green-light notification.
   - If `projected_delay_min > delay_threshold_min`, the workflow enters **Gate 2 (`WaitForTravelerDecision`)**.
4. **Gate 2 (`WaitForTravelerDecision`, human token + `States.Timeout` catch):**
   - Pauses until the traveler submits a decision via `POST /v1/gatehold/{holdId}/decision` (`switch`, `keep`, or `notify_family`).
   - If no human response arrives before `gate2_timeout_seconds`, Step Functions catches `States.Timeout` and executes `SafeTimeoutReminder` so no traveler is left without a fallback alert.
5. **`CedarVerifyAndNotify`:** Before approving any alternative flight recommendation or family alert, `WorkflowApiFn` calls `verifiedpermissions:IsAuthorized` against all 10 Cedar policies, maps raw AVP policy IDs to logical `@id`s via `CEDAR_POLICY_ID_MAP`, writes an immutable audit entry (`AUDIT#<holdId>` / `GSI1PK=AUDIT#GLOBAL`), and emits CloudWatch EMF counters.

---

## 3. Key AWS Engineering Decisions & Fixes

1. **Bedrock Mantle SigV4 + Model Selection (`google.gemma-3-27b-it`):**
   - On projects where `bedrock-runtime` has zero on-demand quota, ClearTail calls the AWS Bedrock Mantle OpenAI-compatible endpoint (`https://bedrock-mantle.ap-southeast-2.api.aws/v1/chat/completions`) signed directly with AWS SigV4 (`service = "bedrock-mantle"`, no static API keys).
   - Live testing revealed that `openai.gpt-oss-120b` spent all `max_tokens=350` on internal reasoning traces and returned `content: null` (`finish_reason: "length"`). Switching to `google.gemma-3-27b-it` eliminated reasoning-token exhaustion and passed strict numeric fact verification in both English and Devanagari Hindi.
2. **Strict Numeric Fact Verification & Compact JSON Arrays:**
   - Every number emitted by the LLM is verified against the deterministic engine fact sheet before reaching the user; mismatches fall back to a labeled `TEMPLATE_FALLBACK`.
   - When the time-aware queue engine introduced delay uncertainty intervals like `[58, 273]`, `json.dumps(..., separators=(",", ":"))` serialized `[58,273]` without a space, causing the comma-aware number regex to parse it as `58273`. Switching fact serialization to `separators=(", ", ":")` fixed false rejections immediately.
3. **Breaking the CloudFormation Cycle (`WorkflowApiFn` <-> `GateHoldStateMachine`):**
   - Passing `stateMachine.stateMachineArn` into `WorkflowApiFn` while the state machine invokes `WorkflowApiFn` creates a circular CloudFormation dependency.
   - Using a deterministic state machine name (`ClearTail-GateHold`) and passing the static ARN string `arn:aws:states:${region}:${account}:stateMachine:ClearTail-GateHold` cleanly breaks the cycle.
4. **Amazon Verified Permissions ARN Format & Scope Replacement:**
   - Verified Permissions policy store ARNs omit the region (`arn:aws:verifiedpermissions::ACCOUNT:policy-store/ID`). Using `this.policyStore.attrArn` avoids malformed regional ARNs and IAM `AccessDeniedException`.
   - Because AVP rejects in-place edits that change a static policy's resource scope, upgrading from 7 starter statements to 10 hardened policies used new `CedarV2*` construct IDs plus `cdk.Fn.join` to safely assemble `CEDAR_POLICY_ID_MAP` without CDK Token-as-object-key collisions.
5. **High-Throughput Live METAR Ingest:**
   - Broad 24-hour AviationWeather API requests can hit an approximate 400-row cap, truncating airport history. `MetarIngestFn` fetches airports in batches of at most 4, deduplicates observations, writes ~500 snapshots via DynamoDB `batch_writer(overwrite_by_pkeys=["PK", "SK"])` (completing in ~19s on 512 MB ARM64), and emits CloudWatch EMF summary metrics.
6. **Zero-Overhead CloudWatch EMF Metrics:**
   - Both `WorkflowApiFn` and `MetarIngestFn` emit structured `_aws` CloudWatch Embedded Metric Format (EMF) JSON logs to stdout rather than calling synchronous `cloudwatch:PutMetricData`, avoiding hot-path latency and extra API calls.
7. **New-Project Deployment Resilience:**
   - All four Python 3.12 Lambdas run on `arm64` (Graviton) with no `reservedConcurrentExecutions` or `provisionedConcurrency` (respecting fresh-project concurrency limits).
   - CloudFront OAC stays behind `-c useCloudFront=true|false` (default `false`) while AWS Amplify Gen 3 serves the live HTTPS production SPA immediately.
