# Shared Contracts (`contracts/`)

Single source of truth for API shapes, DynamoDB keys, and replay fixtures shared across backend Lambdas and the frontend SPA:

- `openapi.yaml`: HTTP API endpoints and JSON contracts shared by `lambdas/*` and `web/`.
- `dynamodb-schema.md`: Single-table `PK`/`SK`/`GSI1`/TTL layout shared by `infra/` and `lambdas/*`.
- `fixtures/sample_cascade.json`: Canonical computed `BLR -> GOI` Delhi CAT-III cascade response used for offline UI fallback and contract tests.
- `fixtures/delhi_meltdown_replay.json`: Real archived IEM/ASOS multi-airport METAR timeline replay for the Dec 18-19 2025 North India fog cascade.
- `fixtures/clear_morning_replay.json`: Real archived Jan 24-25 2026 clear-morning baseline replay proving ClearTail stays quiet when skies are clear.
