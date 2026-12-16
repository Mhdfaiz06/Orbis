// Offline answers for every v2 runtime endpoint (docs/API_V2.md sections 2-7), for `?mock=1`. Shapes follow the
// contract's examples. `simulator()` returns an offline stand-in for the simulator service (simulatorApi.ts, the same
// calls and shapes as simulator/server.py): a virtual clock (paused at start, so demo runs repeat exactly), weather,
// traffic, closures, crowd, travellers, scenarios and a log. What the real monitor would notice a minute later (rain,
// a closure, a scenario) becomes a proposal at once, in MockBackend's normal proposal list, so Apply, Decline and Undo
// work.
import { fromMinutes, toMinutes } from "./format";
import { alongLine, straightLeg, type LonLat } from "./navigation";
import { SimVehicleModel, type TrafficWindow } from "./vehicle";
import { setMockClock, type MockBackend } from "./mock";
import { parseTripText } from "./nlParse";
import { ApiError, type RuntimeApi } from "./runtimeApi";
import type { SimClockControl, SimCrowdLevel, SimLogEntry, SimPosition, SimScenario, SimState, SimulatorApi, SimVehicle, SimWeatherWindow } from "./simulatorApi";
import type {
  Alert,
  AppNotification,
  Capabilities,
  CheckupItem,
  Day,
  DiscoverItem,
  DispatchResult,
  LearningSummary,
  PlaceDetails,
  PlaceImportResponse,
  PlaceInsights,
  PlaceReviewItem,
  PlaceRefreshState,
  Provenance,
  PlacesBudget,
  PlaceSearchItem,
  PlaceSearchResponse,
  FeatureName,
  Health,
  Itinerary,
  LiveState,
  ModeRequest,
  ModeState,
  MonitorStatus,
  NlParseResult,
  OkResult,
  PositionReport,
  PushKey,
  PushSubscriptionBody,
  Results,
  Visit,
} from "./types";

export const FEATURES: FeatureName[] = [
  "mode", "sim", "live", "reminders", "push", "checkup", "nl_parse", "results", "split", "traffic_google", "groups", "agent",
  "events", "learning", "discover", "place_search", "places", "navigation", "alerts",
];

/** `?mock=1`: every feature on. */
export const ALL_FEATURES_ON: Capabilities = {
  version: 2,
  features: Object.fromEntries(FEATURES.map((f) => [f, true])) as Record<FeatureName, boolean>,
};

/** The simulator's four scenarios (simulator/scenarios/*.yaml), with their descriptions. */
export const MOCK_SCENARIOS: SimScenario[] = [
  { name: "landslide_closure", description: "A landslide closes a stop on the trip day. The monitor should propose dropping or replacing it." },
  { name: "lingerer_delay", description: "The traveller stays too long at a stop and falls behind. The monitor should propose a shorter day." },
  { name: "rain_at_noon", description: "A clear morning, then rain from 12:00 to 15:00 on the trip day. The monitor should propose moving outdoor stops." },
  { name: "traffic_jam", description: "Heavy traffic from 08:00 to 20:00 makes drives 80% slower. The monitor should re-time the day." },
];
export type MockScenarioName = "landslide_closure" | "lingerer_delay" | "rain_at_noon" | "traffic_jam";
const RAINY = new Set(["rain", "heavy_rain", "storm"]);
const MAX_LOG = 50;
/** Plain words for suggestion flag codes on Discover cards; codes without a word are not shown. */
const FLAG_TEXT: Record<string, string> = { indoor: "Indoor", outdoor: "Outdoor", closes_soon: "Closes soon", peak: "Busy at peak hours", rain_risk: "Rain risk", seasonal: "Seasonal" };
const AT_STOP_KM = 0.3;
const ROAD_FACTOR = 1.4;
const MIN_PER_KM = 1.8;
const MAX_NOTIFICATIONS = 50;

/** What the offline world holds (the same facts the simulator's state reports). */
type MockEvent =
  | { type: "rain"; date: string; from: string; to: string; condition: string }
  | { type: "closure"; id: string; poi_id: string; from: string; to: string; reason: string }
  | { type: "traffic"; factor: number; from: string; to: string }
  | { type: "crowd"; id: string; poi_id: string; level: SimCrowdLevel; from: string; to: string };

// ---------- virtual clock (local time, no zone: "2026-12-19T09:30:00") ----------

interface Clock {
  date: string;
  minutes: number;
}

const pad = (n: number) => String(n).padStart(2, "0");

export function parseClock(value: string): Clock | null {
  const m = /^(\d{4}-\d{2}-\d{2})T(\d{2}):(\d{2})(?::\d{2})?$/.exec(value.trim());
  if (!m || +m[2] > 23 || +m[3] > 59) return null;
  return { date: m[1], minutes: +m[2] * 60 + +m[3] };
}

const formatClock = (c: Clock, seconds = true) => `${c.date}T${fromMinutes(c.minutes)}${seconds ? ":00" : ""}`;

function addMinutes(c: Clock, minutes: number): Clock {
  const [y, mo, d] = c.date.split("-").map(Number);
  const t = new Date(Date.UTC(y, mo - 1, d, 0, c.minutes + minutes));
  return { date: `${t.getUTCFullYear()}-${pad(t.getUTCMonth() + 1)}-${pad(t.getUTCDate())}`, minutes: t.getUTCHours() * 60 + t.getUTCMinutes() };
}

function deviceNow(): Clock {
  const t = new Date();
  return { date: `${t.getFullYear()}-${pad(t.getMonth() + 1)}-${pad(t.getDate())}`, minutes: t.getHours() * 60 + t.getMinutes() };
}

function stampOf(c: Clock): string {
  return `${c.date}T${pad(Math.floor(c.minutes / 60))}:${pad(c.minutes % 60)}:00`;
}

function haversineKm(a: { lat: number; lon: number }, b: { lat: number; lon: number }): number {
  const rad = Math.PI / 180;
  const h =
    Math.sin(((b.lat - a.lat) * rad) / 2) ** 2 +
    Math.cos(a.lat * rad) * Math.cos(b.lat * rad) * Math.sin(((b.lon - a.lon) * rad) / 2) ** 2;
  return 2 * 6371 * Math.asin(Math.sqrt(h));
}

// ---------- the mock ----------

