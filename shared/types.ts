// Shapes of the backend API (docs/API_CONTRACTS.md section 4; v1 editing: docs/v1/V1_API_AND_DATA.md section 2).

export interface Preferences {
  destination: string;
  start_date: string;
  number_of_days: number;
  budget: number;
  currency: string;
  daily_start_time: string;
  daily_end_time: string;
  travel_mode: string;
  interests: string[];
  preferred_categories: string[];
  must_visit: string[];
  group_size: number;
  accessibility_required: boolean;
  weather_condition: string;
}

export interface PlanRequest {
  preferences: Preferences;
  region: string;
  include_lunch: boolean;
}

export interface Visit {
  poi_id: string;
  name: string;
  category: string;
  lat: number;
  lon: number;
  arrival: string;
  departure: string;
  stay_minutes: number;
  travel_minutes: number;
  travel_km: number;
  waiting_minutes: number;
  entry_cost: number;
  entry_cost_known: boolean;
  indoor: boolean;
  outdoor: boolean;
  mandatory: boolean;
  locked: boolean;
  status: string;
  recommendation_score: number;
  reason: string;
  // v1 (V1_API_AND_DATA.md section 1). Optional so v0 responses still parse.
  added_by?: "planner" | "user" | "monitor";
  notes?: string | null;
  conditions?: StopConditions | null;
}

export type FlagSource = "curated" | "estimate" | "forecast" | "mock" | "climatology" | "osm" | "manual";

export interface ConditionFlag {
  code: string;
  level?: "low" | "medium" | "high";
  detail?: string;
  source: FlagSource;
}

/** Per-stop conditions (section 2.5 `stops[]`), attached to a visit when the backend sends it. */
export interface StopConditions {
  status: "open" | "closes_soon" | "closed" | "seasonal_closure";
  opens: string | null;
  closes: string | null;
  fit?: number;
  flags: ConditionFlag[];
  queue_minutes?: number;
  /** Source of the opening hours; not in the contract yet (assumed). */
  hours_source?: FlagSource;
}

export interface Totals {
  cost: number;
  distance_km: number;
  travel_minutes: number;
  unknown_cost_visits: number;
}

export interface Leg {
  from_poi_id: string;
  to_poi_id: string;
  minutes: number;
  km: number;
}

export type RouteSource = "osrm" | "cache" | "haversine" | "haversine_fallback" | "straight_line";

export interface DayRoute {
  geometry: { type: "LineString"; coordinates: [number, number][] };
  legs: Leg[];
  source: RouteSource;
}

export interface Break {
  type: "lunch";
  start: string;
  end: string;
}

export interface Day {
  day: number;
  date: string;
  visits: Visit[];
  totals: Totals;
  route: DayRoute | null;
  breaks: Break[];
}

export interface Itinerary {
  itinerary_id: string;
  region: string;
  version: number;
  parent_version?: number | null;
  head_version?: number;
  trip_code?: string | null;
  days: Day[];
  totals: Totals;
  budget: number;
  score: number;
  feasible: boolean;
  violations: string[];
  warnings: string[];
  routing: { source: RouteSource; warning: string | null } | null;
  start: { poi_id: string; lat: number; lon: number } | null;
}

export interface PlanResponse {
  trace_id: string;
  recommender_mode: "live" | "canned" | "canned_fallback";
  cache_hit: boolean;
  candidates: number;
  shortlisted: number;
  rain_reserve: string[];
  recommended: Recommendation[];
  itinerary: Itinerary;
}

export interface Recommendation {
  poi_id: string;
  name: string;
  recommendation_score?: number;
  score_breakdown?: Record<string, number>;
  reason?: string;
  mandatory?: boolean;
}

export interface PoiSummary {
  poi_id: string;
  name: string;
  category: string;
  lat?: number;
  lon?: number;
}

// ---------- v1 editing (V1_API_AND_DATA.md section 2) ----------

export type RemoveReason = "not_interested" | "too_far" | "too_expensive" | "been_there" | "too_crowded" | "other";

export type EditOpName =
  | "remove_stop"
  | "insert_stop"
  | "move_stop"
  | "reorder_day"
  | "set_duration"
  | "set_lock"
  | "set_note"
  | "mark_status"
  | "optimise_day";

