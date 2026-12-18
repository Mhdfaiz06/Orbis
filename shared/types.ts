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
  /** Where the first day starts. For a trip today: the traveller's position (hard rule 0); else the default start. */
  start?: { lat: number; lon: number };
  /** Spec 16: optional traveller profile; every field changes the plan. Absent = the old behaviour. */
  profile?: Profile | null;
}

// ---------- spec 16 profile ----------

export interface Members {
  adults: number;
  elders: number;
  children: number;
  infants: number;
}

export type GroupType = "solo" | "couple" | "family" | "friends" | "seniors" | "colleagues";
export type Pace = "fast" | "moderate" | "relaxed";
export type CrowdPolicy = "avoid" | "quiet_times" | "ignore";

export interface TimeWindow {
  start: string;
  end: string;
}

export interface DayWindows {
  date: string;
  /** 1 to 3 windows, sorted, not overlapping */
  windows: TimeWindow[];
}

export interface InterestWeight {
  key: string;
  /** 1..100; 100 = "only this" */
  weight: number;
}

export interface Profile {
  members?: Members | null;
  group_type?: GroupType | null;
  districts?: string[];
  day_windows?: DayWindows[];
  interests?: InterestWeight[];
  pace?: Pace;
  crowd_policy?: CrowdPolicy;
  needs?: { step_free: boolean; pet?: boolean };
}

export type ReasonKind =
  | "must_visit"
  | "interest"
  | "crowd"
  | "weather"
  | "window"
  | "members"
  | "pace"
  | "on_the_way"
  | "budget"
  | "recommended";

export interface VisitReason {
  kind: ReasonKind;
  text: string;
  weight?: number;
}

export interface MixShare {
  key: string;
  label: string;
  stops: number;
  share: number;
  estimated?: boolean;
}

export interface RegionInfo {
  key: string;
  label: string;
  kind: "district" | "area";
  district: string;
  place_count: number;
  categories: Record<string, number>;
  center: [number, number] | null;
  bbox: [number, number, number, number] | null;
  with_hours_share: number;
  data_status: "ready" | "limited" | "none";
}

export interface PaceInfo {
  key: Pace;
  max_stops_per_day: number;
  stay_scale: number;
  buffer_minutes: number;
  avg_stops_per_day: number | null;
  avg_stay_minutes: number | null;
  avg_travel_minutes_per_stop: number | null;
  calibrated: boolean;
}

export interface PaceProfiles {
  paces: PaceInfo[];
  calibrated_at: string | null;
  calibration_window_minutes?: number;
  interests: { key: string; label: string; icon: string; estimated: boolean; available: boolean }[];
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
  /** Past travellers kept visiting this place, so the plan gave it more weight (learning/affinity.py). */
  popular_with_travellers?: boolean;
  // v1 (V1_API_AND_DATA.md section 1). Optional so v0 responses still parse.
  added_by?: "planner" | "user" | "monitor";
  notes?: string | null;
  conditions?: StopConditions | null;
  /** Spec 16: why this stop, from the facts that chose it (most important first, at most 4). */
  reasons?: VisitReason[];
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
  /** Road geometry of this leg and its turn-by-turn steps (OSRM routing only; spec 5). */
  geometry?: { type: "LineString"; coordinates: [number, number][] } | null;
  steps?: NavStep[];
}

/** One turn-by-turn step: OSRM's maneuver plus the instruction text the backend writes (StepOut). */
export interface NavStep {
  type: string;
  modifier?: string | null;
  name: string;
  exit?: number | null;
  distance_m: number;
  duration_s: number;
  location: number[];
  bearing_after?: number | null;
  geometry: { type: "LineString"; coordinates: [number, number][] };
  instruction: string;
}

/** GET /api/alerts (spec 9): a condition that touches the trip (information; a change needs a proposal). */
export type AlertAction = "continue" | "replan" | "reroute" | "wait";

export interface Alert {
  id: string;
  event_id: string;
  kind: "weather" | "closure" | "traffic" | "crowd" | "hazard";
  event_kind: string;
  severity: number;
  title: string;
  detail: string;
  where: { lat: number; lon: number; name: string; radius_m: number };
  starts_in_min: number;
  ends_at: string;
  affects: "vehicle" | "route" | "stop";
  stop_ids: string[];
  actions: AlertAction[];
  /** A pending proposal for the same trip (the reroute card shows it). */
  proposal_id: string | null;
}

