// ClearTail Fail-Closed AWS Cedar Policies
// Owner: Person 3 (Strands Agent, Cedar & Polly Voice)
//
// All six fail-closed guardrails plus narrowly scoped permits.
// There is deliberately NO blanket permit: any action without a matching
// permit below is denied by Cedar's default-deny semantics.
//
// Principals:
//   Agent::"cleartail-copilot"  - the Strands co-pilot (recommend/explain/notify only)
//   Workflow::"gatehold"        - server-side GateHold workflow (verified human confirmation)

// ============================================================================
// NARROW PERMITS
// ============================================================================

// Read-only flight-fact retrieval. No side effects.
@id("permit-view-flight-facts")
permit (
  principal == Agent::"cleartail-copilot",
  action == Action::"view_flight_facts",
  resource
);

// Recommendation only, never booking/cancellation/finalization.
// Requires every switch safety fact to be present, in range, and safe so a
// missing or malformed attribute can never fall through to ALLOW.
@id("permit-clean-rebook")
permit (
  principal == Agent::"cleartail-copilot",
  action == Action::"recommend_switch",
  resource
) when {
  context has upstream_min_rvr_m &&
  context has touches_lvp_hub &&
  context has fare_delta_inr &&
  context has max_budget_inr &&
  context has metar_age_min &&
  context.upstream_min_rvr_m >= 0 &&
  context.upstream_min_rvr_m >= 550 &&
  context.touches_lvp_hub == false &&
  context.fare_delta_inr >= 0 &&
  context.max_budget_inr >= 0 &&
  context.fare_delta_inr <= context.max_budget_inr &&
  context.metar_age_min >= 0 &&
  context.metar_age_min <= 90
};

// Family/pickup notification only with explicit consent and outside the
// protected quiet-hours window (before 07:00 with delay <= 120 min).
@id("permit-consented-notify")
permit (
  principal == Agent::"cleartail-copilot",
  action == Action::"notify_pickup_contact",
  resource
) when {
  context has family_alert_consent &&
  context has local_hour_ist &&
  context has projected_delay_min &&
  context.family_alert_consent == true &&
  context.local_hour_ist >= 0 &&
  context.local_hour_ist <= 23 &&
  context.projected_delay_min >= 0 &&
  (context.local_hour_ist >= 7 || context.projected_delay_min > 120)
};

// Finalization is reserved for the server-side GateHold workflow and only
// after server-verified human confirmation. The AI agent has no permit here.
@id("permit-verified-finalize")
permit (
  principal == Workflow::"gatehold",
  action == Action::"finalize_rebook",
  resource
) when {
  context has human_confirmation_verified &&
  context.human_confirmation_verified == true
};

// ============================================================================
// SIX FAIL-CLOSED GUARDRAIL FORBIDS
// ============================================================================

// Policy 1: Never recommend a fog-trapped alternative flight.
// RVR below 550m indicates active low-visibility procedures; touching an LVP
// hub is independently disqualifying regardless of the minimum RVR.
@id("forbid-fog-tainted-rebook")
forbid (
  principal == Agent::"cleartail-copilot",
  action == Action::"recommend_switch",
  resource
) when {
  context has upstream_min_rvr_m &&
  context has touches_lvp_hub &&
  (context.upstream_min_rvr_m < 550 || context.touches_lvp_hub == true)
};

// Policy 2: Respect the traveler's fare delta ceiling.
@id("forbid-over-budget-switch")
forbid (
  principal == Agent::"cleartail-copilot",
  action == Action::"recommend_switch",
  resource
) when {
  context has fare_delta_inr &&
  context has max_budget_inr &&
  context.fare_delta_inr > context.max_budget_inr
};

// Policy 3: The agent must never finalize/cancel/rebook. A finalization is
// allowed only for the GateHold workflow with server-verified human
// confirmation. Client-supplied booleans are never trusted by the adapter.
@id("require-human-confirm-rebook")
forbid (
  principal,
  action == Action::"finalize_rebook",
  resource
) when {
  principal == Agent::"cleartail-copilot" ||
  !(context has human_confirmation_verified &&
    context.human_confirmation_verified == true)
};

// Policy 4: Never alert family/pickup contacts without explicit consent.
// Negated check fails closed when consent is false or absent.
@id("forbid-unconsented-family-alert")
forbid (
  principal == Agent::"cleartail-copilot",
  action == Action::"notify_pickup_contact",
  resource
) when {
  !(context has family_alert_consent &&
    context.family_alert_consent == true)
};

// Policy 5: Respect quiet hours (before 07:00 IST) unless projected delay
// exceeds 120 minutes (the documented exception).
@id("forbid-quiet-hours-alert")
forbid (
  principal == Agent::"cleartail-copilot",
  action == Action::"notify_pickup_contact",
  resource
) when {
  context has local_hour_ist &&
  context has projected_delay_min &&
  context.local_hour_ist < 7 &&
  context.projected_delay_min <= 120
};

// Policy 6: Refuse automated switch advice when METAR is stale (> 90 min).
@id("forbid-stale-metar-advice")
forbid (
  principal == Agent::"cleartail-copilot",
  action == Action::"recommend_switch",
  resource
) when {
  context has metar_age_min &&
  context.metar_age_min > 90
};
