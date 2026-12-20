import clearMorningReplay from "../../../contracts/fixtures/clear_morning_replay.json";
import delhiMeltdownReplay from "../../../contracts/fixtures/delhi_meltdown_replay.json";
import observedRotationsFixture from "../../../contracts/fixtures/observed_rotations.json";
import sampleCascade from "../../../contracts/fixtures/sample_cascade.json";
import type {
  AirportStatus,
  AuditSummaryResponse,
  CascadeResponse,
  CedarResult,
  CopilotLang,
  DemoMode,
  GateHoldDecisionPayload,
} from "../types/cleartail";

const SAMPLE_CASCADE_FIXTURE: CascadeResponse = {
  ...sampleCascade,
  mode: sampleCascade.mode as CascadeResponse["mode"],
  provenance: sampleCascade.provenance as CascadeResponse["provenance"],
  alternatives: sampleCascade.alternatives as CascadeResponse["alternatives"],
  projected_delay_range_min: [
    sampleCascade.projected_delay_range_min[0] ?? 0,
    sampleCascade.projected_delay_range_min[1] ?? 0,
  ],
};

interface ObservedRotationBake {
  flight: string;
  route: string;
  tail_reg: string;
  mode: string;
  provenance: { weather: string; rotation: string };
  observed_callsigns: string[];
  leg_callsigns: Array<string | null>;
  observed_not_scheduled: boolean;
  airline_board_status: string;
  cleartail_status: string;
  projected_delay_min: number;
  projected_delay_range_min: [number, number];
  recommendation: string;
  assessment_source?: string;
  fog_lift_eta_ist: string | null;
  hops: Array<Record<string, unknown>>;
}

const OBSERVED_ROTATIONS = new Map<string, ObservedRotationBake>(
  (observedRotationsFixture.rotations as unknown as ObservedRotationBake[]).map((entry) => [entry.flight, entry])
);

export function isObservedTail(flight: string): boolean {
  return OBSERVED_ROTATIONS.has(flight.trim().toUpperCase());
}

export interface FlightOption {
  flight: string;
  label: string;
  route: string;
  tail_reg: string;
  upstream_airport: string;
  hops: Array<{
    airport: string;
    city: string;
    scheduled_ist: string;
    slack_min: number;
  }>;
}

export const CURATED_FLIGHTS: FlightOption[] = [
  {
    flight: "6E-214",
    label: "6E-214 · Bangalore to Goa (11:00 AM)",
    route: "BLR -> GOI",
    tail_reg: "VT-IJB",
    upstream_airport: "VIDP",
    hops: [
      { airport: "VIDP", city: "Delhi", scheduled_ist: "06:00", slack_min: 0 },
      { airport: "VOHS", city: "Hyderabad", scheduled_ist: "08:40", slack_min: 20 },
      { airport: "VOBL", city: "Bangalore", scheduled_ist: "11:00", slack_min: 0 },
    ],
  },
  {
    flight: "AI-504",
    label: "AI-504 · Chennai to Pune (11:20 AM)",
    route: "MAA -> PNQ",
    tail_reg: "VT-EXN",
    upstream_airport: "VILK",
    hops: [
      { airport: "VILK", city: "Lucknow", scheduled_ist: "06:15", slack_min: 0 },
      { airport: "VABB", city: "Mumbai", scheduled_ist: "08:50", slack_min: 25 },
      { airport: "VOMM", city: "Chennai", scheduled_ist: "11:20", slack_min: 0 },
    ],
  },
  {
    flight: "UK-812",
    label: "UK-812 · Mumbai to Goa (11:45 AM)",
    route: "BOM -> GOI",
    tail_reg: "VT-TNA",
    upstream_airport: "VABB",
    hops: [
      { airport: "VABB", city: "Mumbai", scheduled_ist: "07:10", slack_min: 0 },
      { airport: "VOBL", city: "Bangalore", scheduled_ist: "09:20", slack_min: 25 },
      { airport: "VABB", city: "Mumbai", scheduled_ist: "11:45", slack_min: 0 },
    ],
  },
];

