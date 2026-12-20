export type DemoMode = "delhi_meltdown" | "live" | "clear_morning";
export type AppRoute =
  | "/radar"
  | "/airports"
  | "/gatehold"
  | "/copilot"
  | "/audit"
  | "/endpoints";

export type CopilotLang = "en" | "hi";
export type VoiceLang = "en-IN" | "hi-IN";

export interface ProvenanceInfo {
  weather: "LIVE_NOAA" | "REPLAY_ARCHIVE" | "MIXED_LIVE_AND_REPLAY";
  rotation: "PUBLISHED_ROTATION_MODEL" | "ADSB_LOL_ARCHIVE_RECONSTRUCTION";
  ai?: "BEDROCK_MANTLE" | "TEMPLATE_FALLBACK";
}

export interface HealthResponse {
  service: string;
  region: string;
  status: string;
  latency_ms: number;
  live_endpoint: boolean;
  raw?: unknown;
}

export interface CascadeHop {
  hop: number;
  airport: string;
  city: string;
  scheduled_ist: string;
  rvr_m: number;
  lvp_active: boolean;
  runway_rate_per_hr?: number;
  queue_backlog_min?: number;
  turnaround_slack_absorbed_min?: number;
  propagated_delay_min: number;
  metar_age_min: number;
  runway_wait_min?: number;
  backlog_aircraft?: number;
  effective_capacity_per_hr?: number;
  demand_per_hr?: number;
  operational_visibility_m?: number;
  visibility_source?: string;
  assessment_source?: string;
}

export interface AlternativeFlight {
  flight: string;
  departure_ist: string;
  fare_delta_inr: number;
  upstream_origin: string;
  upstream_min_rvr_m: number;
  touches_lvp_hub: boolean;
  cedar_decision: "ALLOW" | "DENY";
  cedar_policy_id: string;
  cedar_reason: string;
  cedar_audit_written?: boolean;
}

export interface CascadeResponse {
  flight: string;
  route: string;
  tail_reg: string;
  mode: DemoMode;
  provenance: ProvenanceInfo;
  airline_board_status: string;
  cleartail_status: string;
  projected_delay_min: number;
  projected_delay_range_min: [number, number];
  recommendation: string;
  assessment_source?: string;
  fog_lift_eta_ist: string | null;
  hops: CascadeHop[];
  alternatives: AlternativeFlight[];
  data_source_label?: string;
  leg_callsigns?: Array<string | null>;
  observed_callsigns?: string[];
  observed_not_scheduled?: boolean;
}

export interface AirportStatus {
  icao: string;
  city: string;
  region: "North Fog Belt" | "West / Central" | "South / Coastal";
  raw_metar: string;
  rvr_m: number;
  visibility_m: number;
  lvp_active: boolean;
  temp_c: number;
  dewpoint_c: number;
  fog_lift_ist: string | null;
  metar_age_min: number;
  source: "LIVE_NOAA" | "REPLAY_ARCHIVE";
}

export interface GateHoldTimelineEvent {
  at: string;
  state: string;
  detail: string;
}

export interface CedarResult {
  decision: "ALLOW" | "DENY";
  policy_id: string;
  reason?: string;
  errors?: unknown[];
  engine: string;
}

export interface GateHoldState {
  hold_id: string;
  flight: string;
  upstream_airport: string;
  delay_threshold_min: number;
  demo_mode: boolean;
  status:
    | "STARTING"
    | "WAITING_FOR_WHEEL_UP"
    | "GREEN_LIGHT_TO_LEAVE"
    | "AWAITING_TRAVELER_DECISION"
    | "ACTION_APPROVED_AND_NOTIFIED"
    | "BLOCKED_BY_CEDAR"
    | "TIMED_OUT_SAFE_REMINDER";
  execution_arn: string;
  awaiting_gate1_data: boolean;
  awaiting_gate2_human: boolean;
  projected_delay_min?: number;
  cedar_result?: CedarResult;
  timeline: GateHoldTimelineEvent[];
  simulated_local?: boolean;
}

export interface GateHoldDecisionPayload {
  choice: "switch" | "keep" | "notify_family";
  alternative_flight: string;
  upstream_min_rvr_m: number;
  touches_lvp_hub: boolean;
  fare_delta_inr: number;
  max_budget_inr: number;
  family_alert_consent: boolean;
  local_hour_ist: number;
  metar_age_min: number;
}

export interface VoiceResponse {
  audio_url: string | null;
  voice_id: "Kajal";
  lang: VoiceLang;
  cache_hit: boolean;
  sha256: string;
  text: string;
  fallback_browser_tts?: boolean;
}

export interface CopilotMessage {
  id: string;
  role: "user" | "assistant";
  lang: CopilotLang;
  text: string;
  provenance?: string;
  cedar_badge?: "ALLOW" | "DENY" | "INFO";
  verified_numbers?: string[];
}

export interface AuditRecord {
  audit_id: string;
  action: string;
  resource: string;
  decision: "ALLOW" | "DENY";
  policy_id: string;
  reason: string;
  created_at: string;
}

export interface AuditSummaryResponse {
  records: AuditRecord[];
  metrics: {
    workflow_p50_ms: number;
    workflow_p95_ms: number;
    cascade_p50_ms: number;
    cedar_allow_count: number;
    cedar_deny_count: number;
    cost_first_voice_inr: number;
    cost_cached_voice_inr: number;
    source: "CLOUDWATCH_LIVE" | "ESTIMATED_UNIT_MODEL";
  };
}

export interface EndpointSpec {
  id: string;
  method: "GET" | "POST";
  path: string;
  owner: string;
  summary: string;
  sampleBody?: Record<string, unknown>;
}

export interface EndpointProbeResult {
  id: string;
  httpStatus: number | null;
  latencyMs: number;
  modeLabel: "LIVE_IMPLEMENTED" | "LIVE_STUB_OK" | "MOCK_FALLBACK" | "ERROR";
  payload: unknown;
  checkedAt: string;
}
