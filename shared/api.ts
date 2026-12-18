import type {
  ConditionsReport,
  DelayReport,
  DelayResult,
  EditRequest,
  EditResponse,
  HeadInfo,
  Itinerary,
  PlanRequest,
  PlanResponse,
  PoiSummary,
  Proposal,
  RemoveReason,
  Suggestion,
  VersionInfo,
} from "./types";

import type { WeatherReply } from "./weatherView";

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
    // v1 errors: { error: { code, message, details } }; v0 (FastAPI): { detail }.
    if (body.error?.message) return String(body.error.message);
    return typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
  } catch {
    return response.statusText;
  }
}

async function call(path: string, init?: RequestInit): Promise<Response> {
  try {
    return await fetch(`${API_URL}${path}`, init);
  } catch (e) {
    // A cancelled request (AbortController) is not a network failure: let the caller see the AbortError.
    if ((e as { name?: unknown } | null)?.name === "AbortError") throw e;
    throw new PlannerError("Could not reach the planner. Check that the backend is running.", "network");
  }
}

/** POST /api/plan. Can take up to a minute; pass an AbortSignal to let the person cancel (rejects with AbortError). */
export async function planTrip(request: PlanRequest, signal?: AbortSignal): Promise<PlanResponse> {
  const response = await call("/api/plan", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(request),
    signal,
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

  const rows = (await response.json()) as PoiRow[];
  return rows.map(toSummary);
}

// ---------- v1 editing (docs/v1/V1_API_AND_DATA.md section 2) ----------

/** The plan changed on the server since this page loaded it (HTTP 409). */
export class ConflictError extends Error {
  constructor(readonly headVersion: number | null) {
    super("Someone changed this plan.");
  }
}

/** Everything the edit UI needs from the backend. `httpBackend` calls the API; `mock.ts` answers offline. */
export interface EditBackend {
  edit(itineraryId: string, request: EditRequest): Promise<EditResponse>;
  suggestions(itineraryId: string, day: number, index: number, reason?: RemoveReason, limit?: number): Promise<Suggestion[]>;
  versions(itineraryId: string): Promise<VersionInfo[]>;
  itinerary(itineraryId: string, version?: number): Promise<Itinerary>;
  restore(itineraryId: string, version: number, baseVersion: number): Promise<Itinerary>;
  undo(itineraryId: string, baseVersion: number): Promise<Itinerary>;
  head(itineraryId: string): Promise<HeadInfo>;
  searchPois(region: string, q: string): Promise<PoiSummary[]>;
  regionPois(region: string): Promise<PoiSummary[]>;
  // Conditions and monitor (sections 2.5 and 3).
  conditions(itineraryId: string, refresh?: boolean): Promise<ConditionsReport>;
  proposals(itineraryId: string): Promise<Proposal[]>;
  /** "Check now": run the monitor for this plan; a proposal or null when nothing needs to change. */
  check(itineraryId: string): Promise<Proposal | null>;
  acceptProposal(proposalId: string, baseVersion: number): Promise<Itinerary>;
  declineProposal(proposalId: string, note?: string): Promise<void>;
  /** "I'm running late" (POST /api/itineraries/{id}/delay): a user_delay proposal when the rest of the day no longer fits. */
  reportDelay?(itineraryId: string, delay: DelayReport): Promise<DelayResult>;
  /** The traveller reports a stop closed (POST /api/itineraries/{id}/report-closure, the agent, no token). Live backend only. */
  reportClosure?(itineraryId: string, poiId: string, reason: string): Promise<AgentResult>;
  /** Hourly weather at a place for one day (GET /api/weather): Open-Meteo in Live, the simulator in Simulation. */
  weatherAt?(lat: number, lon: number, day: string): Promise<WeatherReply>;
}

/** What the agent did with a report: a proposal waiting for Accept, or why there is none. */
export interface AgentResult {
  status: "no_impact" | "proposed" | "already_proposed" | "rejected" | "no_change";
  reason: string | null;
  proposal: Proposal | null;
  warnings: string[];
}

/** /api/pois rows: the recommender view plus extras (latitude/longitude, not lat/lon). */
interface PoiRow {
  poi_id: string;
  name: string;
  category: string;
  latitude?: number;
  longitude?: number;
}

function toSummary(row: PoiRow): PoiSummary {
  return { poi_id: row.poi_id, name: row.name, category: row.category, lat: row.latitude, lon: row.longitude };
}

async function editCall<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await call(path, init);

  if (response.ok) return (await response.json()) as T;

  if (response.status === 409) {
    let head: number | null = null;
    try {
      const body = await response.json();
      head = typeof body.error?.details?.head_version === "number" ? body.error.details.head_version : null;
    } catch {
      // keep null
    }
    throw new ConflictError(head);
  }

  const detail = await detailOf(response);

  switch (response.status) {
    case 404:
      throw new PlannerError("This plan is no longer on the server.", "data", detail);
    case 422:
      throw new PlannerError(detail || "The planner could not make this change.", "input", detail);
    default:
      throw new PlannerError("The planner failed while changing the trip.", "server", detail);
  }
}