export interface MockRuntimeOptions {
  /** YYYY-MM-DD used by nlParse to add a missing year; default: the device's date. */
  today?: string;
  /** Delay per call in ms (default 60); tests pass 0. */
  latencyMs?: number;
  /** Spec 11 demo state: the month's Google budget is used up (`?mock=1&places=paused`). */
  placesPaused?: boolean;
}

export class MockRuntime implements RuntimeApi {
  private mode: ModeState["mode"] = "sim";
  private aiWanted: ModeState["ai_wanted"] = "offline";
  private clock: Clock | null = null;
  private speed = 1;
  private paused = true;
  private syncedAt = Date.now();
  private events: MockEvent[] = [];
  private travellers = new Map<string, string>(); // itinerary id -> style
  private car: SimVehicleModel | null = null; // the demo's simulated vehicle (spec 8)
  private log: SimLogEntry[] = [];
  private ids = 0;
  private trafficFactor = 1;
  private lateMinutes = 0;
  private position: PositionReport | null = null;
  private monitorTicks = 0;
  private readonly notifications: AppNotification[] = [];
  private readonly reminded = new Set<string>();
  private readonly importedPlaces = new Map<string, PlaceImportResponse>();

  /** `backendOf` returns the MockBackend holding the current plan (the app makes a new one per plan). */
  constructor(
    private readonly backendOf: () => MockBackend,
    private readonly options: MockRuntimeOptions = {},
  ) {
    setMockClock(() => this.now().minutes); // "Replan from here" in the demo uses this runtime's clock
  }

  // ----- helpers -----

  private async wait() {
    const ms = this.options.latencyMs ?? 60;
    if (ms > 0) await new Promise((resolve) => globalThis.setTimeout(resolve, ms));
  }

  private plan(): Itinerary {
    return this.backendOf().current();
  }

  private requirePlan(itineraryId: string): Itinerary {
    const plan = this.plan();
    if (plan.itinerary_id !== itineraryId) throw new ApiError("not_found", "This trip is not on the server.", 404);
    return plan;
  }

  private now(): Clock {
    if (this.mode === "live") return deviceNow();
    return this.simNow();
  }

  /** The virtual clock: starts on the trip's first day at 09:00, paused; runs at `speed` once resumed. */
  private simNow(): Clock {
    if (!this.clock) {
      this.clock = { date: this.plan().days[0]?.date ?? deviceNow().date, minutes: 9 * 60 };
      this.syncedAt = Date.now();
    }
    if (!this.paused) {
      const minutes = Math.floor(((Date.now() - this.syncedAt) / 60000) * this.speed);
      if (minutes > 0) {
        this.clock = addMinutes(this.clock, minutes);
        this.syncedAt += (minutes * 60000) / this.speed;
      }
    }
    return this.clock;
  }

  private today(): string {
    return this.options.today ?? deviceNow().date;
  }

  private notify(kind: string, title: string, body: string, severity: AppNotification["severity"], poiId: string | null) {
    this.notifications.push({
      id: this.notifications.length + 1,
      at: formatClock(this.now(), false),
      kind,
      title,
      body,
      severity,
      poi_id: poiId,
      sim: this.mode === "sim" ? 1 : 0,
    });
  }

  private nameOf(plan: Itinerary, poiId: string): { name: string; day: number } | null {
    for (const d of plan.days) {
      const v = d.visits.find((x) => x.poi_id === poiId);
      if (v) return { name: v.name, day: d.day };
    }
    return null;
  }

  private dayOfDate(plan: Itinerary, date: string): Day | undefined {
    return plan.days.find((d) => d.date === date);
  }

  // ----- capabilities and mode -----

  async getCapabilities(): Promise<Capabilities> {
    await this.wait();
    return JSON.parse(JSON.stringify(ALL_FEATURES_ON)) as Capabilities;
  }

  private modeState(): ModeState {
    const sim = this.mode === "sim";
    return {
      mode: this.mode,
      clock: formatClock(this.now()),
      weather: "mock",
      traffic: sim ? "sim" : "osrm",
      ai: "offline",
      ai_wanted: this.aiWanted,
      gps: sim ? "simulator" : "device",
      modes: ["live", "sim"],
      sim_url: "",
      sim_public_url: "",
      sim_reachable: sim ? true : null,
    };
  }

  async getMode(): Promise<ModeState> {
    await this.wait();
    return this.modeState();
  }

  async setMode(body: ModeRequest): Promise<ModeState> {
    await this.wait();
    if (body.mode !== "live" && body.mode !== "sim") throw new ApiError("validation", "Mode must be live or sim.", 422);
    if (body.ai !== undefined && body.ai !== "gemini" && body.ai !== "offline") {
      throw new ApiError("validation", "AI must be gemini or offline.", 422);
    }

    this.mode = body.mode;
    this.aiWanted = body.ai ?? (body.mode === "live" ? "gemini" : "offline");
    this.position = null; // the world itself stays: the simulator is a separate service (decision C1)
    return this.modeState();
  }

  // ----- the offline simulator (simulatorApi.ts) -----