/** POST /api/reroute: a road route from the traveller to one stop of the trip. */
export interface RerouteRequest {
  itinerary_id: string;
  from: { lat: number; lon: number };
  to_stop_id: string;
}

export interface RerouteResult {
  to_stop_id: string;
  name: string;
  geometry: { type: "LineString"; coordinates: [number, number][] };
  distance_m: number;
  duration_s: number;
  steps: NavStep[];
  source: string;
  warning?: string | null;
  /** Every road found passes through an active closure (spec 9). */
  no_alternative?: boolean;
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
  /** Spec 16: the traveller's availability windows that day. */
  windows?: TimeWindow[];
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
  /** Spec 16: the profile the plan was made with, and the real split of stops per interest. */
  profile?: (Profile & { derived?: boolean }) | null;
  mix?: MixShare[];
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
  | "optimise_day"
  | "replan_from_here"
  | "set_stay"
  | "set_arrival";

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
  /** set_arrival: the new arrival "HH:MM" */
  arrival?: string;
  locked?: boolean;
  note?: string;
  status?: VisitStatus;
  /** replan_from_here: the traveller's position (GPS in Live, the simulator traveller in Simulation). */
  start?: { lat: number; lon: number; name?: string };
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
  /** set_arrival: the nearest time that works */
  suggested_arrival?: string | null;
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

// ---------- v2 runtime (docs/API_V2.md sections 2-7). Added only; nothing above changes. ----------

export type FeatureName =
  | "mode" | "sim" | "live" | "reminders" | "push" | "checkup" | "nl_parse" | "results" | "split"
  | "traffic_google" | "groups" | "agent" | "events" | "learning" | "discover" | "place_search" | "places" | "navigation" | "alerts";

/** GET /api/capabilities (section 2). */
export interface Capabilities {
  version: number;
  features: Record<FeatureName, boolean>;
}

/** GET/POST /api/mode (section 3). */
export interface ModeState {
  mode: "live" | "sim";
  /** Virtual time in Simulation, real local time in Live; null when the simulator cannot be reached. */
  clock: string | null;
  weather: "live" | "mock";
  traffic: "osrm" | "google" | "sim" | "learned" | "tomtom";
  ai: "gemini" | "offline";
  ai_wanted: "gemini" | "offline";
  gps: "device" | "simulator";
  modes?: ("live" | "sim")[];
  /** The backend's own simulator address (may be internal). */
  sim_url?: string;
  /** The simulator address the browser calls (SIM_PUBLIC_URL, default sim_url). */
  sim_public_url?: string;
  /** null in Live (not checked). */
  sim_reachable?: boolean | null;
  /** Set when the switch happened but something needs attention (simulator unreachable). */
  warning?: string;
  /** The live traffic provider is over its daily cap (or failing): travel times are the planned ones. */
  traffic_provider_degraded?: boolean;
}

export interface ModeRequest {
  mode: "live" | "sim";
  ai?: "gemini" | "offline";
}

/** GET /api/monitor/status: is the monitor loop running and when did it last check. */
export interface MonitorStatus {
  running: boolean;
  autorun: boolean;
  interval_s: number;
  mode: "live" | "sim";
  last_tick_at: string | null;
  seconds_since_last_tick: number | null;
  last_checked_now: string | null;
  last_trigger: string | null;
  last_error: string | null;
  itineraries_checked: number;
  proposals_created: number;
  ticks: number;
  [extra: string]: unknown;
}

/** POST /api/reminders/dispatch answer (section 6). */
export interface DispatchResult {
  now: string;
  count: number;
  reminders: { kind: string; key: string; day: number; poi_id: string | null; name: string; at: string; message: string; itinerary_id: string; version: number; [extra: string]: unknown }[];
}

/** POST /api/itineraries/{id}/position body (section 5). */
export interface PositionReport {
  lat: number;
  lon: number;
  ts?: string;
  speed_kmh?: number;
}

export type LiveStatus =
  | "before_start" | "travelling" | "at_stop" | "between_days" | "between_stops" | "finished" | "off_route";

/** POST .../position and GET .../live (section 5). */
export interface LiveState {
  itinerary_id: string;
  day: number;
  status: LiveStatus;
  current_poi_id: string | null;
  next_poi_id: string | null;
  minutes_behind: number;
  eta_next: string | null;
  pending_proposal_id: string | null;
}

/** GET /api/itineraries/{id}/checkup items (section 6). */
export interface CheckupItem {
  id: string;
  severity: "info" | "warn";
  text: string;
  day: number | null;
}

/** GET /api/notifications items (section 6). */
export interface AppNotification {
  id: number;
  at: string;
  kind: string;
  title: string;
  body: string;
  severity: "info" | "warn";
  poi_id: string | null;
  sim: number;
}

/** GET /api/push/key (section 6). */
export interface PushKey {
  key: string;
}

/** POST /api/push/subscribe body: the browser's PushSubscription JSON (section 6). */
export interface PushSubscriptionBody {
  endpoint: string;
  expirationTime?: number | null;
  keys: { p256dh: string; auth: string };
}

export interface OkResult {
  ok: boolean;
}

/** POST /api/nl/parse (section 7): only the Preferences fields it found. */
export interface NlParseResult {
  preferences: Partial<Preferences>;
  missing: (keyof Preferences)[];
  assumptions: string[];
  source: "rules" | "llm";
}

/** GET /api/results (section 7): named sections of metric -> number or short text; extra top-level fields allowed. */
export type ResultsSection = Record<string, number | string>;
export interface Results {
  generated_at?: string;
  [section: string]: ResultsSection | string | number | boolean | undefined;
}

/** POST /api/itineraries/{id}/delay body (existing v1 endpoint, docs/API_V2.md section 8). */
export interface DelayReport {
  day: number;
  minutes: number;
  from_time: string;
}

/** POST /api/itineraries/{id}/delay answer: a proposal to review, or nothing to change. */
export interface DelayResult {
  status: "proposal" | "applied" | "unchanged";
  proposal: Proposal | null;
  version?: number | null;
  warnings: string[];
}

/** GET /api/health (existing endpoint). Only `status` is guaranteed; v1 servers add the fields below. */
export interface Health {
  status: string;
  recommender_mode?: string;
  weather_mode?: string;
  itinerary_store?: string;
  itinerary_store_warning?: string | null;
}

/** Structured season/hazard badge returned by GET /api/discover (Task Guide 4 v3, section 5). */
export interface DiscoverBadge {
  kind: string;
  text: string;
  level: "ok" | "warn" | "danger";
}

/** GET /api/discover (Task Guide 4 v3, section 5): ranked, diversified place suggestions with grounded reasons. */
export interface DiscoverItem {
  poi?: {
    poi_id: string;
    name: string;
    category: string;
    lat: number;
    lon: number;
  };
  poi_id: string;
  name: string;
  category: string;
  score?: number;
  reasons: string[];
  badges: DiscoverBadge[];
  source?: "trending" | "internet" | "similar";
  in_trip?: boolean;
  hidden_gem: boolean;
  /** The day it fits best, when known. */
  day: number | null;
}

/** GET /api/learning/summary (Lakshmi, events and learning). */
export interface LearningSummary {
  trips: number;
  events: number;
  simulated_share: number;
  /** the last run's record ({ ran_at, took_ms, ... }); older servers sent its time as a string */
  last_run: string | { ran_at: string; [key: string]: unknown } | null;
}

/** One field's origin in a curated place (docs/API_V2.md section 7b). */
export interface Provenance {
  source: string;
  fetched_at: string | null;
  confidence: "source" | "rule" | "llm" | "verified" | string;
  /** Spec 11: Google data past its freshness TTL ("may be out of date"); never silently treated as fresh. */
  stale?: boolean;
  expires_at?: string | null;
}

/** Spec 11: the "Refresh details" button. */
export interface PlaceRefreshState {
  state: "ready" | "rate_limited" | "paused" | "no_key";
  reason: string | null;
  retry_in_min: number | null;
}

/** GET /api/places/budget (spec 11): Google lookups this month per tier. */
export interface PlacesBudget {
  month: string;
  days_left: number;
  paused: boolean;
  reason: string | null;
  tiers: { tier: "high" | "mid" | "low"; label: string; used: number; cap: number; free_quota: number; today: number; day_cap: number }[];
}

export interface OpeningPeriod {
  day: "sun" | "mon" | "tue" | "wed" | "thu" | "fri" | "sat";
  open: string;
  close: string;
}

/** A place after the six-stage conflation. Unknown fields are null. */
export interface CuratedPlace {
  id: string;
  name: string | null;
  lat: number | null;
  lon: number | null;
  names_alt: string[];
  address: { line: string; parts: Record<string, string> } | null;
  category: string | null;
  subcategory: string | null;
  phone: string | null;
  website: string | null;
  opening_hours: { periods: OpeningPeriod[]; open_now: boolean | null; special_days: string[]; text: string[] } | null;
  entry_fee: { amount: number | null; currency: string | null; per: string | null; notes: string | null; source: string } | null;
  booking: { url: string; required: boolean | null; source: string } | null;
  rating: number | null;
  rating_count: number | null;
  price_level: string | null;
  status: string | null;
  maps_url: string | null;
  tags: string[];
  safety: string | null;
  accessibility: string | null;
  monsoon_risk: string | null;
  source_ids: Record<string, string>;
  provenance: Record<string, Provenance>;
  conflicts: { field: string; chosen: unknown; chosen_source: string; other: unknown; other_source: string }[];
  match_log: Record<string, unknown>[];
  requires_verification: boolean;
  verification_reasons: string[];
  completeness: number;
  fetched_at: string | null;
}

/** GET /api/places/{poi_id} */
export interface PlaceDetails {
  place: CuratedPlace;
  stale: boolean;
  enrichment: "done" | "pending" | "base_only" | "cap_reached" | string;
  cache: "hit" | "miss" | "stale" | "none" | string;
  fetched_at: string | null;
  expires_at: string | null;
  /** Spec 11 (newer servers): Refresh button state, the month's budget, "Google Maps" when Google data shows. */
  refresh?: PlaceRefreshState;
  budget?: PlacesBudget;
  attribution?: string | null;
  /** POST /api/places/{id}/refresh: why no lookup was made (rate_limited, budget_paused, no_key, no_match, ...). */
  refused?: string | null;
}

/** GET /api/places/review items */
export interface PlaceReviewItem extends PlaceDetails {
  poi_id: string;
  raw: { source: string; payload: unknown; fetched_at: string }[];
  reviews: { action: string; fields: Record<string, unknown>; note: string; at: string }[];
}

/** GET /api/places/search?q=&lat=&lon= */
export interface PlaceSearchItem {
  google_place_id: string | null;
  poi_key?: string;
  name: string;
  lat: number | null;
  lon: number | null;
  rating: number | null;
  rating_count: number | null;
  types: string[];
}

export interface PlaceSearchResponse {
  results: PlaceSearchItem[];
  source: "google" | "local" | string;
}

/** POST /api/places/import */
export interface ImportedPlace {
  poi_key: string;
  poi_id?: string;
  region: string;
  name: string;
  category: string;
  latitude: number;
  longitude: number;
  google_place_id?: string | null;
  osm_id?: string | null;
  wikidata_id?: string | null;
  sources?: string[];
  opening_hours?: unknown;
  visit_duration_minutes?: number;
  entry_cost?: number;
  season_note?: string | null;
  confidence: "provisional" | "curated" | string;
}

export interface PlaceImportResponse {
  poi: ImportedPlace;
  confidence: "provisional" | "curated" | string;
  defaulted: string[];
}

/** GET /api/places/{poi_key}/insights — missing fields are omitted, never zero. */
export interface PlaceInsights {
  rating?: number;
  rating_count?: number;
  source?: string;
  fetched_at?: string;
  season?: { month: number; demand_index: number }[];
  hazard?: { month: number; level: "low" | "medium" | "high" | string }[];
  trend?: "rising" | "steady" | "falling" | string;
  peak_hours?: { weekday: number; hour: number; level: "low" | "medium" | "high" | string }[];
  learned_visits?: number;
}
