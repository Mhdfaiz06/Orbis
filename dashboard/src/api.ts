import type { PlanRequest, PlanResponse, PoiSummary } from "./types";

export const API_URL: string = (import.meta.env.VITE_API_URL as string | undefined) ?? "http://localhost:8000";

/** A failed call, already worded for the person using the page. */
export class PlannerError extends Error {
  constructor(
    message: string,
    readonly kind: "network" | "input" | "ranking" | "data" | "server",
    readonly detail?: string,
  ) {
    super(message);
  }
}

async function detailOf(response: Response): Promise<string> {
  try {
    const body = await response.json();
    return typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
  } catch {
    return response.statusText;
  }
}

async function call(path: string, init?: RequestInit): Promise<Response> {
  try {
    return await fetch(`${API_URL}${path}`, init);
  } catch {
    throw new PlannerError("Could not reach the planner. Check that the backend is running.", "network");
  }
}

export async function planTrip(request: PlanRequest): Promise<PlanResponse> {
  const response = await call("/api/plan", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(request),
  });

  if (response.ok) {
    return (await response.json()) as PlanResponse;
  }

  const detail = await detailOf(response);

  switch (response.status) {
    case 422:
      throw new PlannerError("The planner could not use these settings.", "input", detail);
    case 502:
      throw new PlannerError(
        "The ranking service did not answer. Try again in a minute.",
        "ranking",
        detail,
      );
    case 503:
      throw new PlannerError("Place data for this destination is missing on the backend.", "data", detail);
    default:
      throw new PlannerError("The planner failed while building the trip.", "server", detail);
  }
}

export async function listPois(region: string): Promise<PoiSummary[]> {
  const response = await call(`/api/pois?region=${encodeURIComponent(region)}`);

  if (!response.ok) {
    throw new PlannerError("Could not load the list of places.", "data", await detailOf(response));
  }

  const rows = (await response.json()) as PoiSummary[];
  return rows.map(({ poi_id, name, category }) => ({ poi_id, name, category }));
}