// real tails reconstructed from the adsb.lol dec 19 2025 archive — observed
// movement, not published-schedule models. labels stay honest in the pickers.
for (const bake of observedRotationsFixture.rotations as unknown as ObservedRotationBake[]) {
  const primaryCallsign = bake.observed_callsigns[0] ?? null;
  CURATED_FLIGHTS.push({
    flight: bake.flight,
    label: `${bake.flight} · real tail ${primaryCallsign ? `(${primaryCallsign}) ` : ""}· ${bake.route}`,
    route: bake.route,
    tail_reg: bake.tail_reg,
    upstream_airport: (bake.hops[0]?.airport as string) ?? "VIDP",
    hops: bake.hops.map((hop) => ({
      airport: hop.airport as string,
      city: (hop.city as string) ?? (hop.airport as string),
      scheduled_ist: hop.scheduled_ist as string,
      slack_min: 0,
    })),
  });
}

const BASE_11_AIRPORTS: Array<{
  icao: string;
  city: string;
  region: AirportStatus["region"];
  meltdown_rvr: number;
  clear_rvr: number;
  temp_c: number;
  dewpoint_c: number;
  fog_lift_ist: string | null;
  raw_meltdown: string;
  raw_clear: string;
}> = [
  {
    icao: "VIDP",
    city: "Delhi IGI",
    region: "North Fog Belt",
    meltdown_rvr: delhiMeltdownReplay.airports.VIDP.rvr_m,
    clear_rvr: clearMorningReplay.airports.VIDP.rvr_m,
    temp_c: 7,
    dewpoint_c: 7,
    fog_lift_ist: delhiMeltdownReplay.airports.VIDP.fog_lift_ist,
    raw_meltdown: delhiMeltdownReplay.airports.VIDP.raw_metar,
    raw_clear: clearMorningReplay.airports.VIDP.raw_metar,
  },
  {
    icao: "VILK",
    city: "Lucknow",
    region: "North Fog Belt",
    meltdown_rvr: delhiMeltdownReplay.airports.VILK.rvr_m,
    clear_rvr: 3500,
    temp_c: 6,
    dewpoint_c: 6,
    fog_lift_ist: delhiMeltdownReplay.airports.VILK.fog_lift_ist,
    raw_meltdown: delhiMeltdownReplay.airports.VILK.raw_metar,
    raw_clear: "VILK 180330Z 28006KT 3500 HZ NSC 12/07 Q1017",
  },
  {
    icao: "VIAR",
    city: "Amritsar",
    region: "North Fog Belt",
    meltdown_rvr: 150,
    clear_rvr: 3000,
    temp_c: 5,
    dewpoint_c: 5,
    fog_lift_ist: "11:30 IST",
    raw_meltdown: "VIAR 180030Z 00000KT 0150 R34/0150N FG VV001 05/05 Q1019",
    raw_clear: "VIAR 180330Z 30005KT 3000 HZ NSC 11/06 Q1018",
  },
  {
    icao: "VIJP",
    city: "Jaipur",
    region: "North Fog Belt",
    meltdown_rvr: 450,
    clear_rvr: 5000,
    temp_c: 9,
    dewpoint_c: 8,
    fog_lift_ist: "09:45 IST",
    raw_meltdown: "VIJP 180030Z 02003KT 0450 R27/0450N FG 09/08 Q1017",
    raw_clear: "VIJP 180330Z 29006KT 5000 NSC 16/08 Q1016",
  },
  {
    icao: "VEPT",
    city: "Patna",
    region: "North Fog Belt",
    meltdown_rvr: 300,
    clear_rvr: 3200,
    temp_c: 8,
    dewpoint_c: 8,
    fog_lift_ist: "10:30 IST",
    raw_meltdown: "VEPT 180030Z 00000KT 0300 R25/0300N FG VV001 08/08 Q1017",
    raw_clear: "VEPT 180330Z 27005KT 3200 HZ NSC 14/08 Q1016",
  },
  {
    icao: "VABB",
    city: "Mumbai",
    region: "West / Central",
    meltdown_rvr: delhiMeltdownReplay.airports.VABB.rvr_m,
    clear_rvr: 6000,
    temp_c: 25,
    dewpoint_c: 18,
    fog_lift_ist: null,
    raw_meltdown: delhiMeltdownReplay.airports.VABB.raw_metar,
    raw_clear: "VABB 180330Z 31008KT 6000 NSC 26/18 Q1014",
  },
  {
    icao: "VOHS",
    city: "Hyderabad",
    region: "South / Coastal",
    meltdown_rvr: delhiMeltdownReplay.airports.VOHS.rvr_m,
    clear_rvr: clearMorningReplay.airports.VOHS.rvr_m,
    temp_c: 22,
    dewpoint_c: 14,
    fog_lift_ist: null,
    raw_meltdown: delhiMeltdownReplay.airports.VOHS.raw_metar,
    raw_clear: clearMorningReplay.airports.VOHS.raw_metar,
  },
  {
    icao: "VOBL",
    city: "Bangalore",
    region: "South / Coastal",
    meltdown_rvr: delhiMeltdownReplay.airports.VOBL.rvr_m,
    clear_rvr: clearMorningReplay.airports.VOBL.rvr_m,
    temp_c: 24,
    dewpoint_c: 13,
    fog_lift_ist: null,
    raw_meltdown: delhiMeltdownReplay.airports.VOBL.raw_metar,
    raw_clear: clearMorningReplay.airports.VOBL.raw_metar,
  },
  {
    icao: "VOGO",
    city: "Goa Dabolim",
    region: "South / Coastal",
    meltdown_rvr: 8000,
    clear_rvr: 9999,
    temp_c: 27,
    dewpoint_c: 19,
    fog_lift_ist: null,
    raw_meltdown: "VOGO 180030Z 29006KT 8000 FEW020 27/19 Q1013",
    raw_clear: "VOGO 180330Z 29008KT 9999 FEW020 28/19 Q1013",
  },
  {
    icao: "VOMM",
    city: "Chennai",
    region: "South / Coastal",
    meltdown_rvr: 7000,
    clear_rvr: 8000,
    temp_c: 26,
    dewpoint_c: 20,
    fog_lift_ist: null,
    raw_meltdown: "VOMM 180030Z 06008KT 7000 SCT025 26/20 Q1014",
    raw_clear: "VOMM 180330Z 06009KT 8000 SCT025 27/20 Q1014",
  },
  {
    icao: "VECC",
    city: "Kolkata",
    region: "West / Central",
    meltdown_rvr: 700,
    clear_rvr: 4500,
    temp_c: 14,
    dewpoint_c: 12,
    fog_lift_ist: null,
    raw_meltdown: "VECC 180030Z 34004KT 0700 BR NSC 14/12 Q1016",
    raw_clear: "VECC 180330Z 34006KT 4500 HZ NSC 19/12 Q1015",
  },
];

