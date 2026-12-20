# ClearTail visual system

## Direction

The primary surface is a **miniature airfield planet**: a dark God's-eye operational globe centred on India, filled with exaggerated runway/terminal models, low pearly fog masses, luminous rotation arcs, dense geographic airport context, and small schematic aircraft moving through domestic corridors. Supporting surfaces are sparse operations ledgers rather than nested dashboard cards.

The design is intentionally not a generic SaaS dashboard. It should feel like a control-room object that a judge can understand in seconds:

1. the flight and decision strip on the left;
2. the physical upstream weather system on the globe;
3. airport evidence on demand;
4. provenance always visible.

## Truth hierarchy

The spectacle is subordinate to data honesty.

- Delay, queue, capacity, demand, visibility, fog-lift, and Cedar decision values come from the deterministic backend contract or labelled local fixtures.
- Aircraft motion is **schematic rotation/traffic motion**, not live ADS-B tracking. This label must remain visible.
- Extra airports beyond the 11 weather-observed stations are **geographic context only**. They may fill the miniature planet visually, but they must remain dimmer than evidence airports and must never receive invented fog, LVP, delay, or operational badges.
- Corridors beyond the selected aircraft rotation are schematic domestic traffic context. They are not live routes, real airline schedules, or measured traffic density.
- Rotation assignments remain `PUBLISHED_ROTATION_MODEL`; replay weather remains `REPLAY_ARCHIVE`; live weather remains `LIVE_NOAA`.
- The selected-flight aircraft and other moving aircraft are explanatory visualizations. They must not be described as real tail positions.
- Fog masses are visual severity encodings derived from visibility/LVP state, not cloud-cover imagery.

## Implementation provenance

The globe scene, India fog layers, airport dioramas, and operational UI are original React + Cesium code in `web/src/globe/`. The wind streamline advection and flowing-highlight GLSL renderer in `web/src/globe/windStreamlines.ts` and `web/src/globe/windRenderer.ts` are adapted under the MIT license from `bilawalsidhu/gods-eye-view` (see `web/THIRD_PARTY_NOTICES.md` for full attribution and license notices).

External runtime data/assets:

- CesiumJS, Apache-2.0, npm package `cesium`.
- Esri ArcGIS World Imagery tiles, used through Cesium with provider credit enabled.
- OpenStreetMap tiles only as an imagery fallback if the ArcGIS provider cannot initialize.
- IBM Plex Sans Variable and IBM Plex Mono are self-hosted through Fontsource.
- Context airport coordinates are compiled from public-domain OurAirports airport reference data; only identity/location/runway-orientation-style geography is used, not weather or operational state.
- Aircraft silhouettes, fog textures, runway models, and the favicon are generated locally in code/SVG.

## Palette

- `bone` `#e8e1d3` — primary operational text and labels.
- `amber` `#f2a33c` — runway light, traveler action, delay, fog-affected rotation.
- `cyan` `#63d7df` — clear air and safe evidence.
- `lvp red` `#ff5d5d` — low-visibility operations and denied side effects.
- `go green` `#69d99b` — approved/safe terminal states.
- background `#030608` with restrained translucent panels.

Color is never the only state channel: rows and readouts also use text labels such as `lvp fog`, `clear`, `blocked`, and `safe`.

## Typography

IBM Plex Mono is used for operational facts, labels, route ledgers, and measurements. IBM Plex Sans is used for explanatory copy. Large numerals are intentionally compact and tabular. Interface copy prefers lowercase operational language, while airport codes, flight numbers, METARs, policy IDs, and provenance tokens retain their canonical capitalization.

## Surface model

- `world`: the miniature planet plus one flight strip, rotation chain, airport readout, and provenance strip.
- `airports`: one scan-able fog ledger, not cards.
- `hold`: a three-gate workflow strip, one decision column, and one evidence/activity column.
- `copilot`: a transcript plus alternatives ledger; the AI explains but never owns numbers.
- `audit`: metrics strip and immutable Cedar decision table.
- `api`: OpenAPI route ledger with inline probe output.

## Motion and accessibility

Continuous motion is limited to explanatory globe state: aircraft progression, fog breathing, and route glow. UI controls use short transform/color transitions only. Keyboard users can cycle airports with `prev`/`next`, all primary actions are native buttons, and mode/flight toggles expose pressed state.

Reduced-motion mode freezes aircraft progression and fog pulsing. If WebGL or Cesium initialization fails, the app renders a schematic airport-state fallback rather than breaking the zero-login demo.

## Performance

Cesium is loaded lazily from the world route. `vite-plugin-cesium` uses `rebuildCesium: true` so the production build emits a lazy Cesium bundle instead of a blocking external script. Fonts are local. The globe targets 30 fps and disables unused Cesium widgets.
