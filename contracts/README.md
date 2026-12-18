# Shared Contracts (`contracts/`)

This folder is the **single source of truth** between all 4 teammates so everyone can build in parallel without waiting on each other.

- `openapi.yaml` — HTTP API endpoints & JSON shapes shared by `lambdas/*` and `web/`.
- `dynamodb-schema.md` — Single-table PK/SK/GSI/TTL layout shared by `infra/` and `lambdas/*`.
- `fixtures/sample_cascade.json` — Canonical computed `BLR -> GOI` Delhi CAT-III cascade response used by `web/` before live API integration.
- `fixtures/delhi_meltdown_replay.json` — Real archived IEM/ASOS multi-airport METAR timeline replay for the Dec 18–19 2025 North India fog cascade.
- `fixtures/clear_morning_replay.json` — Real archived Jan 24–25 2026 clear-morning baseline replay proving ClearTail stays quiet.

> **Freeze Rule:** Coordinate in team chat before changing field names here after Thu 23:00 IST.