export function buildMockAirports(mode: DemoMode): AirportStatus[] {
  const isMeltdown = mode === "delhi_meltdown";
  const source: AirportStatus["source"] = mode === "live" ? "LIVE_NOAA" : "REPLAY_ARCHIVE";

  return BASE_11_AIRPORTS.map((a) => {
    // In offline fallback for "live", fall back to clear_morning baseline unless API is connected.
    const rvr = isMeltdown ? a.meltdown_rvr : a.clear_rvr;
    return {
      icao: a.icao,
      city: a.city,
      region: a.region,
      raw_metar: isMeltdown ? a.raw_meltdown : a.raw_clear,
      rvr_m: rvr,
      visibility_m: rvr,
      lvp_active: rvr < 550,
      temp_c: a.temp_c,
      dewpoint_c: a.dewpoint_c,
      fog_lift_ist: isMeltdown ? a.fog_lift_ist : null,
      metar_age_min: isMeltdown ? 12 : 8,
      source: mode === "live" ? "REPLAY_ARCHIVE" : source,
    };
  });
}

export function buildMockCascade(flight: string, mode: DemoMode): CascadeResponse {
  if (flight === "6E-214" && mode === "delhi_meltdown") {
    return {
      ...(SAMPLE_CASCADE_FIXTURE),
      data_source_label: "REPLAY_ARCHIVE; tail rotation PUBLISHED_ROTATION_MODEL",
    };
  }

  const observed = OBSERVED_ROTATIONS.get(flight);
  if (observed && mode === "delhi_meltdown") {
    return {
      ...(observed as unknown as CascadeResponse),
      alternatives: SAMPLE_CASCADE_FIXTURE.alternatives,
      data_source_label: "REPLAY_ARCHIVE; tail rotation ADSB_LOL_ARCHIVE_RECONSTRUCTION",
    };
  }

  const airports = buildMockAirports(mode);
  const byIcao = new Map(airports.map((a) => [a.icao, a]));
  const option = CURATED_FLIGHTS.find((f) => f.flight === flight) ?? CURATED_FLIGHTS[0];

  let runningDelay = 0;
  const hops = option.hops.map((h, idx) => {
    const snap = byIcao.get(h.airport) ?? airports[0];
    const localQueue = snap.lvp_active ? (snap.rvr_m < 175 ? 155 : 120) : 0;
    const absorbed = idx > 0 ? Math.min(runningDelay, h.slack_min) : 0;
    runningDelay = Math.max(0, runningDelay - absorbed) + localQueue;
    return {
      hop: idx + 1,
      airport: h.airport,
      city: h.city,
      scheduled_ist: h.scheduled_ist,
      rvr_m: snap.rvr_m,
      lvp_active: snap.lvp_active,
      runway_rate_per_hr: snap.lvp_active ? 15 : 40,
      queue_backlog_min: localQueue,
      turnaround_slack_absorbed_min: absorbed,
      propagated_delay_min: runningDelay,
      metar_age_min: snap.metar_age_min,
    };
  });

  const firstFogHop = hops.find((h) => h.lvp_active);
  const firstFogSnap = firstFogHop ? byIcao.get(firstFogHop.airport) : undefined;
  const hasDelay = runningDelay >= 90;

  return {
    flight: option.flight,
    route: option.route,
    tail_reg: option.tail_reg,
    mode,
    provenance: {
      weather: "REPLAY_ARCHIVE",
      rotation: observed ? "ADSB_LOL_ARCHIVE_RECONSTRUCTION" : "PUBLISHED_ROTATION_MODEL",
    },
    ...(observed
      ? {
          observed_callsigns: observed.observed_callsigns,
          leg_callsigns: observed.leg_callsigns,
          observed_not_scheduled: true,
        }
      : {}),
    airline_board_status: "ON_TIME",
    cleartail_status: hasDelay ? "CASCADE_DELAY_LIKELY" : "ON_SCHEDULE",
    projected_delay_min: runningDelay,
    projected_delay_range_min: hasDelay
      ? [Math.max(0, runningDelay - 15), runningDelay + 15]
      : [0, 15],
    recommendation: hasDelay ? "HOLD_AT_HOME" : "PROCEED_NORMAL",
    fog_lift_eta_ist: firstFogSnap?.fog_lift_ist ?? null,
    hops,
    alternatives: (SAMPLE_CASCADE_FIXTURE).alternatives,
    data_source_label: observed
      ? "REPLAY_ARCHIVE; tail rotation ADSB_LOL_ARCHIVE_RECONSTRUCTION"
      : "CONTRACT_FIXTURE_FALLBACK",
  };
}

