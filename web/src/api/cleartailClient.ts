import {
  buildDeterministicCopilotReply,
  buildMockAirports,
  buildMockCascade,
  evaluateLocalCedar,
  isObservedTail,
  MOCK_AUDIT_SUMMARY,
} from "../data/mockFixtures";
import type {
  AirportStatus,
  AuditRecord,
  AuditSummaryResponse,
  CascadeResponse,
  CopilotLang,
  CopilotMessage,
  DemoMode,
  EndpointProbeResult,
  EndpointSpec,
  GateHoldDecisionPayload,
  GateHoldState,
  HealthResponse,
  VoiceLang,
  VoiceResponse,
} from "../types/cleartail";

export const DEPLOYED_AWS_API_URL =
  (import.meta.env.VITE_API_BASE_URL || "https://je81la0ru6.execute-api.ap-southeast-2.amazonaws.com").replace(/\/+$/, "");

const ENV_API_BASE = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/+$/, "");
let runtimeApiBase = ENV_API_BASE;

export function getApiBase(): string {
  return runtimeApiBase;
}

export function setApiBase(nextBase: string): void {
  runtimeApiBase = nextBase.replace(/\/+$/, "");
}

// Local in-memory store used only when API Base is empty or unreachable.
const localHolds = new Map<string, GateHoldState>();
const localAudits: AuditRecord[] = [...MOCK_AUDIT_SUMMARY.records];

async function fetchJson<T>(
  path: string,
  init?: RequestInit
): Promise<{ data: T; status: number; latencyMs: number }> {
  const base = getApiBase();
  const t0 = performance.now();
  const res = await fetch(`${base}${path}`, {
    ...init,
    headers: {
      "content-type": "application/json",
      ...(init?.headers ?? {}),
    },
  });
  const latencyMs = Math.round(performance.now() - t0);
  const data = await res.json();
  if (!res.ok) {
    throw new Error(data?.error || `HTTP ${res.status}`);
  }
  return { data: data as T, status: res.status, latencyMs };
}

function isStubResponse(data: unknown): boolean {
  return Boolean(data && typeof data === "object" && (data as { status?: string }).status === "stub_ok");
}

export async function fetchHealth(): Promise<HealthResponse> {
  if (getApiBase()) {
    try {
      const { data, latencyMs } = await fetchJson<{
        service?: string;
        region?: string;
        status?: string;
      }>("/v1/health");
      return {
        service: data.service ?? "cleartail-cascade-api",
        region: data.region ?? "ap-southeast-2",
        status: data.status ?? "ok",
        latency_ms: latencyMs,
        live_endpoint: true,
        raw: data,
      };
    } catch {
      return {
        service: "cleartail-api",
        region: "ap-southeast-2",
        status: "unreachable_fallback",
        latency_ms: 0,
        live_endpoint: false,
      };
    }
  }
  return {
    service: "local-contract-fixtures",
    region: "offline",
    status: "mock_ready",
    latency_ms: 1,
    live_endpoint: false,
  };
}

export async function fetchAirports(mode: DemoMode): Promise<{
  airports: AirportStatus[];
  fromLiveApi: boolean;
}> {
  if (getApiBase()) {
    try {
      const { data } = await fetchJson<{ airports?: AirportStatus[]; status?: string }>(
        `/v1/airports?mode=${encodeURIComponent(mode)}`
      );
      if (!isStubResponse(data) && Array.isArray(data.airports) && data.airports.length > 0) {
        return { airports: data.airports, fromLiveApi: true };
      }
    } catch {
      // Fall back to contract fixtures below
    }
  }
  return { airports: buildMockAirports(mode), fromLiveApi: false };
}

export async function fetchCascade(
  flight: string,
  mode: DemoMode
): Promise<{ cascade: CascadeResponse; fromLiveApi: boolean }> {
  // Observed ADS-B archive tails (e.g. VT-NHF) are served from the baked Dec 19
  // reconstruction fixture rather than the live scheduled-flight API catalog.
  if (isObservedTail(flight)) {
    return { cascade: buildMockCascade(flight, mode), fromLiveApi: false };
  }
  if (getApiBase()) {
    try {
      const { data } = await fetchJson<CascadeResponse & { status?: string }>(
        `/v1/cascade?flight=${encodeURIComponent(flight)}&mode=${encodeURIComponent(mode)}`
      );
      if (!isStubResponse(data) && Array.isArray(data.hops)) {
        return { cascade: data, fromLiveApi: true };
      }
    } catch {
      // Fall back to contract fixtures below
    }
  }
  return { cascade: buildMockCascade(flight, mode), fromLiveApi: false };
}

