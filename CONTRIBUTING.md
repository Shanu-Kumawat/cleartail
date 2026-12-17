# Contributing to ClearTail (Winter Hacks 2026)

This repo is organized for a **4-person team over 3.5 days (Dec 17–20, 2026)**. Following these rules prevents merge conflicts, keeps `main` always deployable, and ensures every teammate has clear commit history for the Amazon Fast-Track evaluation.

---

## 1. Mandatory Eligibility Checklist (Do Before Coding)
- [ ] Register on WeMakeDevs with your **own individual account** (captains cannot register teammates).
- [ ] Complete **SheerID student verification** on AWS Builder Center (`bit.ly/abc-verify`).
- [ ] Configure git with your real name & GitHub email so commits attribute to your account.
- [ ] Only commit code written during **Dec 17–20, 2026** (pre-existing code disqualifies the team).

---

## 2. Folder Ownership (Avoid Stepping on Each Other)

| Teammate | Owned Paths | Branch Prefix |
| --- | --- | --- |
| **Person 1 (Engine & Ingest)** | `engine/`, `lambdas/metar_ingest/`, `contracts/fixtures/` | `feat/p1-...` |
| **Person 2 (Infra & GateHold)** | `infra/`, `lambdas/workflow_api/`, `scripts/`, `.github/` | `feat/p2-...` |
| **Person 3 (Agent, Cedar, Polly)** | `policies/`, `lambdas/cascade_api/`, `lambdas/polly_voice/` | `feat/p3-...` |
| **Person 4 (Web & Video)** | `web/`, `docs/` | `feat/p4-...` |

> **Rule:** Changes to `contracts/openapi.yaml` or `contracts/dynamodb-schema.md` require a quick ping in team chat so nobody's parser or UI breaks.

---

## 3. Git & Commit Workflow
1. Branch off `main` for each logical unit of work:
   ```bash
   git checkout main && git pull
   git checkout -b feat/p1-metar-rvr-parser
   ```
2. Keep commits **small and scoped** (Conventional Commits: `feat(engine): ...`, `fix(infra): ...`, `test(policies): ...`). Avoid giant single-dump commits.
3. Run your local checks before opening a PR:
   - `engine/`: `uv run pytest`
   - `infra/`: `npm test && npx cdk synth`
   - `web/`: `npm run build`
4. Open a short PR into `main`; merge as soon as GitHub Actions CI is green.

---

## 4. Weekend Sync Gates (IST)
- **Thu 23:30 IST:** AWS quotas checked (P2), `contracts/` frozen (P1+P4), skeleton CDK deployed (P2), pure-Python engine passing local tests (P1), Cedar rules drafted (P3).
- **Fri 20:00 IST (Integration Gate):** Live NOAA METAR in DynamoDB (P1+P2), Step Functions `GateHold` 15s demo run green (P2), live Cedar `DENY` + Polly MP3 via API (P3), Frontend wired to live API GW (P4).
- **Sat 18:00 IST (Feature Freeze):** All 3 screens + 3 replay modes working end-to-end live. Bug fixes, tests, and metrics only after this.
- **Sun 14:00 IST (Recording Freeze):** Incognito browser QA done, CloudWatch latency & rupee cost captured, record & edit 2:50 YouTube demo video.
- **Sun 21:00 IST:** Submit form (3-hour safety buffer before midnight IST).

---

## 5. New-Account AWS Rules (Do Not Violate in CDK)
- **Never** set `reservedConcurrentExecutions` or `provisionedConcurrency` on Lambdas (new accounts have a concurrency limit of 10 and CloudFormation will fail).
- Always use **Amazon Nova Lite via its inference profile ARN** (not bare model ID) and always keep a **labeled deterministic template fallback**.
- Always label simulated/replayed data clearly on screen (`PUBLISHED ROTATION MODEL`, `REPLAY MODE`, `TEMPLATE FALLBACK`).
