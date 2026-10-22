// Shapes of the backend API (docs/API_CONTRACTS.md section 4).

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
  recommended: { poi_id: string; name: string }[];
  itinerary: Itinerary;
}

export interface PoiSummary {
  poi_id: string;
  name: string;
  category: string;
}