export async function startGateHold(params: {
  flight: string;
  upstream_airport: string;
  delay_threshold_min: number;
  demo_mode: boolean;
  gate2_timeout_seconds?: number;
}): Promise<GateHoldState> {
  if (getApiBase()) {
    const { data: created } = await fetchJson<{
      hold_id: string;
      flight: string;
      upstream_airport: string;
      demo_mode: boolean;
      execution_arn: string;
      status: GateHoldState["status"];
    }>("/v1/gatehold", {
      method: "POST",
      body: JSON.stringify(params),
    });
    return {
      ...created,
      delay_threshold_min: params.delay_threshold_min,
      awaiting_gate1_data: false,
      awaiting_gate2_human: false,
      timeline: [
        {
          at: new Date().toISOString(),
          state: created.status,
          detail: `Started Step Functions GateHold for ${created.flight}.`,
        },
      ],
    };
  }

  const holdId = `gh-sim-${Math.random().toString(16).slice(2, 10)}`;
  const now = new Date().toISOString();
  const state: GateHoldState = {
    hold_id: holdId,
    flight: params.flight,
    upstream_airport: params.upstream_airport,
    delay_threshold_min: params.delay_threshold_min,
    demo_mode: params.demo_mode,
    status: "WAITING_FOR_WHEEL_UP",
    execution_arn: `arn:aws:states:ap-southeast-2:local-mock:execution:ClearTail-GateHold:${holdId}`,
    awaiting_gate1_data: true,
    awaiting_gate2_human: false,
    simulated_local: true,
    timeline: [
      {
        at: now,
        state: "STARTING",
        detail: `Started simulated GateHold for ${params.flight} (mock contract mode).`,
      },
      {
        at: now,
        state: "WAITING_FOR_WHEEL_UP",
        detail: `HoldAtHome active. Gate 1 paused for ${params.upstream_airport} RVR/tail telemetry.`,
      },
    ],
  };
  localHolds.set(holdId, state);
  return structuredClone(state);
}

export async function getGateHold(holdId: string): Promise<GateHoldState> {
  if (getApiBase()) {
    const { data } = await fetchJson<GateHoldState>(
      `/v1/gatehold/${encodeURIComponent(holdId)}`
    );
    return data;
  }
  const existing = localHolds.get(holdId);
  if (!existing) {
    throw new Error(`Simulated GateHold '${holdId}' not found`);
  }
  return structuredClone(existing);
}