export type VisitStatus = "planned" | "completed" | "skipped";

/** Only the fields an op needs are sent. */
export interface EditOp {
  op: EditOpName;
  day?: number;
  poi_id?: string;
  reason?: RemoveReason;
  suggest?: number;
  position?: "best" | "index";
  index?: number;
  to_day?: number;
  to_index?: number;
  order?: string[];
  minutes?: number;
  locked?: boolean;
  note?: string;
  status?: VisitStatus;
}

export interface EditRequest extends EditOp {
  base_version: number;
  commit: boolean;
}

export interface Change {
  action: "removed" | "added" | "moved" | "retimed" | "resized" | "locked" | "status" | "noted";
  day: number;
  poi_id: string;
  name: string;
  from?: string | null;
  to?: string | null;
  detail?: string;
}

export interface Delta {
  travel_minutes: number;
  travel_km?: number;
  cost: number;
  score?: number;
  visits: number;
}

export interface Violation {
  code: string;
  poi_id: string | null;
  day: number | null;
  minutes_over: number | null;
  message: string;
  fixes: string[];
}

export interface Slot {
  day: number;
  index: number;
  arrival: string;
  departure: string;
  extra_minutes: number;
  extra_km: number;
  extra_cost: number;
}

export interface Suggestion {
  poi_id: string;
  name: string;
  category: string;
  subcategory: string | null;
  lat: number;
  lon: number;
  source: "recommender" | "shortlist" | "region";
  rank_score: number;
  slot: Slot;
  flags: { code: string; source: FlagSource }[];
  reason: string;
  estimates: string[];
  /** Opening hours of the place on the slot's date. Not in the contract yet (assumed); the card hides them when absent. */
  opens?: string | null;
  closes?: string | null;
}

export interface EditResponse {
  status: "applied" | "preview" | "infeasible";
  version: number;
  itinerary: Itinerary;
  changes: Change[];
  delta: Delta;
  violations: Violation[];
  warnings: string[];
  suggestions: Suggestion[];
  trace_id?: string;
}

export type VersionSource = "plan" | "user_edit" | "monitor" | "undo" | "restore";

export interface VersionInfo {
  version: number;
  parent_version: number | null;
  created_at: string;
  source: VersionSource;
  summary: string;
}

export interface HeadInfo {
  version: number;
  updated_at: string;
}

// ---------- v1 conditions and monitor (V1_API_AND_DATA.md sections 2.5 and 3) ----------

/** One hour of weather. Fields are null when the source has no value. */
export interface HourWeather {
  hour: number;
  pop: number | null;
  mm: number | null;
  code: number | null;
  visibility_m: number | null;
  temp_c: number | null;
  wind_kmh: number | null;
}

export interface DayConditions {
  day: number;
  date: string;
  summary: string;
  /** open-meteo | mock | climatology */
  source: string;
  hours: HourWeather[];
}

export interface StopConditionsOut extends StopConditions {
  poi_id: string;
  day: number;
}

/** GET /api/itineraries/{id}/conditions */
export interface ConditionsReport {
  generated_at: string;
  sources: Record<string, string>;
  notes: string[];
  days: DayConditions[];
  stops: StopConditionsOut[];
}

export type ImpactKind = "rain" | "fog" | "closure" | "delay" | "peak";

export interface Impact {
  poi_id: string;
  day: number;
  kind: ImpactKind;
  detail: string;
}

export type ProposalStatus = "pending" | "accepted" | "declined" | "expired" | "superseded";

export interface Proposal {
  id: string;
  itinerary_id: string;
  base_version: number;
  status: ProposalStatus;
  source: "monitor_rain" | "monitor_fog" | "monitor_closure" | "user_delay" | "monitor_peak";
  severity: "low" | "medium" | "high";
  created_at: string | null;
  expires_at: string | null;
  signature: string;
  reason: string;
  impacts: Impact[];
  changes: Change[];
  delta: Delta;
  preview_itinerary: Itinerary;
  explanation: string;
  explanation_source: "deterministic" | "llm";
}
