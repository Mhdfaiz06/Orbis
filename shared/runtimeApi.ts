// v2 runtime client: capabilities, mode, live tracking, check-up, notifications, push, plain-language parse, results
// and the monitor status (docs/API_V2.md sections 2-7). The simulator is a separate service with its own client
// (simulatorApi.ts); `simulator(url)` hands one out. Every failure becomes one ApiError whose `message` is shown as is.
import { API_URL } from "./api";
import { createSimulatorApi, readSimKey, type SimulatorApi } from "./simulatorApi";
import type {
  AppNotification,
  Capabilities,
  CheckupItem,
  DispatchResult,
  Alert,
  Health,
  RerouteRequest,
  RerouteResult,
  LiveState,
  ModeRequest,
  ModeState,
  DiscoverItem,
  LearningSummary,
  PlaceDetails,
  PlaceImportResponse,
  PlaceInsights,
  PlaceReviewItem,
  PlacesBudget,
  PlaceSearchResponse,
  MonitorStatus,
  NlParseResult,
  OkResult,
  PositionReport,
  PushKey,
  PushSubscriptionBody,
  Results,
} from "./types";

/** Error codes of the envelope, plus "network" when the server could not be reached and "internal" otherwise. */
export type ApiErrorCode = "validation" | "not_found" | "conflict" | "unauthorized" | "unavailable" | "network" | "internal" | string;

/** A failed call. `message` is written for the traveller (from the server's envelope when there is one). */
export class ApiError extends Error {
  constructor(
    readonly code: ApiErrorCode,
    message: string,
    readonly status: number,
    readonly details: Record<string, unknown> = {},
  ) {
    super(message);
    this.name = "ApiError";
  }
}

const CODE_BY_STATUS: Record<number, ApiErrorCode> = {
  400: "validation",
  401: "unauthorized",
  404: "not_found",
  409: "conflict",
  422: "validation",
  503: "unavailable",
};

const MESSAGE_BY_CODE: Record<string, string> = {
  validation: "Some of the details are not right. Check them and try again.",
  not_found: "That was not found on the server.",
  conflict: "This changed elsewhere. Reload and try again.",
  unauthorized: "You are not allowed to do that.",
  unavailable: "This is not available on this server right now.",
  internal: "Something went wrong on the server. Try again in a minute.",
};

export const NETWORK_MESSAGE = "Could not reach the Orbis server. Check your connection and try again.";

/** Turn a failed response into an ApiError: the `{"error": {code, message, details}}` envelope when present, a
 * FastAPI `{"detail": "..."}` string otherwise, else a plain sentence for the status. */
export async function parseApiError(response: Response): Promise<ApiError> {
  const fallbackCode = CODE_BY_STATUS[response.status] ?? "internal";
  let body: unknown = null;

  try {
    body = await response.json();
  } catch {
    body = null; // not JSON (HTML error page, empty body): use the status
  }

  const envelope = (body as { error?: { code?: unknown; message?: unknown; details?: unknown } } | null)?.error;

  if (envelope && typeof envelope === "object") {
    const code = typeof envelope.code === "string" && envelope.code ? envelope.code : fallbackCode;
    const message = typeof envelope.message === "string" && envelope.message ? envelope.message : MESSAGE_BY_CODE[code] ?? MESSAGE_BY_CODE.internal;
    const details = envelope.details && typeof envelope.details === "object" ? (envelope.details as Record<string, unknown>) : {};
    return new ApiError(code, message, response.status, details);
  }

  const detail = (body as { detail?: unknown } | null)?.detail;
  const message = typeof detail === "string" && detail ? detail : MESSAGE_BY_CODE[fallbackCode] ?? MESSAGE_BY_CODE.internal;
  return new ApiError(fallbackCode, message, response.status);
}

/** Everything the traveller app needs from the v2 runtime endpoints. `createHttpRuntime` calls the API;
 * `MockRuntime` (mockRuntime.ts) answers offline for `?mock=1`. */