  simulator(_baseUrl: string): SimulatorApi {
    const self = this;
    const done = async (): Promise<SimState> => self.simState();
    return {
      baseUrl: "",
      async health() {
        await self.wait();
        return { ok: true, service: "orbis-simulator (demo)" };
      },
      async state() {
        await self.wait();
        return self.simState();
      },
      async scenarios() {
        await self.wait();
        return MOCK_SCENARIOS.map((x) => ({ ...x }));
      },
      async setClock(body: SimClockControl) {
        await self.wait();
        self.controlClock(body);
        return done();
      },
      async weather(body: SimWeatherWindow) {
        await self.wait();
        await self.addWeather(body.date, body.from, body.to, body.condition);
        return done();
      },
      async traffic(body) {
        await self.wait();
        self.addTraffic(body.from, body.to, body.factor);
        return done();
      },
      async closure(body) {
        await self.wait();
        self.addClosure(body.poi_id, body.from, body.to, body.reason ?? "");
        return done();
      },
      async crowd(body) {
        await self.wait();
        self.addCrowd(body.poi_id, body.from, body.to, body.level);
        return done();
      },
      async traveller(body) {
        await self.wait();
        if (!body.itinerary_id?.trim()) throw new ApiError("invalid_request", "itinerary_id is required", 400);
        const style = body.style ?? "punctual";
        self.travellers.set(body.itinerary_id, style);
        self.record("traveller", `traveller ${style} started on ${body.itinerary_id} (${body.stops?.length ?? self.plan().days[0]?.visits.length ?? 0} stops)`);
        return done();
      },
      async scenario(name, body) {
        await self.wait();
        await self.runScenario(name, body.itinerary_id);
        return done();
      },
      async position(id) {
        await self.wait();
        return self.simPosition(id);
      },
      async vehicle() {
        await self.wait();
        return self.car ? self.vehicleDict() : null;
      },
      async setVehicle(body) {
        await self.wait();
        self.carCall(() => {
          if (!self.car) self.car = new SimVehicleModel(body.lat, body.lon, body.speed_kmh ?? 50, body.itinerary_id ?? null);
          else {
            self.car.moveTo(body.lat, body.lon);
            if (body.speed_kmh) self.car.setSpeed(body.speed_kmh, self.simMs(), self.windowsMs());
            if (body.itinerary_id) self.car.itineraryId = body.itinerary_id;
          }
        });
        self.record("vehicle", `vehicle parked at ${body.lat.toFixed(5)},${body.lon.toFixed(5)}`);
        return self.vehicleDict();
      },
      async drive(body) {
        await self.wait();
        self.carCall(() => self.needCar().drive(body.segments, self.simMs(), self.windowsMs(), body.itinerary_id));
        self.record("vehicle", `vehicle driving ${body.itinerary_id}: ${body.segments.filter((x) => x.kind === "drive").length} leg(s)`);
        return self.vehicleDict();
      },
      async rerouteVehicle(body) {
        await self.wait();
        self.carCall(() => self.needCar().reroute(body.segments, self.simMs(), self.windowsMs()));
        self.record("vehicle", `vehicle rerouted (${body.segments.length} segment(s))`);
        return self.vehicleDict();
      },
      async park() {
        await self.wait();
        self.carCall(() => self.needCar().park(self.simMs(), self.windowsMs()));
        self.record("vehicle", "vehicle parked");
        return self.vehicleDict();
      },
      async leave() {
        await self.wait();
        self.carCall(() => self.needCar().leave(self.simMs(), self.windowsMs()));
        self.record("vehicle", "vehicle left the stop");
        return self.vehicleDict();
      },
      async extendDwell(extra) {
        await self.wait();
        self.carCall(() => self.needCar().extend(extra, self.simMs(), self.windowsMs()));
        return self.vehicleDict();
      },
      async events() {
        await self.wait();
        return { events: [], active: [], upcoming: [] };
      },
      async addEvent() {
        await self.wait();
        throw new ApiError("invalid_request", "The offline demo has one scripted event; spawn events in the real simulator.", 400);
      },
      async vehicleSpeed(speed) {
        await self.wait();
        self.carCall(() => self.needCar().setSpeed(speed, self.simMs(), self.windowsMs()));
        return self.vehicleDict();
      },
      async reset() {
        await self.wait();
        self.resetWorld();
        return done();
      },
    };
  }

  /** The demo traveller drives today's legs at the planned times, along each leg's road (or a straight line), with
   * fractional minutes so the arrow moves between whole simulated minutes. */
  /** Simulated time in ms (naive local time read as UTC, like virtualNow), with fractions of a minute. */
  private simMs(): number {
    const clock = this.simNow();
    const exact = clock.minutes + (this.paused ? 0 : Math.max(0, ((Date.now() - this.syncedAt) / 60000) * this.speed));
    return Date.parse(`${clock.date}T00:00:00Z`) + exact * 60000;
  }

  private windowsMs(): TrafficWindow[] {
    return this.events.flatMap((e) => (e.type === "traffic" ? [[Date.parse(`${e.from.slice(0, 16)}:00Z`), Date.parse(`${e.to.slice(0, 16)}:00Z`), e.factor] as TrafficWindow] : []));
  }

  private needCar(): SimVehicleModel {
    if (!this.car) throw new ApiError("invalid_request", "there is no vehicle; set a start point first", 400);
    return this.car;
  }

  private carCall(fn: () => void) {
    try {
      fn();
    } catch (e) {
      if (e instanceof ApiError) throw e;
      throw new ApiError("invalid_request", e instanceof Error ? e.message : String(e), 400);
    }
  }

  private vehicleDict(): SimVehicle {
    const car = this.needCar();
    const position = car.position(this.simMs(), this.windowsMs());
    return { position, speed_kmh: car.speedKmh, itinerary_id: car.itineraryId, state: position.state ?? "parked", origin: { lat: car.origin[1], lon: car.origin[0] }, route: [], t0: null };
  }

  private simPosition(id: string): SimPosition {
    if (this.car && (this.car.itineraryId === id || this.car.itineraryId === null)) return { ...this.car.position(this.simMs(), this.windowsMs()), itinerary_id: id };
    if (!this.travellers.has(id)) throw new ApiError("not_found", "No simulated traveller for this itinerary.", 404);
    const plan = this.requirePlan(id);
    const clock = this.simNow();
    const exact = clock.minutes + (this.paused ? 0 : Math.max(0, ((Date.now() - this.syncedAt) / 60000) * this.speed));
    const day = plan.days.find((d) => d.date === clock.date) ?? plan.days[0];
    const start = plan.start ?? { poi_id: "__start__", lat: 10.0889, lon: 77.0595 };
    const base = { itinerary_id: id, at: formatClock(clock), style: this.travellers.get(id) ?? "punctual", simulated: true as const, minutes_behind: 0 };
    const visits = day?.visits ?? [];
    const first = visits[0];
    if (!first) return { ...base, lat: start.lat, lon: start.lon, status: "finished", poi_id: null, next_poi_id: null, heading: null, speed_kmh: 0 };
    let prev: { lat: number; lon: number; leave: number } = { lat: start.lat, lon: start.lon, leave: toMinutes(first.arrival) - first.travel_minutes };
    if (day.date !== clock.date || exact < prev.leave) {
      return { ...base, lat: start.lat, lon: start.lon, status: "not_started", poi_id: null, next_poi_id: first.poi_id, heading: null, speed_kmh: 0, leg_index: -1, progress: 0 };
    }
    for (const [i, v] of visits.entries()) {
      const arrive = toMinutes(v.arrival);
      if (exact < arrive) {
        const leg = day.route?.legs.find((l) => l.to_poi_id === v.poi_id);
        const line: LonLat[] = leg?.geometry?.coordinates?.length ? (leg.geometry.coordinates as LonLat[]) : [[prev.lon, prev.lat], [v.lon, v.lat]];
        const f = (exact - prev.leave) / Math.max(1, arrive - prev.leave);
        const { point, heading } = alongLine(line, f);
        return { ...base, lat: point[1], lon: point[0], status: "travelling", poi_id: null, next_poi_id: v.poi_id, heading: Math.round(heading),
          speed_kmh: Math.round((v.travel_km / Math.max(1, arrive - prev.leave)) * 60), leg_index: i, progress: Math.round(f * 1000) / 1000, on_road: !!leg?.geometry };
      }
      if (exact < toMinutes(v.departure)) {
        return { ...base, lat: v.lat, lon: v.lon, status: "at_stop", poi_id: v.poi_id, next_poi_id: visits[i + 1]?.poi_id ?? null, heading: null, speed_kmh: 0, leg_index: i, progress: 1 };
      }
      prev = { lat: v.lat, lon: v.lon, leave: toMinutes(v.departure) };
    }
    const last = visits[visits.length - 1];
    return { ...base, lat: last.lat, lon: last.lon, status: "finished", poi_id: last.poi_id, next_poi_id: null, heading: null, speed_kmh: 0 };
  }

