// The simulator service (decision C1, docs/API_V2.md section 4): a separate program (uvicorn simulator.server:app,
// port 8100) with its own panel and API. The backend has no /api/sim/* routes; the browser calls the simulator directly
// at `sim_public_url` from GET /api/mode. Shapes are read from simulator/server.py and simulator/world.py.
// When the server sets SIM_CONTROL_TOKEN, every /sim/control/* call needs the header X-Sim-Token (else 401).
import { ApiError, parseApiError } from "./runtimeApi";

/** Weather conditions the simulator accepts (simulator/world.py CONDITIONS). */
export type SimCondition = "clear" | "cloudy" | "rain" | "heavy_rain" | "storm" | "hot" | "unknown";
/** Crowd levels the simulator accepts (simulator/world.py CROWD_LEVELS). */
export type SimCrowdLevel = "low" | "medium" | "high";
/** Traveller styles (simulator/tracker.py STYLES). */
export type SimTravellerStyle = "punctual" | "lingerer" | "slow_driver" | string;

export interface SimClockState {
  /** Virtual local time, "2026-12-19T09:30:00". */
  now: string;
  speed: number;
  paused: boolean;
}

export interface SimWeatherWindow {
  date: string;
  from: string; // "HH:MM"
  to: string;
  condition: SimCondition;
}

export interface SimTrafficWindow {
  from: string; // "YYYY-MM-DDTHH:MM"
  to: string;
  factor: number;
}

export interface SimClosure {
  id: string;
  poi_id: string;
  from: string;
  to: string;
  reason: string;
  region?: string;
  [extra: string]: unknown;
}

export interface SimCrowd {
  id?: string;
  poi_id: string;
  from: string;
  to: string;
  level: SimCrowdLevel;
  [extra: string]: unknown;
}

/** GET /sim/position and travellers[].position (simulator/tracker.py). */
export interface SimPosition {
  itinerary_id: string;
  at: string;
  style: string;
  simulated: true;
  lat: number;
  lon: number;
  status: "not_started" | "at_stop" | "travelling" | "finished";
  poi_id: string | null;
  next_poi_id: string | null;
  minutes_behind: number;
  eta_next?: string;
  /** Degrees clockwise from north while travelling (the road under the traveller); null when still. */
  heading?: number | null;
  speed_kmh?: number;
  /** The leg being driven (0 = to the first stop), or the last one finished. */
  leg_index?: number;
  progress?: number;
  /** Travelling along the plan's road geometry (false: a straight line). */
  on_road?: boolean;
  /** The simulated vehicle (spec 8) rather than the timetable traveller. */
  vehicle?: boolean;
  state?: SimVehicleState;
  /** Metres driven since the drive started (only grows). */
  distance_m_along?: number;
  distance_m_leg?: number;
  remaining_m_leg?: number;
  /** At a stop: when the visit ends (simulated time). */
  leave_at?: string;
  leaves_at?: string;
  /** At a stop: simulated minutes left of the planned visit (0 once due). */
  dwell_left_min?: number;
  /** At a stop with "At each stop: Ask me": the car waits for Next. */
  waits_for_next?: boolean;
  /** The next stop's name (the panel and the arrival card). */
  next_name?: string | null;
  cruise_kmh?: number;
}

export type SimVehicleState = "parked" | "driving" | "dwelling" | "finished";

/** One piece of the vehicle's route: drive a road path to a stop, or wait at a stop. */
export type SimSegment =
  | { kind: "drive"; path: [number, number][]; to_poi_id?: string; name?: string }
  | { kind: "dwell"; dwell_minutes: number; poi_id?: string; name?: string; wait?: boolean };

/** A located event (spec 9): rain, closure, jam... in a circle, for a time. */
export type SimEventKind = "rain" | "heavy_rain" | "thunderstorm" | "fog" | "flood" | "landslide" | "road_closed" | "traffic_jam" | "accident" | "crowd";

export interface SimEvent {
  id: string;
  kind: SimEventKind;
  label: string;
  lat: number;
  lon: number;
  radius_m: number;
  start: string;
  end: string;
  severity: number;
  where: "point" | "vehicle" | "poi" | "route_ahead";
  factor: number | null;
  closed: boolean;
  active?: boolean;
  upcoming?: boolean;
}