export interface RuntimeApi {
  getCapabilities(): Promise<Capabilities>;
  getMode(): Promise<ModeState>;
  setMode(body: ModeRequest): Promise<ModeState>;
  /** The simulator service at `baseUrl` (sim_public_url from GET /api/mode); the demo returns its offline simulator. */
  simulator(baseUrl: string): SimulatorApi;
  /** GET /api/monitor/status. */
  getMonitorStatus(): Promise<MonitorStatus>;
  postPosition(itineraryId: string, position: PositionReport): Promise<LiveState>;
  getLive(itineraryId: string): Promise<LiveState>;
  getCheckup(itineraryId: string): Promise<CheckupItem[]>;
  getNotifications(itineraryId: string, since?: number): Promise<AppNotification[]>;
  /** Server-to-server (n8n, simulator) with X-Monitor-Token; the app does not call it in normal use. */
  dispatchReminders(monitorToken: string): Promise<DispatchResult>;
  getPushKey(): Promise<PushKey>;
  subscribePush(subscription: PushSubscriptionBody): Promise<OkResult>;
  nlParse(text: string): Promise<NlParseResult>;
  getResults(): Promise<Results>;
  /** GET /api/discover?itinerary_id= (proposed; only called when capabilities report `discover`). */
  getDiscover(itineraryId: string): Promise<DiscoverItem[]>;
  /** GET /api/learning/summary (capability `learning`). */
  getLearningSummary(): Promise<LearningSummary>;
  /** GET /api/places/{poi_id}: the curated place (capability `places`). */
  getPlace(poiId: string): Promise<PlaceDetails>;
  /** POST /api/places/{poi_id}/refresh (spec 11): the traveller's "Refresh details", budgeted and rate limited. */
  refreshPlace(poiId: string): Promise<PlaceDetails>;
  /** GET /api/places/budget (spec 11): Google lookups this month. */
  getPlacesBudget(): Promise<PlacesBudget>;
  /** GET /api/places/search?q=&lat=&lon= (capability `place_search`). */
  searchPlaces(q: string, lat?: number, lon?: number): Promise<PlaceSearchResponse>;
  /** POST /api/places/import: import a place from Google Places with provisional confidence. */
  importPlace(googlePlaceId: string, region?: string): Promise<PlaceImportResponse>;
  /** GET /api/places/{poi_key}/insights: signals, seasonal hazard/demand and learned stats. */
  getPlaceInsights(poiKey: string): Promise<PlaceInsights>;
  /** GET /api/places/review (console). */
  getPlaceReview(): Promise<PlaceReviewItem[]>;
  /** POST /api/places/{poi_id}/review with X-Monitor-Token (console). */
  reviewPlace(poiId: string, body: { action: "approve" | "edit"; fields?: Record<string, unknown>; note?: string }, token: string): Promise<PlaceDetails>;
  /** GET /api/health (existing): status and, on v1 servers, which store and modes are in use. */
  getHealth(): Promise<Health>;
  /** POST /api/reroute (spec 5, `navigation`): road route with steps from the traveller to a stop. */
  reroute(body: RerouteRequest): Promise<RerouteResult>;
  /** GET /api/alerts (spec 9, `alerts`). */
  getAlerts(itineraryId: string): Promise<Alert[]>;
  /** POST /api/monitor/watch: navigation started, the monitor checks this trip first. */
  watchTrip(itineraryId: string): Promise<{ watching: string[] }>;
}

type FetchLike = (input: string, init?: RequestInit) => Promise<Response>;

const enc = encodeURIComponent;

