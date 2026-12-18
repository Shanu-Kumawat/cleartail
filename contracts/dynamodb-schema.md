# DynamoDB Single-Table Schema (`cleartail-main`)

- **Billing Mode:** On-Demand (`PAY_PER_REQUEST`)
- **TTL Attribute:** `ttl` (Unix epoch seconds)
- **Primary Key:** `PK` (String), `SK` (String)
- **GSI1 (`GSI1PK`, `GSI1SK`):** Used by `metar-ingest` to find active `GateHold` watches waiting on a specific upstream airport's RVR recovery.

| Entity | `PK` | `SK` | `GSI1PK` / `GSI1SK` | TTL | Key Attributes |
| --- | --- | --- | --- | --- | --- |
| **METAR Snapshot** | `AIRPORT#<ICAO>` | `TS#<ISO_UTC>` | — | 48h | `raw_metar`, `rvr_m` (operational compatibility scalar), `measured_rvr_m`, `visibility_m`, `operational_visibility_m`, `rvr_source` (`MEASURED_RVR` \| `PREVAILING_VISIBILITY_PROXY`), `lvp_active`, `metar_age_min`, `weather_codes`, `temp_c`, `dewpoint_c`, `wind_speed_kt`, `fog_lift_ist`, `fog_lift_time_utc`, `fog_lift_visibility_m`, `fog_lift_basis`, `fog_lift_confidence`, `open_meteo_direct_radiation_wm2`, `open_meteo_shortwave_radiation_wm2`, `open_meteo_dewpoint_spread_c`, `open_meteo_wind_speed_kt`, `source` (`LIVE_NOAA` \| `REPLAY_ARCHIVE`) |
| **Tail Rotation** | `FLIGHT#<NUM>` | `DATE#<YYYY-MM-DD>` | — | 72h | `tail_reg`, `hops[]`, `provenance` (`PUBLISHED_ROTATION_MODEL`) |
| **GateHold Watch** | `HOLD#<ID>` | `META` | `WATCH#<ICAO>` / `STATUS#<STATE>#<ID>` | 7d | `flight`, `execution_arn`, `gate1_token`, `gate2_token`, `status`, `demo_mode` |
| **Cedar Audit Row** | `AUDIT#<HOLD_ID>` | `TS#<ISO_UTC>` | `AUDIT#GLOBAL` / `TS#<ISO_UTC>` | 30d | `decision` (`ALLOW` \| `DENY`), `policy_id`, `action`, `reason`, `resource` |
| **Polly Audio Cache** | `VOICE#<SHA256>` | `LANG#<hi-IN\|en-IN>` | — | 30d | `s3_key`, `voice_id` (`Kajal`), `text_preview` |
