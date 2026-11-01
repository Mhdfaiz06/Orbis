// Mock mode (?mock=1, or offered when the backend is unreachable): the real
// 3-day Munnar response saved by the backend tests (docs/examples).
import example from "../../docs/examples/plan_response_munnar_3day.json";
import type { PlanResponse, PoiSummary } from "./types";

export const MOCK_PLAN = example as unknown as PlanResponse;

export const MOCK_POIS: PoiSummary[] = MOCK_PLAN.itinerary.days
  .flatMap((d) => d.visits)
  .map((v) => ({ poi_id: v.poi_id, name: v.name, category: v.category }));

export function mockRequested(): boolean {
  return new URLSearchParams(window.location.search).get("mock") === "1";
}