function post(body: unknown): RequestInit {
  return { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
}

const enc = encodeURIComponent;

// The backend (P2) wraps some answers: { version, itinerary, trace_id } and
// { version, suggestions, trace_id }. Accept the bare shape too.
type Versioned = Itinerary | { version: number; itinerary: Itinerary; trace_id?: string };
const unwrapItinerary = (body: Versioned): Itinerary => ("itinerary" in body ? body.itinerary : body);
type SuggestionList = Suggestion[] | { version: number; suggestions: Suggestion[]; trace_id?: string };
const unwrapSuggestions = (body: SuggestionList): Suggestion[] => (Array.isArray(body) ? body : body.suggestions);
type ProposalList = Proposal[] | { proposals: Proposal[] };
const unwrapProposals = (body: ProposalList): Proposal[] => (Array.isArray(body) ? body : body.proposals);

export const httpBackend: EditBackend = {
  edit: (id, request) => editCall<EditResponse>(`/api/itineraries/${enc(id)}/edit`, post(request)),

  suggestions: (id, day, index, reason, limit = 5) => {
    const query = new URLSearchParams({ day: String(day), index: String(index), limit: String(limit) });
    if (reason) query.set("reason", reason);
    return editCall<SuggestionList>(`/api/itineraries/${enc(id)}/suggestions?${query}`).then(unwrapSuggestions);
  },

  versions: (id) => editCall<VersionInfo[]>(`/api/itineraries/${enc(id)}/versions`),

  itinerary: (id, version) =>
    editCall<Itinerary>(`/api/itineraries/${enc(id)}${version === undefined ? "" : `?version=${version}`}`),

  restore: (id, version, baseVersion) =>
    editCall<Versioned>(`/api/itineraries/${enc(id)}/restore`, post({ version, base_version: baseVersion })).then(unwrapItinerary),

  undo: (id, baseVersion) =>
    editCall<Versioned>(`/api/itineraries/${enc(id)}/undo`, post({ base_version: baseVersion })).then(unwrapItinerary),

  head: (id) => editCall<HeadInfo>(`/api/itineraries/${enc(id)}/head`),

  searchPois: async (region, q) => {
    const rows = await editCall<PoiRow[]>(`/api/pois?region=${enc(region)}&q=${enc(q)}&limit=12`);
    // Filter here too, in case the backend ignores q and returns the whole region.
    const needle = q.trim().toLowerCase();
    return rows.filter((r) => r.name.toLowerCase().includes(needle)).slice(0, 12).map(toSummary);
  },

  regionPois: async (region) => (await editCall<PoiRow[]>(`/api/pois?region=${enc(region)}`)).map(toSummary),

  conditions: (id, refresh = false) =>
    editCall<ConditionsReport>(`/api/itineraries/${enc(id)}/conditions?refresh=${refresh}`).then((r) => ({ ...r, notes: r.notes ?? [] })),

  weatherAt: (lat, lon, day) =>
    editCall<WeatherReply>(`/api/weather?lat=${lat.toFixed(4)}&lon=${lon.toFixed(4)}&day=${enc(day)}`),

  proposals: (id) =>
    editCall<ProposalList>(`/api/proposals?itinerary_id=${enc(id)}&status=pending`).then(unwrapProposals),

  check: (id) =>
    editCall<{ proposal: Proposal | null }>(`/api/itineraries/${enc(id)}/check`, post({})).then((r) => r.proposal ?? null),

  acceptProposal: (pid, baseVersion) =>
    editCall<Versioned>(`/api/proposals/${enc(pid)}/accept`, post({ base_version: baseVersion })).then(unwrapItinerary),

  declineProposal: async (pid, note = "") => {
    await editCall<unknown>(`/api/proposals/${enc(pid)}/decline`, post({ note }));
  },

  reportDelay: (id, delay) => editCall<DelayResult>(`/api/itineraries/${enc(id)}/delay`, post(delay)),

  reportClosure: (id, poiId, reason) =>
    editCall<AgentResult>(`/api/itineraries/${enc(id)}/report-closure`, post({ poi_id: poiId, reason })),
};

// ---------- spec 16: regions, pace profiles ----------

/** GET /api/regions: the 14 districts and the preset areas, with place counts and a data status. */
export async function listRegions(): Promise<import("./types").RegionInfo[]> {
  const response = await call("/api/regions");
  if (!response.ok) throw new PlannerError("Could not load the list of districts.", "data", await detailOf(response));
  return (await response.json()) as import("./types").RegionInfo[];
}

/** GET /api/plan/pace-profiles: the three paces with the measured averages, and the interest catalogue. */
export async function getPaceProfiles(): Promise<import("./types").PaceProfiles> {
  const response = await call("/api/plan/pace-profiles");
  if (!response.ok) throw new PlannerError("Could not load the pace profiles.", "data", await detailOf(response));
  return (await response.json()) as import("./types").PaceProfiles;
}
