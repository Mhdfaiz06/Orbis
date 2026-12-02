// Offline answers for every v2 runtime endpoint (docs/API_V2.md sections 2-7), for `?mock=1`. Shapes follow the
// contract's examples. A tiny simulator keeps a virtual clock, injected events and scripted scenario runs; runs
// advance one step each time they are read (the app polls every 2 s), so there are no timers and every run plays
// out the same way. Scenario proposals go into MockBackend's normal proposal list, so Apply, Decline and Undo work.
import { fromMinutes, toMinutes } from "./format";
import type { MockBackend } from "./mock";
import { parseTripText } from "./nlParse";
import { ApiError, type RuntimeApi } from "./runtimeApi";
import type {
  AppNotification,
  Capabilities,
  CheckupItem,
  Day,
  FeatureName,
  Health,
  Itinerary,
  LiveState,
  ModeRequest,
  ModeState,
  NlParseResult,
  OkResult,
  PositionReport,
  PushKey,
  PushSubscriptionBody,
  Results,
  ScenarioName,
  ScenarioRun,
  ScenarioStart,
  SimClock,
  SimEvent,
  SimEventResult,
  Visit,
} from "./types";

export const FEATURES: FeatureName[] = [
  "mode", "sim", "live", "reminders", "push", "checkup", "nl_parse", "results", "split", "traffic_google", "groups", "agent",
];

/** `?mock=1`: every feature on. */
export const ALL_FEATURES_ON: Capabilities = {
  version: 2,
  features: Object.fromEntries(FEATURES.map((f) => [f, true])) as Record<FeatureName, boolean>,
};

export const MOCK_SCENARIOS: ScenarioName[] = ["landslide_closure", "lingerer_delay", "rain_at_noon", "traffic_jam"];

/** Run steps: the scenario's event fires on EVENT_STEP, the run finishes on LAST_STEP. */
export const EVENT_STEP = 2;
export const LAST_STEP = 6;
const STEP_MINUTES = 30; // virtual minutes per step at speed 10
const AT_STOP_KM = 0.3;
const ROAD_FACTOR = 1.4;
const MIN_PER_KM = 1.8;
const MAX_NOTIFICATIONS = 50;

const SIM_ONLY = "This only works in Simulation mode.";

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

function haversineKm(a: { lat: number; lon: number }, b: { lat: number; lon: number }): number {
  const rad = Math.PI / 180;
  const h =
    Math.sin(((b.lat - a.lat) * rad) / 2) ** 2 +
    Math.cos(a.lat * rad) * Math.cos(b.lat * rad) * Math.sin(((b.lon - a.lon) * rad) / 2) ** 2;
  return 2 * 6371 * Math.asin(Math.sqrt(h));
}

// ---------- the mock ----------

interface RunState {
  run: ScenarioRun;
  name: ScenarioName;
  itineraryId: string;
  step: number;
  stepMinutes: number;
  paused: boolean;
  proposalIds: string[];
}

export interface MockRuntimeOptions {
  /** YYYY-MM-DD used by nlParse to add a missing year; default: the device's date. */
  today?: string;
  /** Delay per call in ms (default 60); tests pass 0. */
  latencyMs?: number;
}

export class MockRuntime implements RuntimeApi {
  private mode: ModeState["mode"] = "sim";
  private aiWanted: ModeState["ai_wanted"] = "offline";
  private clock: Clock | null = null;
  private events: SimEvent[] = [];
  private trafficFactor = 1;
  private lateMinutes = 0;
  private position: PositionReport | null = null;
  private readonly runs = new Map<string, RunState>();
  private runCount = 0;
  private readonly notifications: AppNotification[] = [];
  private readonly reminded = new Set<string>();

  /** `backendOf` returns the MockBackend holding the current plan (the app makes a new one per plan). */
  constructor(
    private readonly backendOf: () => MockBackend,
    private readonly options: MockRuntimeOptions = {},
  ) {}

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

  private requireSim() {
    if (this.mode !== "sim") throw new ApiError("conflict", SIM_ONLY, 409);
  }

  private now(): Clock {
    if (this.mode === "live") return deviceNow();
    if (!this.clock) this.clock = { date: this.plan().days[0]?.date ?? deviceNow().date, minutes: 9 * 60 };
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
    this.clearInjected();
    for (const state of this.runs.values()) if (!state.run.finished) this.finish(state);
    this.position = null;
    return this.modeState();
  }