export interface SimEventIn {
  kind: SimEventKind;
  where: { type: "point" | "vehicle" | "poi" | "route_ahead"; lat?: number; lon?: number; poi_id?: string; ahead_km?: number };
  radius_m?: number;
  start?: string;
  duration_min?: number;
  severity?: number;
  label?: string;
}

/** GET /sim/vehicle. */
export interface SimVehicle {
  position: SimPosition;
  speed_kmh: number;
  itinerary_id: string | null;
  state: SimVehicleState;
  origin: { lat: number; lon: number };
  route: unknown[];
  t0: string | null;
}

export interface SimLogEntry {
  kind: string;
  message: string;
  virtual_at: string;
  real_at: string;
  data: Record<string, unknown>;
}

/** GET /sim/state, also the answer of every /sim/control/* call. */
export interface SimState {
  clock: SimClockState;
  weather: SimWeatherWindow[];
  traffic: SimTrafficWindow[];
  closures: SimClosure[];
  crowd: SimCrowd[];
  travellers: { itinerary_id: string; style: string; position: SimPosition | null }[];
  /** The car the person drives (spec 8), or null. Optional: older simulators have none. */
  vehicle?: SimVehicle | null;
  log: SimLogEntry[];
}

export interface SimScenario {
  name: string;
  description: string;
}

export interface SimClockControl {
  now?: string;
  speed?: number;
  paused?: boolean;
  jump_minutes?: number;
}

export interface SimTravellerStop {
  poi_id: string;
  name: string;
  lat: number;
  lon: number;
  arrival: string; // "YYYY-MM-DDTHH:MM:SS"
  departure: string;
  /** Road geometry of the leg that ends here ([lon, lat] pairs, the plan's legs[i].geometry). */
  path?: [number, number][];
}

/** Everything the app does with the simulator. `createSimulatorApi` calls the service; the mock answers offline. */
export interface SimulatorApi {
  /** The simulator's address as given (for "Open full simulator panel"); "" in demo mode. */
  readonly baseUrl: string;
  health(): Promise<{ ok: boolean; service: string }>;
  state(): Promise<SimState>;
  scenarios(): Promise<SimScenario[]>;
  setClock(body: SimClockControl): Promise<SimState>;
  weather(body: SimWeatherWindow): Promise<SimState>;
  traffic(body: SimTrafficWindow): Promise<SimState>;
  closure(body: { poi_id: string; from: string; to: string; reason?: string; region?: string }): Promise<SimState>;
  crowd(body: { poi_id: string; from: string; to: string; level: SimCrowdLevel }): Promise<SimState>;
  traveller(body: { itinerary_id: string; style?: SimTravellerStyle; stops?: SimTravellerStop[] }): Promise<SimState>;
  /** GET /sim/position: the vehicle driving this trip, else its traveller (404 when none). */
  position(itineraryId: string): Promise<SimPosition>;
  /** GET /sim/vehicle: null when no start has been set. */
  vehicle(): Promise<SimVehicle | null>;
  /** Park the vehicle at a point (the chosen start), creating it. Refused while it drives. */
  setVehicle(body: { lat: number; lon: number; speed_kmh?: number; itinerary_id?: string }): Promise<SimVehicle>;
  drive(body: { itinerary_id: string; segments: SimSegment[] }): Promise<SimVehicle>;
  /** Replace the rest of the route from where the vehicle is (no jump). */
  rerouteVehicle(body: { segments: SimSegment[] }): Promise<SimVehicle>;
  park(): Promise<SimVehicle>;
  /** End the visit now and drive on (no jump). */
  leave(): Promise<SimVehicle>;
  /** Stay `extraMinutes` longer at the current stop. */
  extendDwell(extraMinutes: number): Promise<SimVehicle>;
  vehicleSpeed(speedKmh: number): Promise<SimVehicle>;
  /** GET /sim/events (spec 9). Older simulators answer 404. */
  events(): Promise<{ events: SimEvent[]; active: string[]; upcoming: string[] }>;
  addEvent(body: SimEventIn): Promise<{ event: SimEvent; replaced: string[] }>;
  scenario(name: string, body: { itinerary_id?: string }): Promise<SimState>;
  reset(): Promise<SimState>;
}

export const SIM_UNREACHABLE = "The simulator did not answer.";
export const SIM_KEY_NEEDED = "This simulator needs its key. Enter the simulator key below.";