  /** Demo alerts (spec 9): one scripted heavy-rain event over the trip's second stop of the day while the demo car
   * drives, so the offline demo shows the alert bar. */
  async getAlerts(itineraryId: string): Promise<Alert[]> {
    await this.wait();
    const plan = this.requirePlan(itineraryId);
    const pos = this.car?.position(this.simMs(), this.windowsMs());
    if (!pos || pos.state === "parked") return [];
    const day = plan.days.find((d) => d.date === this.simNow().date) ?? plan.days[0];
    const stop = day?.visits[1];
    if (!stop) return [];
    const clock = this.simNow();
    const ends = addMinutes(clock, 120);
    return [{
      id: "demo-rain:stop", event_id: "demo-rain", kind: "weather", event_kind: "heavy_rain", severity: 2,
      title: `Heavy rain at ${stop.name}`, detail: `Heavy rain from ${fromMinutes(clock.minutes)} to ${fromMinutes(ends.minutes)} near ${stop.name} (demo event).`,
      where: { lat: stop.lat, lon: stop.lon, name: stop.name, radius_m: 2000 }, starts_in_min: 0, ends_at: `${ends.date}T${fromMinutes(ends.minutes)}`,
      affects: "stop", stop_ids: [stop.poi_id], actions: ["continue", "replan"], proposal_id: null,
    }];
  }

  async watchTrip(itineraryId: string) {
    await this.wait();
    return { watching: [itineraryId] };
  }

  async reroute(body: { itinerary_id: string; from: { lat: number; lon: number }; to_stop_id: string }) {
    await this.wait();
    const plan = this.requirePlan(body.itinerary_id);
    const v = plan.days.flatMap((d) => d.visits).find((x) => x.poi_id === body.to_stop_id);
    if (!v) throw new ApiError("not_found", `Stop ${body.to_stop_id} is not part of this trip.`, 404);
    const leg = straightLeg(body.from, v, v.name);
    return { to_stop_id: v.poi_id, name: v.name, geometry: { type: "LineString" as const, coordinates: leg.line }, distance_m: leg.distance_m, duration_s: leg.duration_s, steps: leg.steps, source: "haversine", warning: null };
  }

  private record(kind: string, message: string, data: Record<string, unknown> = {}) {
    const real = new Date();
    this.log.push({ kind, message, virtual_at: formatClock(this.simNow()), real_at: real.toISOString().slice(0, 19), data });
    if (this.log.length > MAX_LOG) this.log = this.log.slice(-MAX_LOG);
  }

  private simState(): SimState {
    const plan = this.plan();
    const at = formatClock(this.simNow());
    return {
      clock: { now: at, speed: this.speed, paused: this.paused },
      weather: this.events.flatMap((e) => (e.type === "rain" ? [{ date: e.date, from: e.from, to: e.to, condition: e.condition as SimWeatherWindow["condition"] }] : [])),
      traffic: this.events.flatMap((e) => (e.type === "traffic" ? [{ from: e.from, to: e.to, factor: e.factor }] : [])),
      closures: this.events.flatMap((e) => (e.type === "closure" ? [{ id: e.id, poi_id: e.poi_id, from: e.from, to: e.to, reason: e.reason, region: "munnar" }] : [])),
      crowd: this.events.flatMap((e) => (e.type === "crowd" ? [{ id: e.id, poi_id: e.poi_id, from: e.from, to: e.to, level: e.level }] : [])),
      travellers: [...this.travellers].map(([id, style]) => {
        const live = id === plan.itinerary_id ? this.liveFor(plan) : null;
        const stopId = live?.current_poi_id ?? live?.next_poi_id ?? null;
        const stop = stopId ? plan.days.flatMap((d) => d.visits).find((v) => v.poi_id === stopId) : undefined;
        return {
          itinerary_id: id,
          style,
          position: live && stop
            ? { itinerary_id: id, at, style, simulated: true as const, lat: stop.lat, lon: stop.lon,
                status: live.status === "at_stop" ? "at_stop" as const : live.status === "finished" ? "finished" as const : live.status === "before_start" ? "not_started" as const : "travelling" as const,
                poi_id: live.current_poi_id, next_poi_id: live.next_poi_id, minutes_behind: live.minutes_behind }
            : null,
        };
      }),
      vehicle: this.car ? this.vehicleDict() : null,
      log: this.log.map((x) => ({ ...x, data: { ...x.data } })),
    };
  }

  private controlClock(body: SimClockControl) {
    this.simNow(); // bank the time that already ran at the old speed
    if (body.now !== undefined) {
      const parsed = parseClock(body.now);
      if (!parsed) throw new ApiError("invalid_request", "bad datetime, expected YYYY-MM-DDTHH:MM", 400);
      this.clock = parsed;
    }
    if (body.jump_minutes) this.clock = addMinutes(this.simNow(), body.jump_minutes);
    if (body.speed !== undefined) {
      if (!(body.speed > 0 && body.speed <= 3600)) throw new ApiError("invalid_request", "speed must be between 0 and 3600", 400);
      this.speed = body.speed;
    }
    if (body.paused !== undefined) this.paused = body.paused;
    this.syncedAt = Date.now();
    this.record("clock", `clock ${formatClock(this.simNow())} at ${this.speed}x${this.paused ? " (paused)" : ""}`);
  }