export async function releaseGate1Recovery(
  holdId: string,
  payload: { projected_delay_min: number; rvr_m: number; telemetry_source: string }
): Promise<void> {
  if (getApiBase()) {
    await fetchJson(`/v1/gatehold/${encodeURIComponent(holdId)}/recovery`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
    return;
  }

  const hold = localHolds.get(holdId);
  if (!hold || !hold.awaiting_gate1_data) {
    throw new Error("GateHold is not currently paused at Gate 1 (WaitForWheelUp)");
  }

  const now = new Date().toISOString();
  hold.awaiting_gate1_data = false;
  hold.projected_delay_min = payload.projected_delay_min;

  if (payload.projected_delay_min <= hold.delay_threshold_min) {
    hold.status = "GREEN_LIGHT_TO_LEAVE";
    hold.timeline.push({
      at: now,
      state: "GREEN_LIGHT_TO_LEAVE",
      detail: `Delay +${payload.projected_delay_min}m <= ${hold.delay_threshold_min}m threshold. Safe to head to airport.`,
    });
  } else {
    hold.status = "AWAITING_TRAVELER_DECISION";
    hold.awaiting_gate2_human = true;
    hold.timeline.push({
      at: now,
      state: "AWAITING_TRAVELER_DECISION",
      detail: `Projected delay +${payload.projected_delay_min}m exceeds threshold. Gate 2 waiting for traveler tap.`,
    });
  }
}

export async function releaseGate2Decision(
  holdId: string,
  payload: GateHoldDecisionPayload
): Promise<void> {
  if (getApiBase()) {
    await fetchJson(`/v1/gatehold/${encodeURIComponent(holdId)}/decision`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
    return;
  }

  const hold = localHolds.get(holdId);
  if (!hold || !hold.awaiting_gate2_human) {
    throw new Error("GateHold is not currently paused at Gate 2 (WaitForTravelerDecision)");
  }

  const now = new Date().toISOString();
  const cedar = evaluateLocalCedar(payload.choice, payload, hold.projected_delay_min ?? 135);
  const actionId = payload.choice === "notify_family" ? "notify_pickup_contact" : "recommend_switch";
  const finalState =
    cedar.decision === "ALLOW" ? "ACTION_APPROVED_AND_NOTIFIED" : "BLOCKED_BY_CEDAR";

  hold.awaiting_gate2_human = false;
  hold.status = finalState;
  hold.cedar_result = cedar;
  hold.timeline.push({
    at: now,
    state: finalState,
    detail: `Cedar ${cedar.decision} (${cedar.policy_id}) for ${actionId} on ${payload.alternative_flight}.`,
  });

  localAudits.unshift({
    audit_id: `AUDIT#${holdId}`,
    action: actionId,
    resource: payload.alternative_flight,
    decision: cedar.decision,
    policy_id: cedar.policy_id,
    reason: cedar.reason || "",
    created_at: now,
  });
}

export async function synthesizeVoiceAlert(params: {
  text: string;
  lang: VoiceLang;
  flight: string;
  notify_family?: boolean;
}): Promise<VoiceResponse> {
  if (getApiBase()) {
    try {
      const { data } = await fetchJson<VoiceResponse & { status?: string }>("/v1/voice", {
        method: "POST",
        body: JSON.stringify(params),
      });
      if (!isStubResponse(data) && data.audio_url) {
        return data;
      }
    } catch {
      // Fall back below
    }
  }

  return {
    audio_url: null,
    voice_id: "Kajal",
    lang: params.lang,
    cache_hit: false,
    sha256: "local-preview",
    text: params.text,
    fallback_browser_tts: true,
  };
}

export async function askCopilot(params: {
  query: string;
  lang: CopilotLang;
  cascade: CascadeResponse;
}): Promise<CopilotMessage> {
  if (getApiBase() && !isObservedTail(params.cascade.flight)) {
    try {
      const { data } = await fetchJson<{
        answer?: string;
        provenance?: string;
        verified_numbers?: string[];
        cedar_badge?: "ALLOW" | "DENY" | "INFO";
        status?: string;
      }>("/v1/copilot", {
        method: "POST",
        body: JSON.stringify({
          query: params.query,
          lang: params.lang,
          flight: params.cascade.flight,
          mode: params.cascade.mode,
        }),
      });
      if (!isStubResponse(data) && data.answer) {
        return {
          id: `msg-${Date.now()}`,
          role: "assistant",
          lang: params.lang,
          text: data.answer,
          provenance: data.provenance || "BEDROCK_MANTLE",
          cedar_badge: data.cedar_badge || "INFO",
          verified_numbers: data.verified_numbers || [],
        };
      }
    } catch {
      // Deterministic template fallback below
    }
  }

  const fallback = buildDeterministicCopilotReply(params.query, params.lang, params.cascade);
  return {
    id: `msg-${Date.now()}`,
    role: "assistant",
    lang: params.lang,
    text: fallback.text,
    provenance: "TEMPLATE_FALLBACK (engine-verified)",
    cedar_badge: fallback.cedar_badge,
    verified_numbers: fallback.verified_numbers,
  };
}

export async function fetchAuditSummary(): Promise<{
  summary: AuditSummaryResponse;
  fromLiveApi: boolean;
}> {
  if (getApiBase()) {
    try {
      const { data } = await fetchJson<AuditSummaryResponse & { status?: string }>("/v1/audit");
      if (!isStubResponse(data) && Array.isArray(data.records)) {
        return { summary: data, fromLiveApi: true };
      }
    } catch {
      // Fall back to local + contract summary below
    }
  }

  const allowCount = localAudits.filter((r) => r.decision === "ALLOW").length;
  const denyCount = localAudits.filter((r) => r.decision === "DENY").length;
  return {
    summary: {
      records: localAudits.slice(0, 20),
      metrics: {
        ...MOCK_AUDIT_SUMMARY.metrics,
        cedar_allow_count: Math.max(MOCK_AUDIT_SUMMARY.metrics.cedar_allow_count, allowCount),
        cedar_deny_count: Math.max(MOCK_AUDIT_SUMMARY.metrics.cedar_deny_count, denyCount),
      },
    },
    fromLiveApi: false,
  };
}

export const OPENAPI_ENDPOINTS: EndpointSpec[] = [
  {
    id: "health",
    method: "GET",
    path: "/v1/health",
    owner: "Cascade API Lambda",
    summary: "Service health & region check",
  },
  {
    id: "airports",
    method: "GET",
    path: "/v1/airports?mode=delhi_meltdown",
    owner: "Cascade API Lambda",
    summary: "Latest METAR/RVR and LVP status across 11 Indian airports",
  },
  {
    id: "cascade",
    method: "GET",
    path: "/v1/cascade?flight=6E-214&mode=delhi_meltdown",
    owner: "Cascade API Lambda",
    summary: "Compute 3-hop upstream tail cascade & Cedar alternative checks",
  },
  {
    id: "gatehold_start",
    method: "POST",
    path: "/v1/gatehold",
    owner: "GateHold Workflow Lambda",
    summary: "Start a Step Functions ClearTail-GateHold execution",
    sampleBody: {
      flight: "6E-214",
      upstream_airport: "VIDP",
      delay_threshold_min: 90,
      demo_mode: true,
      gate2_timeout_seconds: 45,
    },
  },
  {
    id: "gatehold_get",
    method: "GET",
    path: "/v1/gatehold/{holdId}",
    owner: "GateHold Workflow Lambda",
    summary: "Read live GateHold status, gate flags, Cedar result, and timeline",
  },
  {
    id: "gatehold_recovery",
    method: "POST",
    path: "/v1/gatehold/{holdId}/recovery",
    owner: "GateHold Workflow Lambda",
    summary: "Release Gate 1 (WaitForWheelUp) waitForTaskToken",
    sampleBody: {
      projected_delay_min: 136,
      rvr_m: 150,
      telemetry_source: "REPLAY_ARCHIVE",
    },
  },
  {
    id: "gatehold_decision",
    method: "POST",
    path: "/v1/gatehold/{holdId}/decision",
    owner: "GateHold Workflow Lambda",
    summary: "Release Gate 2 (WaitForTravelerDecision) & trigger Cedar verification",
    sampleBody: {
      choice: "switch",
      alternative_flight: "QP-1402",
      upstream_min_rvr_m: 3000,
      touches_lvp_hub: false,
      fare_delta_inr: 2800,
      max_budget_inr: 4500,
      family_alert_consent: true,
      local_hour_ist: 9,
      metar_age_min: 12,
    },
  },
  {
    id: "copilot",
    method: "POST",
    path: "/v1/copilot",
    owner: "Cascade API Lambda",
    summary: "Ask the Bedrock Mantle Co-Pilot in English or Hindi (with Cedar check)",
    sampleBody: {
      query: "Why is 6E-214 delayed if Bangalore is sunny?",
      lang: "en",
      flight: "6E-214",
      mode: "delhi_meltdown",
    },
  },
  {
    id: "audit",
    method: "GET",
    path: "/v1/audit",
    owner: "Cascade API Lambda",
    summary: "Recent Cedar ALLOW/DENY decisions and CloudWatch/cost stats",
  },
  {
    id: "voice",
    method: "POST",
    path: "/v1/voice",
    owner: "Polly Voice Lambda",
    summary: "Synthesize or return cached Amazon Polly Kajal (hi-IN / en-IN) MP3 URL",
    sampleBody: {
      text: "ClearTail alert: Delhi fog delay detected. Please hold at home.",
      lang: "en-IN",
      flight: "6E-214",
      notify_family: false,
    },
  },
];

export async function probeEndpoint(
  spec: EndpointSpec,
  holdId?: string
): Promise<EndpointProbeResult> {
  const resolvedPath = spec.path.replace("{holdId}", holdId || "gh-demo");
  const checkedAt = new Date().toISOString();

  if (!getApiBase()) {
    return {
      id: spec.id,
      httpStatus: 200,
      latencyMs: 1,
      modeLabel: "MOCK_FALLBACK",
      payload: {
        note: "API Base URL is empty (Mock Contract Mode). Toggle Live AWS API in navbar to call AWS.",
        endpoint: `${spec.method} ${resolvedPath}`,
      },
      checkedAt,
    };
  }

  const t0 = performance.now();
  try {
    const res = await fetch(`${getApiBase()}${resolvedPath}`, {
      method: spec.method,
      headers: { "content-type": "application/json" },
      body: spec.method === "POST" ? JSON.stringify(spec.sampleBody ?? {}) : undefined,
    });
    const latencyMs = Math.round(performance.now() - t0);
    const payload = await res.json().catch(() => ({}));
    const stub = isStubResponse(payload);
    return {
      id: spec.id,
      httpStatus: res.status,
      latencyMs,
      modeLabel: stub ? "LIVE_STUB_OK" : res.ok ? "LIVE_IMPLEMENTED" : "ERROR",
      payload,
      checkedAt,
    };
  } catch (err) {
    return {
      id: spec.id,
      httpStatus: null,
      latencyMs: Math.round(performance.now() - t0),
      modeLabel: "ERROR",
      payload: { error: err instanceof Error ? err.message : "Network request failed" },
      checkedAt,
    };
  }
}
