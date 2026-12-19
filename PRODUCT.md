# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Primary users are North Indian air travelers facing winter fog disruption, especially a traveler deciding whether to leave home, wait, or switch flights before the airport board admits a delay. Secondary confirmed users are Winter Hacks judges evaluating a zero-login technical demo; for this pass the user explicitly prioritizes "judge demo as well as shock and awe."

## Product Purpose

ClearTail warns travelers early when their aircraft's upstream rotation is already trapped in fog, before the airline departure board reflects the cascade. It turns opaque weather and aircraft-rotation data into a plain decision: leave as planned, stay home for now, or choose a safer backup flight. Success in the hackathon demo is that a judge understands the cascade, the enforced safety boundary, and the AWS-backed proof within seconds while still being able to explore the system hands-on.

## Positioning

Airport screens show only the local departure state. ClearTail's distinct mechanism is a three-hop upstream tail cascade: observed METAR/RVR evidence drives a deterministic runway-queue model, the aircraft rotation propagates delay downstream, Cedar policies allow or deny side effects, and the interface exposes provenance instead of presenting simulated or replayed evidence as live truth.

## Operating Context

The product is evaluated as a zero-login public web demo. Judges can enter the Delhi CAT-III meltdown replay, clear-morning replay, or live mode without signup. The demo must remain useful when AWS or external weather access is unavailable by falling back to clearly labelled contract fixtures. The hackathon setting rewards an immediate, memorable demonstration, but the product's credibility depends on radical data honesty.

## Capabilities and Constraints

- Deterministic METAR parsing, operational visibility provenance, fluid runway-queue simulation, three-hop rotation propagation, fog-recovery estimation, and uncertainty ranges live in the pure Python engine.
- Cedar enforces side-effect decisions; audit rows and policy IDs must remain visible rather than hidden behind AI copy.
- Bedrock/Polly/copilot output is explanatory only; numerical claims must come from deterministic tools or labelled fallbacks.
- Primary public flows must never require login.
- Provenance labels such as `LIVE_NOAA`, `REPLAY_ARCHIVE`, `PUBLISHED_ROTATION_MODEL`, `TIME_AWARE_QUEUE_MODEL`, `TEMPLATE_FALLBACK`, `ADSB_LOL_ARCHIVE_RECONSTRUCTION`, `ERA5_OPENMETEO_ARCHIVE`, `LIVE_OPENMETEO`, and `SCHEMATIC_OPS_MODEL` are product facts and must survive visual redesign.
- Observed rotations (registrations such as `VT-NHF`) are reconstructed from the adsb.lol whole-sky archive (ODbL) for the exact replay day: ground contact where receivers exist, terminal-proximity inference where they do not, physical plausibility gates on every leg. Callsigns come from transmitted ADS-B metadata, never schedule matching. Times are observed movement, minute-grade approximate at inferred endpoints — they are not published schedules.
- Canonical Delhi meltdown replay facts currently include flight `6E-214`, projected delay `136` minutes, range `[58, 273]`, and fog lift `11:30 IST`.
- The user confirmed that everything visual may change during this replacement.
- Resolved visual direction: the primary judge path is the miniature airfield planet — a dark operational globe with exaggerated airport models, schematic aircraft motion, and sparse ledger-style supporting surfaces.

## Brand Commitments

Name: ClearTail. Voice should be plain, direct, and traveler-legible while preserving exact operational labels where they carry truth. No commitment to the current visual system; the user explicitly allows replacing all of it.

## Evidence on Hand

- Real archived replay packs in `contracts/fixtures/` and their generator inputs.
- Canonical cascade fixture `contracts/fixtures/sample_cascade.json`.
- OpenAPI contract `contracts/openapi.yaml`.
- Live deployed API base documented in the repository, though local offline fallback must remain functional.
- Existing React/Vite frontend in `web/` with landing, flight check, city weather, alerts, helper, safety log, and API explorer surfaces.

## Product Principles

1. Code decides; AI explains; Cedar enforces.
2. Show the upstream mechanism, not just a delay claim.
3. Never blur replay, live, estimated, and fallback evidence.
4. The first screen must produce an actionable traveler decision and a memorable judge demo.
5. Experimental spectacle is welcome only when it makes the operational truth clearer.

## Accessibility & Inclusion

The public demo must remain keyboard-usable, readable at high contrast, safe under reduced-motion settings, and understandable without relying on color alone.