export function createHttpRuntime(fetchFn: FetchLike = (input, init) => fetch(input, init), base: string = API_URL): RuntimeApi {
  async function request<T>(path: string, init: { method?: string; body?: unknown; headers?: Record<string, string> } = {}): Promise<T> {
    const headers: Record<string, string> = { ...(init.headers ?? {}) };
    if (init.body !== undefined) headers["Content-Type"] = "application/json";
    let response: Response;

    try {
      response = await fetchFn(`${base}${path}`, {
        method: init.method ?? "GET",
        headers,
        body: init.body === undefined ? undefined : JSON.stringify(init.body),
      });
    } catch {
      throw new ApiError("network", NETWORK_MESSAGE, 0);
    }

    if (!response.ok) throw await parseApiError(response);
    return (await response.json()) as T;
  }

  const post = <T,>(path: string, body: unknown = {}) => request<T>(path, { method: "POST", body });

  return {
    getCapabilities: () => request<Capabilities>("/api/capabilities"),
    getMode: () => request<ModeState>("/api/mode"),
    setMode: (body) => post<ModeState>("/api/mode", body),
    simulator: (url) => createSimulatorApi(url, readSimKey, fetchFn),
    getMonitorStatus: () => request<MonitorStatus>("/api/monitor/status"),
    postPosition: (id, position) => post<LiveState>(`/api/itineraries/${enc(id)}/position`, position),
    getLive: (id) => request<LiveState>(`/api/itineraries/${enc(id)}/live`),
    getCheckup: (id) => request<CheckupItem[]>(`/api/itineraries/${enc(id)}/checkup`),
    getNotifications: (id, since = 0) =>
      request<AppNotification[]>(`/api/notifications?${new URLSearchParams({ itinerary_id: id, since: String(since) })}`),
    dispatchReminders: (token) =>
      request<DispatchResult>("/api/reminders/dispatch", { method: "POST", headers: { "X-Monitor-Token": token } }),
    getPushKey: () => request<PushKey>("/api/push/key"),
    subscribePush: (subscription) => post<OkResult>("/api/push/subscribe", subscription),
    nlParse: (text) => post<NlParseResult>("/api/nl/parse", { text }),
    getResults: () => request<Results>("/api/results"),
    getDiscover: (id) => request<DiscoverItem[]>(`/api/discover?${new URLSearchParams({ itinerary_id: id })}`),
    getLearningSummary: () => request<LearningSummary>("/api/learning/summary"),
    getPlace: (id) => request<PlaceDetails>(`/api/places/${enc(id)}`),
    refreshPlace: (id) => post<PlaceDetails>(`/api/places/${enc(id)}/refresh`, {}),
    getPlacesBudget: () => request<PlacesBudget>("/api/places/budget"),
    searchPlaces: (q, lat, lon) => {
      const params = new URLSearchParams({ q });
      if (typeof lat === "number" && Number.isFinite(lat)) params.set("lat", String(lat));
      if (typeof lon === "number" && Number.isFinite(lon)) params.set("lon", String(lon));
      return request<PlaceSearchResponse>(`/api/places/search?${params}`);
    },
    importPlace: (googlePlaceId, region = "munnar") =>
      post<PlaceImportResponse>("/api/places/import", { google_place_id: googlePlaceId, region }),
    getPlaceInsights: (poiKey) => request<PlaceInsights>(`/api/places/${enc(poiKey)}/insights`),
    getPlaceReview: () => request<PlaceReviewItem[]>("/api/places/review"),
    reviewPlace: (id, body, token) =>
      request<PlaceDetails>(`/api/places/${enc(id)}/review`, { method: "POST", body, headers: { "X-Monitor-Token": token } }),
    getHealth: () => request<Health>("/api/health"),
    reroute: (body) => post<RerouteResult>("/api/reroute", body),
    getAlerts: (id) => request<Alert[]>(`/api/alerts?${new URLSearchParams({ itinerary_id: id })}`),
    watchTrip: (id) => post<{ watching: string[] }>("/api/monitor/watch", { itinerary_id: id }),
  };
}

export const httpRuntime: RuntimeApi = createHttpRuntime();

/** Google Maps directions to a stop; opens the Maps app on phones. */
export function navigateUrl(lat: number, lon: number): string {
  return `https://www.google.com/maps/dir/?api=1&destination=${lat},${lon}&travelmode=driving`;
}