  private clearInjected() {
    this.events = [];
    this.trafficFactor = 1;
    this.lateMinutes = 0;
    this.backendOf().simulateWeather("usual");
  }

  // ----- simulation -----

  async simClock(): Promise<SimClock> {
    await this.wait();
    this.requireSim();
    return { now: formatClock(this.now()) };
  }

  async setSimClock(now: string): Promise<SimClock> {
    await this.wait();
    this.requireSim();
    const parsed = parseClock(now);
    if (!parsed) throw new ApiError("validation", "Time must look like 2026-12-19T11:30:00.", 422);
    this.clock = parsed;
    return { now: formatClock(parsed) };
  }

  async postSimEvent(event: SimEvent): Promise<SimEventResult> {
    await this.wait();
    this.requireSim();
    this.inject(event);
    return { ok: true, active: this.events.length };
  }

  private inject(event: SimEvent) {
    switch (event.type) {
      case "clear":
        this.clearInjected();
        return;
      case "rain":
        this.backendOf().simulateWeather("rain");
        break;
      case "traffic":
        if (!(event.factor > 0)) throw new ApiError("validation", "Traffic factor must be above zero.", 422);
        this.trafficFactor = event.factor;
        break;
      case "closure":
      case "crowd":
        if (!event.poi_id) throw new ApiError("validation", "Say which place (poi_id).", 422);
        break;
      default:
        throw new ApiError("conflict", "Unknown event type.", 409);
    }
    this.events.push(event);
  }

  async listScenarios(): Promise<string[]> {
    await this.wait();
    this.requireSim();
    return [...MOCK_SCENARIOS];
  }

  async startScenario(name: string, body: ScenarioStart): Promise<ScenarioRun> {
    await this.wait();
    this.requireSim();
    if (!MOCK_SCENARIOS.includes(name as ScenarioName)) throw new ApiError("not_found", `No scenario called ${name}.`, 404);
    const plan = this.requirePlan(body.itinerary_id);

    for (const state of this.runs.values()) if (!state.run.finished) this.finish(state);
    this.clearInjected();
    this.clock = { date: plan.days[0].date, minutes: 9 * 60 + 30 }; // shifted to the trip's first day
    const speed = body.speed && body.speed > 0 ? body.speed : 10;
    this.runCount += 1;
    const state: RunState = {
      run: { run_id: `run_${this.runCount}`, now: formatClock(this.clock), finished: false, events: 0, proposals: 0, accepted: 0, declined: 0, summary: null },
      name: name as ScenarioName,
      itineraryId: plan.itinerary_id,
      step: 0,
      stepMinutes: Math.min(120, Math.max(5, Math.round((STEP_MINUTES * speed) / 10))),
      paused: false,
      proposalIds: [],
    };
    this.runs.set(state.run.run_id, state);
    return { ...state.run };
  }

  private runOf(runId: string): RunState {
    const state = this.runs.get(runId);
    if (!state) throw new ApiError("not_found", "This simulation run does not exist.", 404);
    return state;
  }

  async pauseRun(runId: string): Promise<ScenarioRun> {
    await this.wait();
    this.requireSim();
    const state = this.runOf(runId);
    if (!state.run.finished) state.paused = true;
    return this.snapshot(state);
  }

  async resumeRun(runId: string): Promise<ScenarioRun> {
    await this.wait();
    this.requireSim();
    const state = this.runOf(runId);
    state.paused = false;
    return this.snapshot(state);
  }

  async stopRun(runId: string): Promise<ScenarioRun> {
    await this.wait();
    this.requireSim();
    const state = this.runOf(runId);
    if (!state.run.finished) this.finish(state);
    return this.snapshot(state);
  }

  /** Reading a running, unpaused run advances it one step. */
  async getRun(runId: string): Promise<ScenarioRun> {
    await this.wait();
    const state = this.runOf(runId);
    if (!state.run.finished && !state.paused && this.mode === "sim") await this.step(state);
    return this.snapshot(state);
  }

  private snapshot(state: RunState): ScenarioRun {
    const backend = this.backendOf();
    const statuses = state.proposalIds.map((id) => backend.proposalStatus(id));
    state.run.accepted = statuses.filter((s) => s === "accepted").length;
    state.run.declined = statuses.filter((s) => s === "declined").length;
    return { ...state.run, summary: state.run.summary ? { ...state.run.summary } : null };
  }