  private nextId(prefix: string): string {
    this.ids += 1;
    return `${prefix}-${this.ids}`;
  }

  private async addWeather(date: string, from: string, to: string, condition: string) {
    if (!/^\d{2}:\d{2}$/.test(from) || !/^\d{2}:\d{2}$/.test(to)) throw new ApiError("invalid_request", "Times must look like 11:00.", 422);
    if (to <= from) throw new ApiError("invalid_request", "'to' must be after 'from'", 400);
    this.events.push({ type: "rain", date, from, to, condition });
    this.record("weather", `${condition} on ${date} ${from}-${to}`);
    if (!RAINY.has(condition)) return;
    this.backendOf().simulateWeather("rain");
    this.notify("rain_soon", `Rain expected from ${from}`, `Outdoor stops between ${from} and ${to} may get wet. See the suggested change.`, "warn", null);
    await this.backendOf().check(); // what the monitor would propose on its next check
  }

  private addTraffic(from: string, to: string, factor: number) {
    if (!(factor >= 1 && factor <= 3)) throw new ApiError("invalid_request", "Traffic factor must be between 1 and 3.", 422);
    this.events.push({ type: "traffic", factor, from, to });
    this.trafficFactor = factor;
    this.record("traffic", `traffic x${factor} ${from.slice(11, 16)}-${to.slice(11, 16)}`);
  }

  private addClosure(poiId: string, from: string, to: string, reason: string) {
    if (!poiId) throw new ApiError("invalid_request", "Say which place (poi_id).", 422);
    this.events.push({ type: "closure", id: this.nextId("closure"), poi_id: poiId, from, to, reason });
    const plan = this.plan();
    const info = this.nameOf(plan, poiId);
    this.record("closure", `${info?.name ?? poiId} closed${reason ? ` (${reason})` : ""}`);
    if (!info) return;
    const day = plan.days.find((d) => d.day === info.day);
    if (day && !day.visits.some((v) => v.poi_id === poiId && !v.locked)) return;
    this.notify("closure", `${info.name} is closed`, `${reason || "It is closed"}. See the suggested change.`, "warn", poiId);
    this.backendOf().proposeRemoval(
      "monitor_closure", "closure", [poiId],
      `${info.name} is closed on day ${info.day}${reason ? ` (${reason.toLowerCase()})` : ""}`,
      `${info.name} cannot be visited on day ${info.day}. This takes it out of the day; the other stops keep their order.`,
    );
  }

  private addCrowd(poiId: string, from: string, to: string, level: SimCrowdLevel) {
    if (!poiId) throw new ApiError("invalid_request", "Say which place (poi_id).", 422);
    this.events.push({ type: "crowd", id: this.nextId("crowd"), poi_id: poiId, level, from, to });
    this.record("crowd", `${this.nameOf(this.plan(), poiId)?.name ?? poiId} crowd ${level}`);
  }

  private async runScenario(name: string, itineraryId?: string) {
    if (!MOCK_SCENARIOS.some((x) => x.name === name)) throw new ApiError("not_found", `Unknown scenario: ${name}.`, 404);
    const plan = this.plan();
    if (itineraryId && itineraryId !== plan.itinerary_id) throw new ApiError("not_found", "This trip is not on the server.", 404);
    const day = plan.days[0];
    this.record("scenario", `scenario ${name} started`);
    this.travellers.set(plan.itinerary_id, name === "lingerer_delay" ? "lingerer" : "punctual");
    this.controlClock({ now: `${day.date}T08:00`, speed: 60, paused: this.paused });
    const free = day.visits.filter((v) => !v.locked);

    switch (name as MockScenarioName) {
      case "rain_at_noon":
        await this.addWeather(day.date, "12:00", "15:00", "rain");
        break;
      case "landslide_closure": {
        const target = free[1] ?? free[0];
        if (target) this.addClosure(target.poi_id, `${day.date}T00:00`, `${day.date}T23:59`, "Landslide");
        break;
      }
      case "lingerer_delay":
      case "traffic_jam": {
        const jam = name === "traffic_jam";
        if (jam) this.addTraffic(`${day.date}T08:00`, `${day.date}T20:00`, 1.8);
        this.lateMinutes = jam ? 20 : 45;
        this.notify(
          jam ? "traffic" : "running_late",
          jam ? "Heavy traffic on your route" : `You are ${this.lateMinutes} minutes behind`,
          jam ? "Drives take about 80% longer today." : "You stayed longer than planned at the last stop.",
          "warn",
          null,
        );
        const target = free[free.length - 1];
        if (target) {
          this.backendOf().proposeRemoval(
            "user_delay", "delay", [target.poi_id],
            jam ? `Heavy traffic: you are ${this.lateMinutes} minutes behind on day ${day.day}` : `You are running ${this.lateMinutes} minutes late on day ${day.day}`,
            `Being ${this.lateMinutes} minutes behind leaves no time for ${target.name}. This drops it so the day still ends on time.`,
          );
        }
        break;
      }
    }
  }

  private resetWorld() {
    this.car = null;
    this.events = [];
    this.trafficFactor = 1;
    this.lateMinutes = 0;
    this.travellers.clear();
    this.clock = null;
    this.speed = 1;
    this.paused = true;
    this.log = [];
    this.backendOf().simulateWeather("usual");
    this.record("reset", "world reset");
  }

  async getMonitorStatus(): Promise<MonitorStatus> {
    await this.wait();
    this.monitorTicks += 1;
    return {
      running: true, autorun: true, interval_s: 60, mode: this.mode,
      last_tick_at: new Date().toISOString().slice(0, 19), seconds_since_last_tick: 0,
      last_checked_now: formatClock(this.now()), last_trigger: "loop", last_error: null,
      itineraries_checked: 1, proposals_created: 0, ticks: this.monitorTicks,
    };
  }

  // ----- live tracking -----