type FetchLike = (input: string, init?: RequestInit) => Promise<Response>;

/** HTTP client for the simulator at `baseUrl`. `key()` is read on every control call (the user may enter it later). */
export function createSimulatorApi(
  baseUrl: string,
  key: () => string = () => "",
  fetchFn: FetchLike = (input, init) => fetch(input, init),
): SimulatorApi {
  const base = baseUrl.replace(/\/+$/, "");

  async function call<T>(path: string, body?: unknown): Promise<T> {
    const headers: Record<string, string> = {};
    if (body !== undefined) headers["Content-Type"] = "application/json";
    const token = key().trim();
    if (token && path.startsWith("/sim/control/")) headers["X-Sim-Token"] = token;
    let response: Response;
    try {
      response = await fetchFn(`${base}${path}`, {
        method: body === undefined ? "GET" : "POST",
        headers,
        body: body === undefined ? undefined : JSON.stringify(body),
      });
    } catch {
      throw new ApiError("network", `${SIM_UNREACHABLE} (${base || "no address"})`, 0);
    }
    if (response.status === 401) {
      const err = await parseApiError(response);
      throw new ApiError("unauthorized", token ? "The simulator key was not accepted." : SIM_KEY_NEEDED, 401, err.details);
    }
    if (!response.ok) throw await parseApiError(response);
    return (await response.json()) as T;
  }

  const control = <T,>(path: string, body: unknown = {}) => call<T>(`/sim/control/${path}`, body);

  return {
    baseUrl: base,
    health: () => call("/health"),
    state: () => call<SimState>("/sim/state"),
    scenarios: () => call<SimScenario[]>("/sim/scenarios"),
    setClock: (body) => control<SimState>("clock", body),
    weather: (body) => control<SimState>("weather", body),
    traffic: (body) => control<SimState>("traffic", body),
    closure: (body) => control<SimState>("closure", body),
    crowd: (body) => control<SimState>("crowd", body),
    traveller: (body) => control<SimState>("traveller", body),
    position: (id) => call<SimPosition>(`/sim/position?itinerary_id=${encodeURIComponent(id)}`),
    vehicle: () => call<SimVehicle | null>("/sim/vehicle"),
    setVehicle: (body) => control<SimVehicle>("vehicle", body),
    drive: (body) => control<SimVehicle>("vehicle/drive", body),
    rerouteVehicle: (body) => control<SimVehicle>("vehicle/reroute", body),
    park: () => control<SimVehicle>("vehicle/park"),
    leave: () => control<SimVehicle>("vehicle/leave"),
    extendDwell: (extra) => control<SimVehicle>("vehicle/dwell", { extra_minutes: extra }),
    vehicleSpeed: (speed) => control<SimVehicle>("vehicle/speed", { speed_kmh: speed }),
    events: () => call<{ events: SimEvent[]; active: string[]; upcoming: string[] }>("/sim/events"),
    addEvent: (body) => control<{ event: SimEvent; replaced: string[] }>("event", body),
    scenario: (name, body) => control<SimState>(`scenario/${encodeURIComponent(name)}`, body),
    reset: () => control<SimState>("reset"),
  };
}

// ---------- the simulator key: kept on this device only ----------

export const SIM_KEY_STORAGE = "orbis.sim.key";

export function readSimKey(): string {
  try {
    return globalThis.localStorage?.getItem(SIM_KEY_STORAGE) ?? "";
  } catch {
    return ""; // storage blocked (private mode): no key
  }
}

export function writeSimKey(value: string): void {
  try {
    if (value.trim()) globalThis.localStorage?.setItem(SIM_KEY_STORAGE, value.trim());
    else globalThis.localStorage?.removeItem(SIM_KEY_STORAGE);
  } catch {
    /* storage blocked: the key lasts for this page only */
  }
}

/** The virtual time now, from a state read `syncedAtMs` ago (the clock runs at `speed` unless paused). */
export function virtualNow(clock: SimClockState, syncedAtMs: number, nowMs: number): string {
  const base = Date.parse(`${clock.now.slice(0, 19)}Z`); // treat the naive local time as UTC for arithmetic only
  const ms = clock.paused ? base : base + Math.max(0, nowMs - syncedAtMs) * clock.speed;
  return new Date(ms).toISOString().slice(0, 19);
}