  private async step(state: RunState) {
    this.clock = addMinutes(this.now(), state.stepMinutes);
    state.step += 1;
    state.run.now = formatClock(this.clock);

    if (state.step === 1) {
      const next = this.liveFor(this.plan()).next_poi_id;
      const info = next ? this.nameOf(this.plan(), next) : null;
      if (info) this.notify("leave_now", `Time to leave for ${info.name}`, "Your next stop is coming up.", "info", next);
    }

    if (state.step === EVENT_STEP) await this.fire(state);
    if (state.step >= LAST_STEP) this.finish(state);
  }

  private async fire(state: RunState) {
    const plan = this.plan();
    const day = plan.days[0];
    const free = day.visits.filter((v) => !v.locked);
    const backend = this.backendOf();
    let proposalId: string | null = null;

    switch (state.name) {
      case "rain_at_noon": {
        this.inject({ type: "rain", date: day.date, from: "11:00", to: "14:00" });
        this.notify("rain_soon", "Rain expected around noon", "Outdoor stops between 11:00 and 14:00 may get wet. See the suggested change.", "warn", null);
        proposalId = (await backend.check())?.id ?? null;
        break;
      }
      case "landslide_closure": {
        const target = free[1] ?? free[0];
        if (!target) break;
        this.inject({ type: "closure", poi_id: target.poi_id, from: `${day.date}T00:00:00`, to: `${day.date}T23:59:00`, reason: "Landslide" });
        this.notify("closure", `${target.name} is closed today`, "A landslide blocked the road. See the suggested change.", "warn", target.poi_id);
        proposalId = backend.proposeRemoval(
          "monitor_closure", "closure", [target.poi_id],
          `${target.name} is closed today (landslide)`,
          `${target.name} cannot be reached today because a landslide blocked the road. This takes it out of day ${day.day}; the other stops keep their order.`,
        )?.id ?? null;
        break;
      }
      case "lingerer_delay":
      case "traffic_jam": {
        const target = free[free.length - 1];
        const jam = state.name === "traffic_jam";
        if (jam) this.inject({ type: "traffic", factor: 1.8, from: `${day.date}T08:00:00`, to: `${day.date}T20:00:00` });
        this.lateMinutes = jam ? 20 : 45;
        this.notify(
          jam ? "traffic" : "running_late",
          jam ? "Heavy traffic on your route" : `You are ${this.lateMinutes} minutes behind`,
          jam ? "Drives take about 80% longer today." : "You stayed longer than planned at the last stop.",
          "warn",
          null,
        );
        if (!target) break;
        proposalId = backend.proposeRemoval(
          "user_delay", "delay", [target.poi_id],
          jam ? `Heavy traffic: you are ${this.lateMinutes} minutes behind on day ${day.day}` : `You are running ${this.lateMinutes} minutes late on day ${day.day}`,
          `Being ${this.lateMinutes} minutes behind leaves no time for ${target.name}. This drops it so the day still ends on time.`,
        )?.id ?? null;
        break;
      }
    }

    state.run.events += 1;
    if (proposalId && !state.proposalIds.includes(proposalId)) {
      state.proposalIds.push(proposalId);
      state.run.proposals = state.proposalIds.length;
    }
  }

  private finish(state: RunState) {
    const plan = this.plan();
    const day = plan.days[0];
    const now = this.now();
    const done = day.visits.filter((v) => day.date < now.date || (day.date === now.date && toMinutes(v.departure) + this.lateMinutes <= now.minutes));
    const left = day.visits.length - done.length;
    state.run.finished = true;
    state.paused = false;
    state.run.summary = { stops_visited: done.length, stops_left_that_day: left, day_complete: left === 0 };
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

  async dispatchReminders(monitorToken: string): Promise<AppNotification[]> {
    await this.wait();
    if (!monitorToken) throw new ApiError("unauthorized", "The monitor token is missing or wrong.", 401);
    const plan = this.plan();
    const next = this.liveFor(plan).next_poi_id;
    const info = next ? this.nameOf(plan, next) : null;
    if (!next || !info || this.reminded.has(next)) return [];

    this.reminded.add(next);
    this.notify("leave_now", `Time to leave for ${info.name}`, "Your next stop is coming up.", "info", next);
    return [{ ...this.notifications[this.notifications.length - 1] }];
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
      recommender: { example_metric: 0.0, cases: 40 },
      scheduler: { example_metric: 0.0 },
    };
  }
}
