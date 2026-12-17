// ClearTail Fail-Closed AWS Cedar Policies
// Owner: Person 3 (Strands Agent, Cedar & Polly Voice)
//
// Aligned with the live ClearTail:: entity namespace used by the deployed
// Amazon Verified Permissions store and the GateHold workflow:
//   Principal: ClearTail::Agent::"cleartail-copilot"   (AI copilot)
//              ClearTail::Workflow::"gatehold"         (server-side workflow)
//   Resource:  ClearTail::FlightOption::"<candidate_id>"
//              attributes: upstream_min_rvr_m, touches_lvp_hub, fare_delta_inr
//   Action:    ClearTail::Action::"<action>"
//
// All six fail-closed guardrails plus narrowly scoped permits. There is
// deliberately NO blanket permit: any action without a matching permit below
// is denied by Cedar's default-deny semantics.
//
// Every attribute read is guarded with `has` so the policies remain fail-closed
// even when the live policy store runs with validation mode OFF. The adapter
// still validates all types/ranges and rejects missing or malformed facts.

// ============================================================================
// NARROW PERMITS
// ============================================================================

// Read-only flight-fact retrieval. No side effects.
@id("permit-view-flight-facts")
permit (
  principal == ClearTail::Agent::"cleartail-copilot",
  action == ClearTail::Action::"view_flight_facts",
  resource is ClearTail::FlightOption
);

// Recommendation only, never booking/cancellation/finalization.
// Requires every switch safety fact to be present, in range, and safe so a
// missing or malformed attribute can never fall through to ALLOW.
@id("permit-clean-rebook")
permit (
  principal == ClearTail::Agent::"cleartail-copilot",
  action == ClearTail::Action::"recommend_switch",
  resource is ClearTail::FlightOption
) when {
  resource has upstream_min_rvr_m &&
  resource has touches_lvp_hub &&
  resource has fare_delta_inr &&
  context has max_budget_inr &&
  context has metar_age_min &&
  resource.upstream_min_rvr_m >= 0 &&
  resource.upstream_min_rvr_m >= 550 &&
  resource.touches_lvp_hub == false &&
  resource.fare_delta_inr >= 0 &&
  context.max_budget_inr >= 0 &&
  resource.fare_delta_inr <= context.max_budget_inr &&
  context.metar_age_min >= 0 &&
  context.metar_age_min <= 90
};

// Family/pickup notification only with explicit consent and outside the
// protected quiet-hours window (before 07:00 with delay <= 120 min).
@id("permit-consented-notify")
permit (
  principal == ClearTail::Agent::"cleartail-copilot",
  action == ClearTail::Action::"notify_pickup_contact",
  resource is ClearTail::FlightOption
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
  principal == ClearTail::Workflow::"gatehold",
  action == ClearTail::Action::"finalize_rebook",
  resource is ClearTail::FlightOption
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
  principal == ClearTail::Agent::"cleartail-copilot",
  action == ClearTail::Action::"recommend_switch",
  resource is ClearTail::FlightOption
) when {
  resource has upstream_min_rvr_m &&
  resource has touches_lvp_hub &&
  (resource.upstream_min_rvr_m < 550 || resource.touches_lvp_hub == true)
};

// Policy 2: Respect the traveler's fare delta ceiling.
@id("forbid-over-budget-switch")
forbid (
  principal == ClearTail::Agent::"cleartail-copilot",
  action == ClearTail::Action::"recommend_switch",
  resource is ClearTail::FlightOption
) when {
  resource has fare_delta_inr &&
  context has max_budget_inr &&
  resource.fare_delta_inr > context.max_budget_inr
};

// Policy 3: The agent must never finalize/cancel/rebook. A finalization is
// allowed only for the GateHold workflow with server-verified human
// confirmation. Client-supplied booleans are never trusted by the adapter.
@id("require-human-confirm-rebook")
forbid (
  principal,
  action == ClearTail::Action::"finalize_rebook",
  resource is ClearTail::FlightOption
) when {
  principal == ClearTail::Agent::"cleartail-copilot" ||
  !(context has human_confirmation_verified &&
    context.human_confirmation_verified == true)
};

// Policy 4: Never alert family/pickup contacts without explicit consent.
// Negated check fails closed when consent is false or absent.
@id("forbid-unconsented-family-alert")
forbid (
  principal == ClearTail::Agent::"cleartail-copilot",
  action == ClearTail::Action::"notify_pickup_contact",
  resource is ClearTail::FlightOption
) when {
  !(context has family_alert_consent &&
    context.family_alert_consent == true)
};

// Policy 5: Respect quiet hours (before 07:00 IST) unless projected delay
// exceeds 120 minutes (the documented exception).
@id("forbid-quiet-hours-alert")
forbid (
  principal == ClearTail::Agent::"cleartail-copilot",
  action == ClearTail::Action::"notify_pickup_contact",
  resource is ClearTail::FlightOption
) when {
  context has local_hour_ist &&
  context has projected_delay_min &&
  context.local_hour_ist < 7 &&
  context.projected_delay_min <= 120
};

// Policy 6: Refuse automated switch advice when METAR is stale (> 90 min).
@id("forbid-stale-metar-advice")
forbid (
  principal == ClearTail::Agent::"cleartail-copilot",
  action == ClearTail::Action::"recommend_switch",
  resource is ClearTail::FlightOption
) when {
  context has metar_age_min &&
  context.metar_age_min > 90
};