  /** Where the traveller is in the plan: from the posted position when there is one, else from the clock. */
  private liveFor(plan: Itinerary): LiveState {
    const now = this.now();
    const base = { itinerary_id: plan.itinerary_id, pending_proposal_id: null };
    const first = plan.days[0];
    const last = plan.days[plan.days.length - 1];
    const day = this.dayOfDate(plan, now.date);

    if (!day) {
      if (!first || now.date < first.date) {
        return { ...base, day: first?.day ?? 1, status: "before_start", current_poi_id: null, next_poi_id: first?.visits[0]?.poi_id ?? null, minutes_behind: 0, eta_next: first?.visits[0]?.arrival ?? null };
      }
      if (now.date > last.date) return { ...base, day: last.day, status: "finished", current_poi_id: null, next_poi_id: null, minutes_behind: 0, eta_next: null };
      const nextDay = plan.days.find((d) => d.date > now.date) ?? last;
      return { ...base, day: nextDay.day, status: "between_days", current_poi_id: null, next_poi_id: nextDay.visits[0]?.poi_id ?? null, minutes_behind: 0, eta_next: null };
    }

    const visits = day.visits;
    if (this.position) return { ...base, ...this.fromPosition(day, now, this.position) };

    const late = this.lateMinutes;
    const planNow = now.minutes - late;
    const eta = (v: Visit | undefined) => (v ? fromMinutes(toMinutes(v.arrival) + late) : null);
    const isFirstDay = day.day === first.day;

    if (visits.length === 0 || planNow < toMinutes(visits[0].arrival)) {
      return { ...base, day: day.day, status: isFirstDay ? "before_start" : "travelling", current_poi_id: null, next_poi_id: visits[0]?.poi_id ?? null, minutes_behind: late, eta_next: eta(visits[0]) };
    }

    for (let i = 0; i < visits.length; i++) {
      const v = visits[i];
      const next = visits[i + 1];
      if (planNow < toMinutes(v.departure)) {
        return { ...base, day: day.day, status: "at_stop", current_poi_id: v.poi_id, next_poi_id: next?.poi_id ?? null, minutes_behind: late, eta_next: eta(next) };
      }
      if (next && planNow < toMinutes(next.arrival)) {
        return { ...base, day: day.day, status: "travelling", current_poi_id: null, next_poi_id: next.poi_id, minutes_behind: late, eta_next: eta(next) };
      }
    }

    const tomorrow = plan.days.find((d) => d.day === day.day + 1);
    return tomorrow
      ? { ...base, day: day.day, status: "between_days", current_poi_id: null, next_poi_id: tomorrow.visits[0]?.poi_id ?? null, minutes_behind: late, eta_next: null }
      : { ...base, day: day.day, status: "finished", current_poi_id: null, next_poi_id: null, minutes_behind: late, eta_next: null };
  }

  private fromPosition(day: Day, now: Clock, at: PositionReport): Omit<LiveState, "itinerary_id" | "pending_proposal_id"> {
    const visits = day.visits;
    const near = visits.findIndex((v) => haversineKm(at, v) <= AT_STOP_KM);

    if (near >= 0) {
      const next = visits[near + 1];
      const behind = Math.max(0, now.minutes - toMinutes(visits[near].departure));
      return { day: day.day, status: "at_stop", current_poi_id: visits[near].poi_id, next_poi_id: next?.poi_id ?? null, minutes_behind: behind, eta_next: next ? fromMinutes(toMinutes(next.arrival) + behind) : null };
    }

    const next = visits.find((v) => toMinutes(v.departure) > now.minutes);
    if (!next) return { day: day.day, status: "finished", current_poi_id: null, next_poi_id: null, minutes_behind: 0, eta_next: null };

    const drive = Math.round(haversineKm(at, next) * ROAD_FACTOR * MIN_PER_KM * this.trafficFactor);
    const arrive = now.minutes + drive;
    return { day: day.day, status: "travelling", current_poi_id: null, next_poi_id: next.poi_id, minutes_behind: arrive - toMinutes(next.arrival), eta_next: fromMinutes(arrive % 1440) };
  }

  async postPosition(itineraryId: string, position: PositionReport): Promise<LiveState> {
    await this.wait();
    const plan = this.requirePlan(itineraryId);
    if (!Number.isFinite(position.lat) || !Number.isFinite(position.lon)) throw new ApiError("validation", "A position needs lat and lon.", 422);
    this.position = { lat: position.lat, lon: position.lon };
    return this.liveFor(plan);
  }

  async getLive(itineraryId: string): Promise<LiveState> {
    await this.wait();
    return this.liveFor(this.requirePlan(itineraryId));
  }

  // ----- check-up, reminders, notifications, push -----

  async getCheckup(itineraryId: string): Promise<CheckupItem[]> {
    await this.wait();
    const plan = this.requirePlan(itineraryId);
    const items: CheckupItem[] = [];

    for (const e of this.events) {
      if (e.type === "closure") {
        const info = this.nameOf(plan, e.poi_id);
        if (info) items.push({ id: `closed_day${info.day}_${e.poi_id}`, severity: "warn", text: `${info.name} is closed on day ${info.day}.`, day: info.day });
      } else if (e.type === "rain") {
        const day = this.dayOfDate(plan, e.date);
        items.push({ id: `rain_${e.date}_${e.from}`, severity: "info", text: `Rain expected${day ? ` on day ${day.day}` : ""}, ${e.from} to ${e.to}.`, day: day?.day ?? null });
      } else if (e.type === "crowd" && e.level === "high") {
        const info = this.nameOf(plan, e.poi_id);
        if (info) items.push({ id: `crowd_day${info.day}_${e.poi_id}`, severity: "info", text: `${info.name} may be crowded on day ${info.day}.`, day: info.day });
      } else if (e.type === "traffic") {
        items.push({ id: `traffic_${e.from}`, severity: "info", text: `Drives are slower than usual (x${e.factor}).`, day: null });
      }
    }

    return items;
  }

  async getNotifications(itineraryId: string, since = 0): Promise<AppNotification[]> {
    await this.wait();
    this.requirePlan(itineraryId);
    return this.notifications.filter((n) => n.id > since).slice(0, MAX_NOTIFICATIONS).map((n) => ({ ...n }));
  }

  async dispatchReminders(monitorToken: string): Promise<DispatchResult> {
    await this.wait();
    if (!monitorToken) throw new ApiError("unauthorized", "Missing or wrong X-Monitor-Token.", 401);
    const plan = this.plan();
    const now = formatClock(this.now());
    const live = this.liveFor(plan);
    const next = live.next_poi_id;
    const info = next ? this.nameOf(plan, next) : null;
    if (!next || !info || this.reminded.has(next)) return { now, count: 0, reminders: [] };

    this.reminded.add(next);
    const message = "Your next stop is coming up.";
    this.notify("leave_now", `Time to leave for ${info.name}`, message, "info", next);
    return {
      now,
      count: 1,
      reminders: [{ kind: "leave_now", key: `leave_now:${info.day}:${next}`, day: info.day, poi_id: next, name: info.name, at: now, message, itinerary_id: plan.itinerary_id, version: plan.version }],
    };
  }