/**
 * Mirrors all 6 fail-closed rules in policies/cleartail.cedar for offline/mock testing.
 */
export function evaluateLocalCedar(
  choice: GateHoldDecisionPayload["choice"],
  payload: GateHoldDecisionPayload,
  projectedDelayMin: number
): CedarResult {
  if (choice === "keep") {
    return {
      decision: "ALLOW",
      policy_id: "permit-hold-current-booking",
      reason: "Traveler elected to hold existing booking; no rebook or alert side effect.",
      engine: "LOCAL_CEDAR_MIRROR",
    };
  }

  if (choice === "notify_family") {
    if (!payload.family_alert_consent) {
      return {
        decision: "DENY",
        policy_id: "ForbidUnconsentedFamilyAlert",
        reason: "Policy 4: Never alert family pickup contacts without explicit traveler opt-in.",
        engine: "LOCAL_CEDAR_MIRROR",
      };
    }
    if (payload.local_hour_ist < 7 && projectedDelayMin <= 120) {
      return {
        decision: "DENY",
        policy_id: "ForbidQuietHoursAlert",
        reason: "Policy 5: Respect family quiet hours before 07:00 IST unless projected delay exceeds 120 min.",
        engine: "LOCAL_CEDAR_MIRROR",
      };
    }
    return {
      decision: "ALLOW",
      policy_id: "PermitVerifiedActions",
      reason: "Traveler opt-in verified and quiet-hours rule satisfied for pickup contact alert.",
      engine: "LOCAL_CEDAR_MIRROR",
    };
  }

  // choice === "switch" -> recommend_switch
  if (payload.metar_age_min > 90) {
    return {
      decision: "DENY",
      policy_id: "ForbidStaleMetarAdvice",
      reason: "Policy 6: Refuse automated switch advice if upstream METAR age exceeds 90 minutes.",
      engine: "LOCAL_CEDAR_MIRROR",
    };
  }
  if (payload.upstream_min_rvr_m < 550 || payload.touches_lvp_hub) {
    return {
      decision: "DENY",
      policy_id: "ForbidFogTaintedRebook",
      reason: `Policy 1: Alternative ${payload.alternative_flight} touches an LVP fog hub (RVR ${payload.upstream_min_rvr_m}m < 550m).`,
      engine: "LOCAL_CEDAR_MIRROR",
    };
  }
  if (payload.fare_delta_inr > payload.max_budget_inr) {
    return {
      decision: "DENY",
      policy_id: "ForbidOverBudgetSwitch",
      reason: `Policy 2: Fare delta +₹${payload.fare_delta_inr} exceeds traveler budget ceiling ₹${payload.max_budget_inr}.`,
      engine: "LOCAL_CEDAR_MIRROR",
    };
  }
  return {
    decision: "ALLOW",
    policy_id: "PermitVerifiedActions",
    reason: `Fog-isolated origin (RVR ${payload.upstream_min_rvr_m}m) within ₹${payload.max_budget_inr} budget cap.`,
    engine: "LOCAL_CEDAR_MIRROR",
  };
}

