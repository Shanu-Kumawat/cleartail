// ClearTail Fail-Closed AWS Cedar Policies
// Owner: Person 3 (Strands Agent, Cedar & Polly Voice)
// Every proposed agent action MUST pass Cedar before execution and log to DynamoDB.

// Default permit for verified read/proposal actions (narrowed by forbid rules below)
permit (
  principal == Agent::"cleartail-copilot",
  action in [Action::"recommend_switch", Action::"notify_pickup_contact"],
  resource
);

// Policy 1: Never recommend a fog-trapped alternative flight
forbid (
  principal == Agent::"cleartail-copilot",
  action == Action::"recommend_switch",
  resource
) when {
  resource.upstream_min_rvr_m < 550 ||
  resource.touches_lvp_hub == true
};

// Policy 2: Respect traveler fare delta ceiling
forbid (
  principal == Agent::"cleartail-copilot",
  action == Action::"recommend_switch",
  resource
) when {
  resource.fare_delta_inr > context.max_budget_inr
};

// Policy 3: Agent may propose switches, never auto-finalize without human task token
forbid (
  principal == Agent::"cleartail-copilot",
  action == Action::"finalize_rebook",
  resource
) unless {
  context.human_confirmed == true
};

// Policy 4: Never alert family pickup contacts without explicit traveler opt-in
forbid (
  principal == Agent::"cleartail-copilot",
  action == Action::"notify_pickup_contact",
  resource
) when {
  context.family_alert_consent == false
};

// Policy 5: Respect quiet hours (before 07:00 IST) unless delay exceeds 120 min
forbid (
  principal == Agent::"cleartail-copilot",
  action == Action::"notify_pickup_contact",
  resource
) when {
  context.local_hour_ist < 7 &&
  context.projected_delay_min <= 120
};

// Policy 6: Refuse automated switch advice if upstream METAR is stale (>90 min)
forbid (
  principal == Agent::"cleartail-copilot",
  action == Action::"recommend_switch",
  resource
) when {
  context.metar_age_min > 90
};