  async getPushKey(): Promise<PushKey> {
    await this.wait();
    throw new ApiError("unavailable", "Push notifications are not set up in demo mode.", 503);
  }

  async subscribePush(subscription: PushSubscriptionBody): Promise<OkResult> {
    await this.wait();
    if (!subscription?.endpoint) throw new ApiError("validation", "The subscription has no endpoint.", 422);
    return { ok: true };
  }

  // ----- plain-language parse and results -----

  async nlParse(text: string): Promise<NlParseResult> {
    await this.wait();
    if (!text || !text.trim()) throw new ApiError("validation", "Write a sentence about your trip first.", 422);
    return parseTripText(text, this.today());
  }

  /** Demo recommendations from the example plan's own suggestion pool; reasons come from the data, and every fifth
   * place is marked as a hidden gem only so the design can be reviewed (the real ranking is Meenakshi's v3 work). */
  async getDiscover(itineraryId: string): Promise<DiscoverItem[]> {
    await this.wait();
    const plan = this.requirePlan(itineraryId);
    const pool = await this.backendOf().suggestions(plan.itinerary_id, 1, 0, undefined, 10);
    return pool.map((s, i) => ({
      poi_id: s.poi_id,
      name: s.name,
      category: s.category,
      reasons: [s.reason, s.estimates.length ? "Some details are estimates." : ""].filter(Boolean),
      badges: s.flags
        .map((f) => {
          const text = FLAG_TEXT[f.code];
          if (!text) return null;
          const level: "ok" | "warn" = f.code === "rain_risk" || f.code === "closes_soon" ? "warn" : "ok";
          return { kind: f.code, text, level };
        })
        .filter((b): b is { kind: string; text: string; level: "ok" | "warn" } => b !== null)
        .slice(0, 2),
      source: (i % 5 === 4 ? "internet" : "similar") as "internet" | "similar",
      in_trip: false,
      hidden_gem: i % 5 === 4,
      day: s.slot.day,
    }));
  }

  /** Demo place details: only what the example plan knows (name, position, category) plus clearly marked example
   * hours and the official Kerala Tourism site; phone, rating and fee stay unknown. Flagged "demo_data" so the
   * "unverified" tag shows. No real contact details are invented. */
  private placeRefreshed = new Map<string, number>();

  /** Spec 11 demo budget: 312 of 700 this month, or used up with `placesPaused`. */
  private placesBudget(): PlacesBudget {
    const used = this.options.placesPaused ? 700 : 312;
    return {
      month: deviceNow().date.slice(0, 7), days_left: 20, paused: !!this.options.placesPaused,
      reason: this.options.placesPaused ? "budget_paused" : null,
      tiers: [
        { tier: "high", label: "Enterprise (hours, rating, contact)", used, cap: 700, free_quota: 1000, today: 4, day_cap: 47 },
        { tier: "mid", label: "Pro (status, name, Maps link)", used: 0, cap: 3500, free_quota: 5000, today: 0, day_cap: 234 },
        { tier: "low", label: "Essentials (location, address)", used: 0, cap: 8000, free_quota: 10000, today: 0, day_cap: 534 },
      ],
    };
  }

  private placeRefreshState(poiId: string): PlaceRefreshState {
    if (this.options.placesPaused) return { state: "paused", reason: "budget_paused", retry_in_min: null };
    const last = this.placeRefreshed.get(poiId);
    if (last !== undefined && Date.now() - last < 60 * 60000) {
      return { state: "rate_limited", reason: "rate_limited", retry_in_min: Math.ceil((60 * 60000 - (Date.now() - last)) / 60000) };
    }
    return { state: "ready", reason: null, retry_in_min: null };
  }

  async getPlacesBudget(): Promise<PlacesBudget> {
    await this.wait();
    return this.placesBudget();
  }

  /** "Refresh details" in the demo: no real lookup; it marks the example details as checked now, once an hour. */
  async refreshPlace(poiId: string): Promise<PlaceDetails> {
    const before = await this.getPlace(poiId);
    const state = this.placeRefreshState(poiId);
    if (state.reason) return { ...before, refused: state.reason };
    this.placeRefreshed.set(poiId, Date.now());
    const at = stampOf(this.now());
    const provenance = Object.fromEntries(Object.entries(before.place.provenance).map(([k, v]) => [k, { ...v, fetched_at: at, stale: false }]));
    const place = { ...before.place, provenance, fetched_at: at };
    return { ...before, place, stale: false, refused: null, refresh: this.placeRefreshState(poiId) };
  }

  async getPlace(poiId: string): Promise<PlaceDetails> {
    await this.wait();
    const visit = this.plan().days.flatMap((d) => d.visits).find((v) => v.poi_id === poiId);
    if (!visit) throw new ApiError("not_found", `Place ${poiId} not found.`, 404);
    const at = `${this.plan().days[0]?.date ?? deviceNow().date}T08:00:00`;
    const demo = { source: "demo", fetched_at: at, confidence: "source" };
    const days = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"] as const;
    const place = {
      id: poiId, name: visit.name, lat: visit.lat, lon: visit.lon, names_alt: [], address: null,
      category: visit.category, subcategory: null, phone: null, website: "https://www.keralatourism.org",
      opening_hours: { periods: days.map((day) => ({ day, open: visit.arrival < "09:00" ? visit.arrival : "09:00", close: "17:30" })), open_now: null, special_days: [], text: [] },
      entry_fee: null, booking: null, rating: null, rating_count: null, price_level: null, status: "OPERATIONAL",
      maps_url: null, tags: [], safety: null, accessibility: null, monsoon_risk: visit.outdoor ? "medium" : null,
      source_ids: {}, provenance: { name: demo, website: demo, opening_hours: demo, status: demo, category: { ...demo, confidence: "rule" } } as Record<string, Provenance>,
      conflicts: [], match_log: [], requires_verification: true, verification_reasons: ["demo_data"], completeness: 0.4, fetched_at: at,
    };
    // Spec 11 fixture: the second stop's hours are old ("may be out of date") until refreshed.
    const second = this.plan().days[0]?.visits[1]?.poi_id === poiId && !this.placeRefreshed.has(poiId);
    if (second) {
      const old = `${addMinutes({ date: at.slice(0, 10), minutes: 8 * 60 }, -9 * 1440).date}T08:00:00`;
      place.provenance = { ...place.provenance, opening_hours: { ...demo, fetched_at: old, stale: true } };
    }
    const fetched = this.placeRefreshed.has(poiId) ? stampOf(this.now()) : at;
    if (this.placeRefreshed.has(poiId)) {
      place.provenance = Object.fromEntries(Object.entries(place.provenance).map(([k, v]) => [k, { ...v, fetched_at: fetched }]));
    }
    return { place, stale: second, enrichment: "base_only", cache: "hit", fetched_at: fetched, expires_at: null,
             refresh: this.placeRefreshState(poiId), budget: this.placesBudget(), attribution: null };
  }

