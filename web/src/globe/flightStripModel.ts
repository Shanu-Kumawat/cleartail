import type { CascadeResponse } from "../types/cleartail";

export interface FlightStripModel {
  flight: string;
  route: string;
  tailReg: string;
  delayText: string;
  delayValue: string;
  delayUnit: string;
  rangeText: string;
  recommendationText: string;
  fogLiftText: string;
  assessmentText: string;
  primaryAirport: string;
  queueText: string;
  provenanceText: string;
}

function humanAssessment(source?: string): string {
  if (!source) return "assessment unavailable";
  if (source === "TIME_AWARE_QUEUE_MODEL") return "time-aware queue model";
  return source.toLowerCase().replaceAll("_", " ");
}

export function buildFlightStripModel(cascade: CascadeResponse): FlightStripModel {
  const delayed = cascade.projected_delay_min > 0;
  const primary = cascade.hops[0];
  const hasQueuePhysics =
    primary?.backlog_aircraft !== undefined &&
    primary.effective_capacity_per_hr !== undefined &&
    primary.demand_per_hr !== undefined;

  return {
    flight: cascade.flight,
    route: cascade.route.replaceAll("->", "→"),
    tailReg: cascade.tail_reg,
    delayText: delayed ? `+${cascade.projected_delay_min} min` : "on schedule",
    delayValue: delayed ? `+${cascade.projected_delay_min}` : "on",
    delayUnit: delayed ? "min" : "schedule",
    rangeText: `${cascade.projected_delay_range_min[0]}–${cascade.projected_delay_range_min[1]} min`,
    recommendationText: cascade.recommendation === "HOLD_AT_HOME" ? "hold at home" : "leave normally",
    fogLiftText: cascade.fog_lift_eta_ist ? `fog lift ${cascade.fog_lift_eta_ist}` : "no active fog hold",
    assessmentText: humanAssessment(cascade.assessment_source ?? primary?.assessment_source),
    primaryAirport: primary?.airport ?? "unknown",
    queueText: hasQueuePhysics
      ? `${primary.backlog_aircraft?.toFixed(1)} aircraft · ${Math.round(primary.effective_capacity_per_hr ?? 0)}/hr capacity · ${Math.round(primary.demand_per_hr ?? 0)}/hr demand`
      : `${primary?.rvr_m ?? 0} m upstream visibility`,
    provenanceText: `${cascade.provenance.weather.toLowerCase().replaceAll("_", " ")} · ${cascade.provenance.rotation.toLowerCase().replaceAll("_", " ")}`,
  };
}