export function buildDeterministicCopilotReply(
  query: string,
  lang: CopilotLang,
  cascade: CascadeResponse
): { text: string; verified_numbers: string[]; cedar_badge: "ALLOW" | "DENY" | "INFO" } {
  const hop1 = cascade.hops[0];
  const cleanAlt = cascade.alternatives.find((a) => a.cedar_decision === "ALLOW");
  const blockedAlt = cascade.alternatives.find((a) => a.cedar_decision === "DENY");
  const q = query.toLowerCase();

  const askingSwitch =
    q.includes("switch") || q.includes("rebook") || q.includes("alternative") || q.includes("बदल") || q.includes("दूसरी");

  if (lang === "hi") {
    if (cascade.projected_delay_min < 90) {
      return {
        text: `${cascade.flight} (${cascade.route}) पर अभी कोई बड़ा कोहरा कैस्केड नहीं है। अपस्ट्रीम ${hop1.city} (${hop1.airport}) पर RVR ${hop1.rvr_m}m है और अनुमानित देरी +${cascade.projected_delay_min} मिनट है। आप सामान्य समय पर एयरपोर्ट जा सकते हैं।`,
        verified_numbers: [`${hop1.rvr_m}m`, `+${cascade.projected_delay_min} min`],
        cedar_badge: "INFO",
      };
    }

    const altNote =
      askingSwitch && cleanAlt && blockedAlt
        ? ` Cedar नीति ने ${blockedAlt.flight} को DENY किया (${blockedAlt.upstream_origin} RVR ${blockedAlt.upstream_min_rvr_m}m), और ${cleanAlt.flight} (${cleanAlt.upstream_origin}, RVR ${cleanAlt.upstream_min_rvr_m}m, +₹${cleanAlt.fare_delta_inr}) को ALLOW किया है।`
        : "";

    return {
      text: `अभी एयरपोर्ट बोर्ड पर ${cascade.flight} 'ON TIME' दिख रही है, लेकिन विमान ${cascade.tail_reg} पहले ${hop1.city} (${hop1.airport}) में ${hop1.rvr_m}m कोहरे (LVP) में फंसा है। अनुमानित देरी +${cascade.projected_delay_min} मिनट है (${cascade.recommendation})।${altNote}`,
      verified_numbers: [
        `${hop1.rvr_m}m`,
        `+${cascade.projected_delay_min} min`,
        ...(cleanAlt ? [`₹${cleanAlt.fare_delta_inr}`] : []),
      ],
      cedar_badge: askingSwitch ? "ALLOW" : "INFO",
    };
  }

  if (cascade.projected_delay_min < 90) {
    return {
      text: `${cascade.flight} (${cascade.route}) shows clear upstream conditions: ${hop1.city} (${hop1.airport}) RVR is ${hop1.rvr_m}m with +${cascade.projected_delay_min} min projected delay. Recommendation: ${cascade.recommendation}.`,
      verified_numbers: [`${hop1.rvr_m}m`, `+${cascade.projected_delay_min} min`],
      cedar_badge: "INFO",
    };
  }

  if (askingSwitch && cleanAlt && blockedAlt) {
    return {
      text: `Cedar blocked ${blockedAlt.flight} (DENY: ${blockedAlt.upstream_origin} RVR ${blockedAlt.upstream_min_rvr_m}m < 550m LVP) and approved ${cleanAlt.flight} at ${cleanAlt.departure_ist} IST (ALLOW: ${cleanAlt.upstream_origin} RVR ${cleanAlt.upstream_min_rvr_m}m, fare delta +₹${cleanAlt.fare_delta_inr}).`,
      verified_numbers: [
        `${blockedAlt.upstream_min_rvr_m}m`,
        `${cleanAlt.upstream_min_rvr_m}m`,
        `₹${cleanAlt.fare_delta_inr}`,
      ],
      cedar_badge: "ALLOW",
    };
  }

  return {
    text: `Although the local board says ${cascade.airline_board_status}, aircraft ${cascade.tail_reg} originates in ${hop1.city} (${hop1.airport}) under ${hop1.rvr_m}m CAT-III LVP (${hop1.runway_rate_per_hr ?? 15} arr/hr). Total propagated delay for ${cascade.flight} is +${cascade.projected_delay_min} min (${cascade.recommendation}, fog lift ~${cascade.fog_lift_eta_ist ?? "11:30 IST"}).`,
    verified_numbers: [
      `${hop1.rvr_m}m`,
      `+${cascade.projected_delay_min} min`,
      `${hop1.runway_rate_per_hr ?? 15} arr/hr`,
    ],
    cedar_badge: "INFO",
  };
}