  async getPlaceReview(): Promise<PlaceReviewItem[]> {
    await this.wait();
    const first = this.plan().days[0]?.visits[0];
    if (!first) return [];
    const details = await this.getPlace(first.poi_id);
    return [{ ...details, poi_id: first.poi_id, raw: [], reviews: [] }];
  }

  async reviewPlace(poiId: string, body: { action: "approve" | "edit"; fields?: Record<string, unknown> }, token: string): Promise<PlaceDetails> {
    await this.wait();
    if (!token) throw new ApiError("unauthorized", "Missing or wrong X-Monitor-Token.", 401);
    const details = await this.getPlace(poiId);
    return { ...details, place: { ...details.place, ...(body.fields ?? {}), requires_verification: false, verification_reasons: [] } };
  }

  /** Demo place search: searches planned & suggested places plus a sample importable entry, capped at 8. */
  async searchPlaces(q: string, _lat?: number, _lon?: number): Promise<PlaceSearchResponse> {
    await this.wait();
    const query = q.trim();
    if (!query) throw new ApiError("validation", "Query parameter 'q' must not be empty.", 422);
    const needle = query.toLowerCase();
    const pool = await this.backendOf().suggestions(this.plan().itinerary_id, 1, 0, undefined, 12);
    const candidates: PlaceSearchItem[] = [
      ...this.plan().days.flatMap((d) =>
        d.visits.map((v) => ({
          google_place_id: null,
          poi_key: v.poi_id,
          name: v.name,
          lat: v.lat,
          lon: v.lon,
          rating: null,
          rating_count: null,
          types: [v.category],
        })),
      ),
      ...pool.map((s) => ({
        google_place_id: `ChIJ_demo_${s.poi_id}`,
        poi_key: s.poi_id,
        name: s.name,
        lat: null,
        lon: null,
        rating: null,
        rating_count: null,
        types: [s.category],
      })),
    ];
    const seen = new Set<string>();
    const results = candidates
      .filter((item) => {
        const key = item.poi_key ?? item.google_place_id ?? item.name;
        if (seen.has(key)) return false;
        seen.add(key);
        return item.name.toLowerCase().includes(needle) || item.types.some((t) => t.toLowerCase().includes(needle));
      })
      .slice(0, 8);
    return { results, source: "local" };
  }

  /** Demo provisional import: idempotent by google_place_id and lists defaulted fields. */
  async importPlace(googlePlaceId: string, region = "munnar"): Promise<PlaceImportResponse> {
    await this.wait();
    const gpId = googlePlaceId.trim();
    if (!gpId) throw new ApiError("validation", "google_place_id must not be empty.", 422);
    const cached = this.importedPlaces.get(gpId);
    if (cached) return cached;
    const poiKey = `gp:${gpId}`;
    const res: PlaceImportResponse = {
      poi: {
        poi_key: poiKey,
        poi_id: poiKey,
        region,
        name: gpId.startsWith("ChIJ_demo_") ? `Imported ${gpId.replace("ChIJ_demo_", "")}` : "Demo Imported Place",
        category: "nature",
        latitude: 10.0889,
        longitude: 77.0595,
        google_place_id: gpId,
        sources: ["google"],
        opening_hours: "09:00-17:00",
        visit_duration_minutes: 60,
        entry_cost: 0,
        confidence: "provisional",
      },
      confidence: "provisional",
      defaulted: ["opening_hours", "visit_duration_minutes", "entry_cost"],
    };
    this.importedPlaces.set(gpId, res);
    return res;
  }

  /** Demo insights: seasonal hazard/demand only; missing ratings and learned counts are omitted (never 0). */
  async getPlaceInsights(poiKey: string): Promise<PlaceInsights> {
    await this.wait();
    const visit = this.plan().days.flatMap((d) => d.visits).find((v) => v.poi_id === poiKey);
    const imported = [...this.importedPlaces.values()].find((x) => x.poi.poi_key === poiKey || x.poi.poi_id === poiKey);
    if (!visit && !imported) throw new ApiError("not_found", `Place '${poiKey}' not found.`, 404);
    const outdoor = visit ? visit.outdoor : true;
    return {
      source: "web",
      fetched_at: `${this.plan().days[0]?.date ?? deviceNow().date}T08:00:00`,
      season: [
        { month: 7, demand_index: 0.25 },
        { month: 12, demand_index: 0.95 },
      ],
      hazard: [
        { month: 7, level: outdoor ? "high" : "low" },
        { month: 12, level: "low" },
      ],
    };
  }

  async getLearningSummary(): Promise<LearningSummary> {
    await this.wait();
    return { trips: 1, events: this.notifications.length + this.log.length, simulated_share: 1, last_run: null };
  }

  async getHealth(): Promise<Health> {
    await this.wait();
    return { status: "ok", recommender_mode: "canned", weather_mode: "mock", itinerary_store: "memory (this device)", itinerary_store_warning: null };
  }

  async getResults(): Promise<Results> {
    await this.wait();
    return {
      generated_at: "2026-12-06T10:00:00",
      placeholder: true,
      note: "Example values from the contract; the evaluation has not been run in demo mode.",
      headlines: { repair_feasible_pct: 0, repair_stability_pct: 0, scratch_stability_pct: 0 },
      recommender: { example_metric: 0.0, cases: 40 },
      scheduler: { example_metric: 0.0 },
    };
  }
}
