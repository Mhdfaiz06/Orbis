// Fixture data for mock mode (?mock=1). Coordinates, categories and stay times are copied from
// data/munnar_pois.json; opening hours, fees and crowd notes are made-up placeholders for the
// offline demo and are all tagged "estimate" in the UI.
import type { ConditionFlag } from "@shared/types";

export interface MockPoi {
  poi_id: string;
  name: string;
  category: string;
  subcategory?: string | null;
  lat: number;
  lon: number;
  stay: number;
  entry_cost: number;
  entry_cost_known: boolean;
  indoor: boolean;
  opens: string;
  closes: string;
  /** Normalised recommender score (0..1) used to rank suggestions. */
  rank: number;
  source: "recommender" | "shortlist" | "region";
  flags: ConditionFlag[];
}

const busy = (detail: string): ConditionFlag => ({ code: "peak", level: "high", detail, source: "estimate" });
const quiet = (detail = "Usually quiet on weekdays"): ConditionFlag => ({ code: "quiet", level: "low", detail, source: "estimate" });

/** Places that are not in the example plan: the suggestion and search pool. */
export const CANDIDATES: MockPoi[] = [
  { poi_id: "munnar_036", name: "Echo point", category: "nature", lat: 10.120752, lon: 77.151739, stay: 45, entry_cost: 20, entry_cost_known: false, indoor: false, opens: "08:00", closes: "18:00", rank: 0.78, source: "recommender", flags: [quiet()] },
  { poi_id: "munnar_067", name: "Kundala Dam", category: "viewpoint", lat: 10.143553, lon: 77.198678, stay: 30, entry_cost: 0, entry_cost_known: true, indoor: false, opens: "08:00", closes: "17:30", rank: 0.8, source: "recommender", flags: [quiet()] },
  { poi_id: "munnar_006", name: "Anamudi", category: "nature", lat: 10.170023, lon: 77.061667, stay: 90, entry_cost: 0, entry_cost_known: false, indoor: false, opens: "07:30", closes: "16:00", rank: 0.74, source: "recommender", flags: [{ code: "fog_risk", level: "medium", detail: "Often misty before 10:00", source: "estimate" }] },
  { poi_id: "munnar_039", name: "Eravikulam National Park", category: "wildlife", lat: 10.196012, lon: 77.00431, stay: 150, entry_cost: 200, entry_cost_known: false, indoor: false, opens: "07:30", closes: "16:00", rank: 0.76, source: "recommender", flags: [busy("Usually busy 10–14 (estimate)")] },
  { poi_id: "munnar_082", name: "Meesapulimala", category: "nature", lat: 10.087559, lon: 77.204433, stay: 90, entry_cost: 0, entry_cost_known: false, indoor: false, opens: "07:00", closes: "16:00", rank: 0.72, source: "recommender", flags: [] },
  { poi_id: "munnar_090", name: "Munnar Daily Vegetable Market", category: "shopping", lat: 10.088054, lon: 77.060597, stay: 45, entry_cost: 0, entry_cost_known: true, indoor: true, opens: "06:00", closes: "20:00", rank: 0.55, source: "shortlist", flags: [{ code: "rain_ok", source: "estimate" }] },
  { poi_id: "munnar_017", name: "C.S.I Christ Church", category: "religious", subcategory: "church", lat: 10.08092, lon: 77.061561, stay: 30, entry_cost: 0, entry_cost_known: true, indoor: true, opens: "08:00", closes: "17:00", rank: 0.5, source: "shortlist", flags: [quiet(), { code: "rain_ok", source: "estimate" }] },
  { poi_id: "munnar_089", name: "Munnar Botanical Garden", category: "leisure", lat: 10.08364, lon: 77.07185, stay: 45, entry_cost: 30, entry_cost_known: false, indoor: false, opens: "09:00", closes: "18:00", rank: 0.6, source: "shortlist", flags: [] },
  { poi_id: "munnar_043", name: "Floriculture Centre", category: "leisure", lat: 10.085739, lon: 77.075868, stay: 45, entry_cost: 50, entry_cost_known: false, indoor: false, opens: "09:00", closes: "17:00", rank: 0.52, source: "shortlist", flags: [quiet()] },
  { poi_id: "munnar_051", name: "Hydel Park", category: "leisure", lat: 10.069622, lon: 77.06551, stay: 45, entry_cost: 30, entry_cost_known: false, indoor: false, opens: "09:00", closes: "18:00", rank: 0.45, source: "region", flags: [] },
  { poi_id: "munnar_016", name: "Bio Diversity Park", category: "leisure", lat: 10.141742, lon: 77.133951, stay: 45, entry_cost: 0, entry_cost_known: false, indoor: false, opens: "09:00", closes: "17:00", rank: 0.42, source: "region", flags: [quiet()] },
  { poi_id: "munnar_019", name: "Carmelagiri Elephant Park", category: "leisure", lat: 10.095, lon: 77.099167, stay: 60, entry_cost: 500, entry_cost_known: false, indoor: false, opens: "08:00", closes: "17:30", rank: 0.4, source: "region", flags: [busy("Usually busy 11–15 (estimate)")] },
  // Closes at noon: adding it late in a day is the offline infeasible case for search.
  { poi_id: "munnar_053", name: "Jeep Safari", category: "adventure", lat: 10.02081, lon: 77.034901, stay: 120, entry_cost: 2500, entry_cost_known: false, indoor: false, opens: "05:30", closes: "12:00", rank: 0.35, source: "region", flags: [] },
];

/** Hours and flags for the stops already in the example plan. Unlisted stops: 06:00–18:30. */
export const PLAN_META: Record<string, { opens: string; closes: string; flags: ConditionFlag[] }> = {
  munnar_063: { opens: "09:00", closes: "17:00", flags: [{ code: "rain_ok", source: "estimate" }] },
  // Closes at 16:00: dragging it to the end of day 3 is the offline infeasible drag.
  munnar_072: { opens: "09:00", closes: "16:00", flags: [quiet(), { code: "rain_ok", source: "estimate" }] },
  munnar_081: { opens: "09:00", closes: "17:00", flags: [busy("Usually busy 10–16 on weekends (estimate)")] },
  munnar_018: { opens: "08:30", closes: "18:00", flags: [] },
  munnar_002: { opens: "06:00", closes: "18:30", flags: [{ code: "fog_risk", level: "medium", detail: "Often misty before 10:00", source: "estimate" }] },
  munnar_108: { opens: "06:00", closes: "18:30", flags: [busy("Usually busy 15–17 (estimate)")] },
  munnar_026: { opens: "06:00", closes: "18:30", flags: [quiet()] },
};