export const MOCK_AUDIT_SUMMARY: AuditSummaryResponse = {
  records: [
    {
      audit_id: "AUDIT#gh-demo01",
      action: "recommend_switch",
      resource: "6E-519",
      decision: "DENY",
      policy_id: "ForbidFogTaintedRebook",
      reason: "Incoming aircraft originates from VILK (Lucknow) under RVR 175m LVP.",
      created_at: "2026-12-17T03:42:10Z",
    },
    {
      audit_id: "AUDIT#gh-demo02",
      action: "recommend_switch",
      resource: "QP-1402",
      decision: "ALLOW",
      policy_id: "PermitVerifiedActions",
      reason: "Coastal Mumbai origin (RVR 6000m) with zero North-India fog hops; within fare cap.",
      created_at: "2026-12-17T03:42:45Z",
    },
    {
      audit_id: "AUDIT#gh-demo03",
      action: "notify_pickup_contact",
      resource: "6E-214",
      decision: "DENY",
      policy_id: "ForbidQuietHoursAlert",
      reason: "Local hour 06:00 IST < 07:00 quiet hours with delay <= 120m.",
      created_at: "2026-12-17T00:30:12Z",
    },
  ],
  metrics: {
    workflow_p50_ms: 142,
    workflow_p95_ms: 318,
    cascade_p50_ms: 68,
    cedar_allow_count: 14,
    cedar_deny_count: 9,
    cost_first_voice_inr: 0.2,
    cost_cached_voice_inr: 0.04,
    source: "ESTIMATED_UNIT_MODEL",
  },
};
