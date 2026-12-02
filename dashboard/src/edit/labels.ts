import type { ConditionFlag, FlagSource, RemoveReason } from "@shared/types";

export const REMOVE_REASONS: { key: RemoveReason; label: string }[] = [
  { key: "not_interested", label: "Not interested" },
  { key: "too_far", label: "Too far" },
  { key: "too_expensive", label: "Too expensive" },
  { key: "been_there", label: "Been there" },
  { key: "too_crowded", label: "Too crowded" },
  { key: "other", label: "Other" },
];

const FLAG_LABELS: Record<string, string> = {
  open: "Open",
  indoor: "Indoor",
  quiet: "Usually quiet",
  peak: "Usually busy",
  rain_ok: "Fine in rain",
  closes_soon: "Closes soon",
  rain_risk: "Rain risk",
  fog_risk: "Fog risk",
  off_season: "Off season",
  holiday_crowd: "Holiday crowds",
  queue: "Queue",
  closed: "Closed",
  seasonal_closure: "Seasonal closure",
};

export function flagLabel(flag: { code: string; detail?: string }): string {
  return flag.detail ?? FLAG_LABELS[flag.code] ?? flag.code.replace(/_/g, " ");
}

/** Values that are not verified are shown with an "estimate" tag. */
export function isEstimate(source: FlagSource | undefined): boolean {
  return source === "estimate" || source === "climatology" || source === "mock";
}

export function flagTone(flag: ConditionFlag | { code: string }): "warn" | "plain" {
  return ["peak", "closes_soon", "rain_risk", "fog_risk", "closed", "seasonal_closure", "off_season"].includes(flag.code) ? "warn" : "plain";
}

const SCORE_LABELS: Record<string, string> = {
  interest_match: "Interests",
  category_match: "Category",
  must_visit: "Must visit",
  poi_relevance: "Relevance",
  budget_match: "Budget",
  weather_suitability: "Weather",
};

export function scoreLabel(key: string): string {
  return SCORE_LABELS[key] ?? key.replace(/_/g, " ");
}

const ESTIMATE_LABELS: Record<string, string> = {
  entry_cost: "Entry fee",
  duration: "Stay time",
  opening_hours: "Hours",
};

export function estimateLabel(key: string): string {
  return ESTIMATE_LABELS[key] ?? key.replace(/_/g, " ");
}
