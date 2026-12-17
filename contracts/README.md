# Shared Contracts (`contracts/`)

This folder is the **single source of truth** between all 4 teammates so everyone can build in parallel without waiting on each other.

- `openapi.yaml` — HTTP API endpoints & JSON shapes shared by `lambdas/*` and `web/`.
- `dynamodb-schema.md` — Single-table PK/SK/GSI/TTL layout shared by `infra/` and `lambdas/*`.
- `fixtures/sample_cascade.json` — Realistic `BLR -> GOI` Delhi CAT-III cascade response used by `web/` before live API integration.
- `fixtures/delhi_meltdown_replay.json` — Starter replay fixture for Person 1 to expand with full hourly VIDP METAR progression.
- `fixtures/clear_morning_replay.json` — Baseline clear-sky replay fixture proving ClearTail stays quiet.

> **Freeze Rule:** Coordinate in team chat before changing field names here after Thu 23:00 IST.
