// Mock mode (?mock=1, or offered when the backend is unreachable): the real
// 3-day Munnar response saved by the backend tests (docs/examples), plus an
// in-memory stand-in for the v1 edit API (docs/v1/V1_API_AND_DATA.md section 2)
// so every edit flow works offline. Times after an edit are re-computed here with
// simple estimates; they are not the scheduler's.
import example from "../docs/examples/plan_response_munnar_3day.json";
import { ConflictError, PlannerError, type EditBackend } from "./api";
import { diffItineraries } from "./editor/diff";
import { fromMinutes, toMinutes } from "./format";
import { CANDIDATES, PLAN_META, type MockPoi } from "./mockData";
import { skyOfHour, type WeatherReply } from "./weatherView";
import { HEAVY_MM, isFogHour, isRainHour, mockDays, overlapping, windows, windowText, type MockWeather } from "./mockWeather";
import type {
  ConditionFlag,
  ConditionsReport,
  Day,
  DelayReport,
  DelayResult,
  HourWeather,
  Impact,
  ImpactKind,
  EditRequest,
  EditResponse,
  Itinerary,
  Leg,
  PlanResponse,
  PoiSummary,
  Proposal,
  ProposalStatus,
  RemoveReason,
  StopConditions,
  StopConditionsOut,
  Suggestion,
  VersionInfo,
  VersionSource,
  Violation,
  Visit,
} from "./types";

export const MOCK_PLAN = example as unknown as PlanResponse;

export const MOCK_POIS: PoiSummary[] = MOCK_PLAN.itinerary.days
  .flatMap((d) => d.visits)
  .map((v) => ({ poi_id: v.poi_id, name: v.name, category: v.category }));

export function mockRequested(): boolean {
  return new URLSearchParams(window.location.search).get("mock") === "1";
}

// ---------- estimates used only by the mock ----------

const DAY_START = "09:00";
const DAY_END = "18:00";
const ROAD_FACTOR = 1.4; // road km per straight-line km
const MIN_PER_KM = 1.8; // hill roads, about 33 km/h
const SUGGEST_MAX_EXTRA_MINUTES = 25;
const LATENCY_MS = 120;

function haversineKm(a: { lat: number; lon: number }, b: { lat: number; lon: number }): number {
  const rad = Math.PI / 180;
  const dLat = (b.lat - a.lat) * rad;
  const dLon = (b.lon - a.lon) * rad;
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(a.lat * rad) * Math.cos(b.lat * rad) * Math.sin(dLon / 2) ** 2;
  return 2 * 6371 * Math.asin(Math.sqrt(h));
}

const clone = <T,>(value: T): T => JSON.parse(JSON.stringify(value)) as T;
const sleep = (ms: number) => new Promise((resolve) => window.setTimeout(resolve, ms));

interface Meta {
  opens: string;
  closes: string;
  flags: ConditionFlag[];
  default_stay: number;
}

const POOL = new Map(CANDIDATES.map((p) => [p.poi_id, p]));

function metaOf(poiId: string, stay: number): Meta {
  const candidate = POOL.get(poiId);
  if (candidate) return { opens: candidate.opens, closes: candidate.closes, flags: candidate.flags, default_stay: candidate.stay };
  const known = PLAN_META[poiId];
  return { opens: known?.opens ?? "06:00", closes: known?.closes ?? "18:30", flags: known?.flags ?? [], default_stay: stay };
}

function conditionsFor(visit: Visit): StopConditions {
  const meta = metaOf(visit.poi_id, visit.stay_minutes);
  const closesSoon = toMinutes(meta.closes) - toMinutes(visit.departure) <= 30;
  return {
    status: closesSoon ? "closes_soon" : "open",
    opens: meta.opens,
    closes: meta.closes,
    flags: meta.flags,
    queue_minutes: 0,
    hours_source: "estimate",
  };
}

function visitFromPoi(poi: MockPoi): Visit {
  return {
    poi_id: poi.poi_id,
    name: poi.name,
    category: poi.category,
    lat: poi.lat,
    lon: poi.lon,
    arrival: "00:00",
    departure: "00:00",
    stay_minutes: poi.stay,
    travel_minutes: 0,
    travel_km: 0,
    waiting_minutes: 0,
    entry_cost: poi.entry_cost,
    entry_cost_known: poi.entry_cost_known,
    indoor: poi.indoor,
    outdoor: !poi.indoor,
    mandatory: false,
    locked: false,
    status: "planned",
    recommendation_score: Math.round(poi.rank * 10),
    reason: "You added this place.",
    added_by: "user",
    notes: null,
  };
}

/** Road legs from the saved plan, so unchanged pairs keep their real OSRM times. */
const KNOWN_LEGS = new Map<string, Leg>();
for (const day of MOCK_PLAN.itinerary.days) {
  for (const leg of day.route?.legs ?? []) KNOWN_LEGS.set(`${leg.from_poi_id}>${leg.to_poi_id}`, leg);
}

function leg(from: { poi_id: string; lat: number; lon: number }, to: Visit): Leg {
  const known = KNOWN_LEGS.get(`${from.poi_id}>${to.poi_id}`);
  if (known) return known;
  const roadKm = haversineKm(from, to) * ROAD_FACTOR;
  return { from_poi_id: from.poi_id, to_poi_id: to.poi_id, minutes: Math.max(3, Math.round(roadKm * MIN_PER_KM)), km: Math.round(roadKm * 100) / 100 };
}

/** "Replan from here": the first `keep` visits stay as they are (done); the rest leave `origin` no earlier than `from`
 * (minutes since midnight). */
interface FromHere {
  keep: number;
  from: number;
  origin: { poi_id: string; lat: number; lon: number } | null;
}

let minutesNow: () => number = () => {
  const d = new Date();
  return d.getHours() * 60 + d.getMinutes() + 1;
};

/** The demo's "now" in minutes since midnight (MockRuntime points this at its simulated clock). */
export function setMockClock(fn: () => number): void {
  minutesNow = fn;
}

function mockMinutesNow(): number {
  return minutesNow();
}

/** Re-time one day from the start point: drive, wait for opening, skip the lunch hour. Returns the violations. */
function retimeDay(itinerary: Itinerary, day: Day, here?: FromHere): Violation[] {
  const start = itinerary.start ?? { poi_id: "__start__", lat: 10.0889, lon: 77.0595 };
  const violations: Violation[] = [];
  const legs: Leg[] = [];
  let previous: { poi_id: string; lat: number; lon: number } = start;
  let clock = toMinutes(DAY_START);
  const lunch = day.breaks.find((b) => b.type === "lunch");

  for (const [i, visit] of day.visits.entries()) {
    if (here && i < here.keep) {
      legs.push(leg(previous, visit));
      previous = visit;
      clock = toMinutes(visit.departure);
      continue;
    }
    if (here && i === here.keep) {
      clock = Math.max(clock, here.from);
      if (here.origin) previous = here.origin;
    }
    const l = leg(previous, visit);
    legs.push(l);
    const meta = metaOf(visit.poi_id, visit.stay_minutes);
    let arrive = clock + l.minutes;
    let wait = 0;
    const pinned = (visit as Visit & { pinned_arrival?: string }).pinned_arrival;
    if (pinned && toMinutes(pinned) > arrive) {
      wait = toMinutes(pinned) - arrive;
      arrive = toMinutes(pinned);
    }

    if (arrive < toMinutes(meta.opens)) {
      wait = toMinutes(meta.opens) - arrive;
      arrive += wait;
    }

    if (lunch && arrive < toMinutes(lunch.end) && arrive + visit.stay_minutes > toMinutes(lunch.start)) {
      wait += toMinutes(lunch.end) - arrive;
      arrive = toMinutes(lunch.end);
    }

    const depart = arrive + visit.stay_minutes;
    visit.travel_minutes = l.minutes;
    visit.travel_km = l.km;
    visit.waiting_minutes = lunch && arrive === toMinutes(lunch.end) ? 0 : wait;
    visit.arrival = fromMinutes(arrive);
    visit.departure = fromMinutes(depart);
    visit.conditions = conditionsFor(visit);

    if (arrive >= toMinutes(meta.closes)) {
      violations.push({
        code: "closes_before_arrival",
        poi_id: visit.poi_id,
        day: day.day,
        minutes_over: arrive - toMinutes(meta.closes),
        message: `${visit.name} closes ${meta.closes}, you would arrive ${visit.arrival}`,
        fixes: ["move_earlier", "remove_stop"],
      });
    } else if (depart > toMinutes(meta.closes)) {
      violations.push({
        code: "closes_before_arrival",
        poi_id: visit.poi_id,
        day: day.day,
        minutes_over: depart - toMinutes(meta.closes),
        message: `${visit.name} closes ${meta.closes}, the visit would end ${visit.departure}`,
        fixes: ["move_earlier", "remove_stop"],
      });
    }

    clock = depart;
    previous = visit;
  }

  const last = day.visits[day.visits.length - 1];
  if (last && toMinutes(last.departure) > toMinutes(DAY_END)) {
    const over = toMinutes(last.departure) - toMinutes(DAY_END);
    violations.push({
      code: "day_window_exceeded",
      poi_id: last.poi_id,
      day: day.day,
      minutes_over: over,
      message: `Day ${day.day} would end ${last.departure}, ${over} min after ${DAY_END}`,
      fixes: ["remove_stop", "move_stop"],
    });
  }

  // Straight lines between stops: labelled "estimated" on the map.
  day.route = {
    geometry: { type: "LineString", coordinates: [start, ...day.visits].map((p) => [p.lon, p.lat] as [number, number]) },
    legs,
    source: "haversine",
  };

  return violations;
}

function retotal(itinerary: Itinerary) {
  for (const day of itinerary.days) {
    day.totals = {
      cost: day.visits.reduce((n, v) => n + (v.entry_cost_known ? v.entry_cost : 0), 0),
      distance_km: Math.round(day.visits.reduce((n, v) => n + v.travel_km, 0) * 100) / 100,
      travel_minutes: day.visits.reduce((n, v) => n + v.travel_minutes, 0),
      unknown_cost_visits: day.visits.filter((v) => !v.entry_cost_known).length,
    };
  }
  itinerary.totals = {
    cost: itinerary.days.reduce((n, d) => n + d.totals.cost, 0),
    distance_km: Math.round(itinerary.days.reduce((n, d) => n + d.totals.distance_km, 0) * 100) / 100,
    travel_minutes: itinerary.days.reduce((n, d) => n + d.totals.travel_minutes, 0),
    unknown_cost_visits: itinerary.days.reduce((n, d) => n + d.totals.unknown_cost_visits, 0),
  };
}

function dayOf(itinerary: Itinerary, n: number | undefined): Day {
  const day = itinerary.days.find((d) => d.day === n);
  if (!day) throw new PlannerError(`There is no day ${n} in this trip.`, "input");
  return day;
}

function findVisit(itinerary: Itinerary, poiId: string | undefined): { day: Day; index: number; visit: Visit } {
  for (const day of itinerary.days) {
    const index = day.visits.findIndex((v) => v.poi_id === poiId);
    if (index >= 0) return { day, index, visit: day.visits[index] };
  }
  throw new PlannerError("This stop is not in the trip any more.", "input");
}

const REASON_TEXT: Record<RemoveReason, string> = {
  not_interested: "not interested",
  too_far: "too far",
  too_expensive: "too expensive",
  been_there: "been there",
  too_crowded: "too crowded",
  other: "other",
};

// ---------- conditions (section 2.5) ----------

/** Flag codes the conditions route may send; mock-only codes such as rain_ok are left out. */
const CONTRACT_CODES = new Set(["peak", "quiet", "rain_risk", "fog_risk", "off_season", "holiday_crowd", "queue", "closed", "seasonal_closure"]);

const hoursText = (hours: HourWeather[]) => windows(hours.map((h) => h.hour)).map(windowText).join(", ");

function stopReport(visit: Visit, day: number, hours: HourWeather[]): StopConditionsOut {
  const base = conditionsFor(visit);
  const flags = base.flags.filter((f) => CONTRACT_CODES.has(f.code));
  const wet = visit.outdoor ? overlapping(hours, visit.arrival, visit.departure).filter(isRainHour) : [];
  if (wet.length > 0) {
    const heavy = wet.some((h) => (h.mm ?? 0) >= HEAVY_MM);
    const pop = Math.max(...wet.map((h) => h.pop ?? 0));
    flags.push({ code: "rain_risk", level: heavy ? "high" : "medium", detail: `Rain likely ${hoursText(wet)} (${pop}%)`, source: "mock" });
  }
  const foggy = visit.category === "viewpoint" ? overlapping(hours, visit.arrival, visit.departure).filter(isFogHour) : [];
  if (foggy.length > 0) flags.push({ code: "fog_risk", level: "medium", detail: `Low visibility ${hoursText(foggy)}`, source: "mock" });
  const warnings = flags.filter((f) => ["rain_risk", "fog_risk", "peak", "closed"].includes(f.code)).length + (base.status === "closes_soon" ? 1 : 0);
  return { ...base, flags, poi_id: visit.poi_id, day, fit: Math.max(0, Math.round((1 - 0.25 * warnings) * 100) / 100) };
}

type Found = Impact & { hours: HourWeather[] };

/** Future, planned outdoor stops that overlap rain (or viewpoints in fog): what the monitor reacts to. */
function findImpacts(itinerary: Itinerary, report: ConditionsReport): Found[] {
  const out: Found[] = [];
  for (const day of itinerary.days) {
    const hours = report.days.find((d) => d.day === day.day)?.hours ?? [];
    for (const v of day.visits) {
      if (v.status !== "planned" || !v.outdoor) continue;
      const wet = overlapping(hours, v.arrival, v.departure).filter(isRainHour);
      if (wet.length > 0) {
        out.push({ poi_id: v.poi_id, day: day.day, kind: "rain", detail: `${v.name} is outdoors during rain ${hoursText(wet)}`, hours: wet });
        continue;
      }
      const foggy = v.category === "viewpoint" ? overlapping(hours, v.arrival, v.departure).filter(isFogHour) : [];
      if (foggy.length > 0) out.push({ poi_id: v.poi_id, day: day.day, kind: "fog", detail: `${v.name} is a viewpoint in fog ${hoursText(foggy)}`, hours: foggy });
    }
  }
  return out;
}

function deltaOf(before: Itinerary, after: Itinerary) {
  const count = (it: Itinerary) => it.days.reduce((n, d) => n + d.visits.length, 0);
  return {
    travel_minutes: after.totals.travel_minutes - before.totals.travel_minutes,
    travel_km: Math.round((after.totals.distance_km - before.totals.distance_km) * 10) / 10,
    cost: after.totals.cost - before.totals.cost,
    visits: count(after) - count(before),
  };
}

const listText = (names: string[]) => (names.length <= 1 ? names.join("") : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`);

// ---------- the store ----------

interface Stored extends VersionInfo {
  itinerary: Itinerary;
  /** The version whose content this one repeats (undo/restore), for the next undo. */
  equals: number;
}

interface Outcome {
  itinerary: Itinerary;
  violations: Violation[];
  warnings: string[];
  summary: string;
  touched: number[];
}

/** In-memory versions of one itinerary, answering like the v1 API. */
export class MockBackend implements EditBackend {
  private readonly store: Stored[] = [];
  private readonly rejected = new Set<string>();

  constructor(initial: Itinerary) {
    const first = clone(initial);
    for (const day of first.days) for (const v of day.visits) v.conditions = conditionsFor(v);
    first.parent_version = null;
    first.head_version = first.version;
    this.store.push({
      version: first.version,
      parent_version: null,
      created_at: new Date().toISOString(),
      source: "plan",
      summary: "Planned the trip",
      itinerary: first,
      equals: first.version,
    });
  }

  private get headStored(): Stored {
    return this.store[this.store.length - 1];
  }

  private stored(version: number): Stored {
    const found = this.store.find((s) => s.version === version);
    if (!found) throw new PlannerError(`Version ${version} does not exist.`, "data");
    return found;
  }

  private checkBase(base: number) {
    if (base !== this.headStored.version) throw new ConflictError(this.headStored.version);
  }

  private push(itinerary: Itinerary, source: VersionSource, summary: string, equals?: number): Itinerary {
    const head = this.headStored;
    const version = head.version + 1;
    const next = clone(itinerary);
    next.version = version;
    next.parent_version = head.version;
    this.store.push({
      version,
      parent_version: head.version,
      created_at: new Date().toISOString(),
      source,
      summary,
      itinerary: next,
      equals: equals ?? version,
    });
    for (const s of this.store) s.itinerary.head_version = version;
    return clone(next);
  }

  private apply(base: Itinerary, req: EditRequest): Outcome {
    const it = clone(base);
    const warnings: string[] = [];
    let summary = "";
    let touched: number[] = [];

    switch (req.op) {
      case "remove_stop": {
        const { day, index, visit } = findVisit(it, req.poi_id);
        if (visit.locked) throw new PlannerError("Unlock this stop before removing it.", "input");
        day.visits.splice(index, 1);
        touched = [day.day];
        summary = `Removed ${visit.name}${req.reason ? ` (${REASON_TEXT[req.reason]})` : ""}`;
        break;
      }
      case "insert_stop": {
        const day = dayOf(it, req.day);
        if (it.days.some((d) => d.visits.some((v) => v.poi_id === req.poi_id))) {
          throw new PlannerError("This place is already in the trip.", "input");
        }
        const poi = POOL.get(req.poi_id ?? "");
        if (!poi) throw new PlannerError("This place is not in the offline example data.", "input");
        const visit = visitFromPoi(poi);
        const at = req.position === "index" ? Math.min(Math.max(req.index ?? 0, 0), day.visits.length) : bestIndex(it, day.day, visit);
        day.visits.splice(at, 0, visit);
        touched = [day.day];
        summary = `Added ${poi.name} to day ${day.day}`;
        break;
      }
      case "move_stop": {
        const { day, index, visit } = findVisit(it, req.poi_id);
        if (visit.locked || visit.status === "completed") {
          throw new PlannerError(`${visit.name} is locked and cannot move.`, "input");
        }
        const target = dayOf(it, req.to_day ?? day.day);
        day.visits.splice(index, 1);
        const at = Math.min(Math.max(req.to_index ?? target.visits.length, 0), target.visits.length);
        target.visits.splice(at, 0, visit);
        touched = [...new Set([day.day, target.day])];
        summary =
          target.day === day.day
            ? `Moved ${visit.name} to stop ${at + 1} on day ${day.day}`
            : `Moved ${visit.name} from day ${day.day} to day ${target.day}`;
        break;
      }
      case "set_arrival": {
        const { day, visit } = findVisit(it, req.poi_id);
        const want = req.arrival ?? visit.arrival;
        const trial = clone(it);
        const tv = findVisit(trial, req.poi_id).visit as Visit & { pinned_arrival?: string };
        tv.pinned_arrival = want;
        tv.locked = true;
        const problems = retimeDay(trial, dayOf(trial, day.day));
        if (problems.length > 0 || findVisit(trial, req.poi_id).visit.arrival !== want) {
          // nearest time that works, 5-minute steps up to 3 hours either way
          let best: string | null = null;
          for (let step = 1; step <= 36 && !best; step++) {
            for (const sign of [1, -1]) {
              const at = toMinutes(want) + 5 * step * sign;
              if (at < 0 || at >= 24 * 60) continue;
              const t2 = clone(it);
              const v2 = findVisit(t2, req.poi_id).visit as Visit & { pinned_arrival?: string };
              v2.pinned_arrival = fromMinutes(at);
              if (retimeDay(t2, dayOf(t2, day.day)).length === 0 && findVisit(t2, req.poi_id).visit.arrival === fromMinutes(at)) {
                best = fromMinutes(at);
                break;
              }
            }
          }
          return {
            itinerary: base,
            violations: [{
              code: "arrival_not_possible", poi_id: visit.poi_id, day: day.day, minutes_over: null,
              message: best ? `${visit.name} cannot start at ${want}. Nearest time that works: ${best}.` : `${visit.name} cannot start at ${want}, and no time within 3 hours works.`,
              fixes: best ? ["set_arrival"] : ["remove_stop"], suggested_arrival: best,
            }],
            warnings, summary: "", touched: [],
          };
        }
        (visit as Visit & { pinned_arrival?: string }).pinned_arrival = want;
        visit.locked = true;
        touched = [day.day];
        summary = `${visit.name} now starts at ${want}`;
        break;
      }
      case "set_stay":
      case "set_duration": {
        const { day, visit } = findVisit(it, req.poi_id);
        const meta = metaOf(visit.poi_id, visit.stay_minutes);
        const min = Math.max(20, Math.round(meta.default_stay * 0.5));
        const max = meta.default_stay * 3;
        const minutes = req.minutes ?? visit.stay_minutes;
        if (minutes < min || minutes > max) {
          return {
            itinerary: base,
            violations: [
              {
                code: "duration_out_of_range",
                poi_id: visit.poi_id,
                day: day.day,
                minutes_over: minutes < min ? min - minutes : minutes - max,
                message: `Stay at ${visit.name} must be between ${min} and ${max} min`,
                fixes: [],
              },
            ],
            warnings,
            summary: "",
            touched: [],
          };
        }
        visit.stay_minutes = minutes;
        touched = [day.day];
        summary = `Changed the stay at ${visit.name} to ${minutes} min`;
        break;
      }
      case "set_lock": {
        const { visit } = findVisit(it, req.poi_id);
        visit.locked = Boolean(req.locked);
        summary = `${visit.locked ? "Locked" : "Unlocked"} ${visit.name}`;
        break;
      }
      case "set_note": {
        const { visit } = findVisit(it, req.poi_id);
        visit.notes = req.note?.trim() ? req.note.trim() : null;
        summary = visit.notes ? `Added a note to ${visit.name}` : `Removed the note from ${visit.name}`;
        break;
      }
      case "replan_from_here": {
        // Offline example: "now" is the demo clock (MockRuntime's simulated time), rounded up to 5 minutes.
        const day = dayOf(it, req.day ?? 1);
        const done = day.visits.filter((v) => v.status !== "planned");
        const rest = day.visits.filter((v) => v.status === "planned");
        const from = Math.ceil(mockMinutesNow() / 5) * 5;
        const origin = req.start ? { poi_id: "__here__", lat: req.start.lat, lon: req.start.lon } : null;
        day.visits = [...done, ...rest];
        const fits = () => {
          const trial = clone(it);
          return retimeDay(trial, dayOf(trial, day.day), { keep: done.length, from, origin }).length === 0;
        };
        while (day.visits.length > done.length && !fits()) {
          const dropped = day.visits.pop() as Visit;
          warnings.push(`${dropped.name} no longer fits today and was dropped.`);
        }
        retimeDay(it, day, { keep: done.length, from, origin });
        warnings.unshift(`Rebuilt the rest of day ${day.day} from ${fromMinutes(from)}.`);
        summary = `Replanned the rest of day ${day.day} from here`;
        break;
      }
      case "reorder_day": {
        // the route overview's Reroute: the day's stops in the given order (all of them, as the real backend asks)
        const day = it.days.find((d) => d.day === req.day);
        const order = req.order ?? [];
        if (!day || order.length !== day.visits.length || !day.visits.every((v) => order.includes(v.poi_id))) {
          throw new PlannerError(`The new order must list exactly the stops of day ${req.day}.`, "input");
        }
        day.visits.sort((a, b) => order.indexOf(a.poi_id) - order.indexOf(b.poi_id));
        touched = [day.day];
        summary = `Reordered day ${day.day}`;
        break;
      }
      case "mark_status": {
        const { visit } = findVisit(it, req.poi_id);
        visit.status = req.status ?? "planned";
        summary = visit.status === "completed" ? `Marked ${visit.name} done` : `Marked ${visit.name} ${visit.status}`;
        break;
      }
      default:
        return {
          itinerary: base,
          violations: [{ code: "unknown_op", poi_id: null, day: null, minutes_over: null, message: `The offline example cannot do "${req.op}".`, fixes: [] }],
          warnings,
          summary: "",
          touched: [],
        };
    }

    const violations = touched.flatMap((n) => retimeDay(it, dayOf(it, n)));
    retotal(it);

    for (const n of touched) {
      const last = lastOf(dayOf(it, n).visits);
      const before = lastOf(base.days.find((d) => d.day === n)?.visits ?? []);
      if (last && before && last.departure !== before.departure) warnings.push(`Day ${n} now ends at ${last.departure}`);
    }

    return { itinerary: it, violations, warnings, summary, touched };
  }

  private suggest(itinerary: Itinerary, dayNumber: number, index: number, reason?: RemoveReason, removed?: Visit, limit = 5): Suggestion[] {
    const inTrip = new Set(itinerary.days.flatMap((d) => d.visits.map((v) => v.poi_id)));
    const day = dayOf(itinerary, dayNumber);
    const maxExtra = reason === "too_far" ? SUGGEST_MAX_EXTRA_MINUTES / 2 : SUGGEST_MAX_EXTRA_MINUTES;
    const scored: { s: Suggestion; score: number }[] = [];

    for (const poi of CANDIDATES) {
      if (inTrip.has(poi.poi_id) || this.rejected.has(poi.poi_id)) continue;
      if (reason === "not_interested" && removed && poi.category === removed.category) continue;
      if (reason === "too_expensive" && removed && poi.entry_cost > removed.entry_cost) continue;

      const trial = clone(itinerary);
      const trialDay = dayOf(trial, dayNumber);
      const visit = visitFromPoi(poi);
      const at = Math.min(index, trialDay.visits.length);
      trialDay.visits.splice(at, 0, visit);
      if (retimeDay(trial, trialDay).length > 0) continue; // never offer an infeasible place

      const extraMinutes = trialDay.visits.reduce((n, v) => n + v.travel_minutes, 0) - day.visits.reduce((n, v) => n + v.travel_minutes, 0);
      if (extraMinutes > maxExtra) continue;
      const extraKm = trialDay.visits.reduce((n, v) => n + v.travel_km, 0) - day.visits.reduce((n, v) => n + v.travel_km, 0);
      const placedVisit = trialDay.visits[at];
      const closesSoon = toMinutes(poi.closes) - toMinutes(placedVisit.departure) <= 30;
      const quiet = poi.flags.some((f) => f.code === "quiet");
      const peak = poi.flags.some((f) => f.code === "peak");

      const flags: Suggestion["flags"] = [{ code: "open", source: "estimate" }];
      if (poi.indoor) flags.push({ code: "indoor", source: "estimate" });
      if (quiet) flags.push({ code: "quiet", source: "estimate" });
      if (peak) flags.push({ code: "peak", source: "estimate" });
      if (closesSoon) flags.push({ code: "closes_soon", source: "estimate" });

      const detour = Math.max(0, 1 - Math.max(0, extraMinutes) / SUGGEST_MAX_EXTRA_MINUTES);
      const conditionFit = (peak ? 0.4 : 1) * (closesSoon ? 0.7 : 1) * (reason === "too_crowded" && quiet ? 1.2 : 1);
      const score = 0.4 * poi.rank + 0.2 * detour + 0.2 * conditionFit + 0.1 * 0.5 + 0.1 * (removed && poi.category === removed.category ? 0.3 : 1);

      const reasonParts = [`Open until ${poi.closes}`, `${extraMinutes >= 0 ? "+" : "−"}${Math.abs(extraMinutes)} min drive`];
      if (poi.indoor) reasonParts.push("indoor");
      if (quiet) reasonParts.push("usually quiet");

      scored.push({
        score,
        s: {
          poi_id: poi.poi_id,
          name: poi.name,
          category: poi.category,
          subcategory: poi.subcategory ?? null,
          lat: poi.lat,
          lon: poi.lon,
          source: poi.source,
          rank_score: poi.rank,
          slot: {
            day: dayNumber,
            index: at,
            arrival: placedVisit.arrival,
            departure: placedVisit.departure,
            extra_minutes: extraMinutes,
            extra_km: Math.round(extraKm * 10) / 10,
            extra_cost: poi.entry_cost * 1,
          },
          flags,
          reason: reasonParts.join(" · "),
          estimates: [...(poi.entry_cost_known ? [] : ["entry_cost"]), "duration", "opening_hours"],
          opens: poi.opens,
          closes: poi.closes,
        },
      });
    }

    return scored
      .sort((a, b) => b.score - a.score)
      .slice(0, Math.min(limit, 8))
      .map((x) => x.s);
  }

  /** The head as stored here (with mock conditions), for the first render. */
  current(): Itinerary {
    return clone(this.headStored.itinerary);
  }

  // ---------- EditBackend ----------

  async edit(_id: string, req: EditRequest): Promise<EditResponse> {
    await sleep(LATENCY_MS);
    this.checkBase(req.base_version);
    const head = this.headStored;
    const removed = req.op === "remove_stop" ? findVisit(head.itinerary, req.poi_id) : null;
    const outcome = this.apply(head.itinerary, req);
    const delta = {
      travel_minutes: outcome.itinerary.totals.travel_minutes - head.itinerary.totals.travel_minutes,
      travel_km: Math.round((outcome.itinerary.totals.distance_km - head.itinerary.totals.distance_km) * 10) / 10,
      cost: outcome.itinerary.totals.cost - head.itinerary.totals.cost,
      visits:
        outcome.itinerary.days.reduce((n, d) => n + d.visits.length, 0) - head.itinerary.days.reduce((n, d) => n + d.visits.length, 0),
    };
    const changes = diffItineraries(head.itinerary, outcome.itinerary);

    if (outcome.violations.length > 0) {
      return { status: "infeasible", version: head.version, itinerary: clone(head.itinerary), changes, delta, violations: outcome.violations, warnings: outcome.warnings, suggestions: [] };
    }

    // remove_stop always commits (V1_API_AND_DATA.md 2.1).
    if (!req.commit && req.op !== "remove_stop") {
      return { status: "preview", version: head.version, itinerary: outcome.itinerary, changes, delta, violations: [], warnings: outcome.warnings, suggestions: [] };
    }

    if (removed) this.rejected.add(removed.visit.poi_id);
    const saved = this.push(outcome.itinerary, "user_edit", outcome.summary);
    const suggestions = removed
      ? this.suggest(saved, removed.day.day, removed.index, req.reason, removed.visit, req.suggest ?? 5)
      : [];

    return { status: "applied", version: saved.version, itinerary: saved, changes, delta, violations: [], warnings: outcome.warnings, suggestions };
  }

  async suggestions(_id: string, day: number, index: number, reason?: RemoveReason, limit = 5): Promise<Suggestion[]> {
    await sleep(LATENCY_MS);
    return this.suggest(this.headStored.itinerary, day, index, reason, undefined, limit);
  }

  async versions(): Promise<VersionInfo[]> {
    await sleep(LATENCY_MS / 2);
    return this.store.map(({ version, parent_version, created_at, source, summary }) => ({ version, parent_version, created_at, source, summary }));
  }

  async itinerary(_id: string, version?: number): Promise<Itinerary> {
    await sleep(LATENCY_MS / 2);
    return clone(version === undefined ? this.headStored.itinerary : this.stored(version).itinerary);
  }

  async restore(_id: string, version: number, baseVersion: number): Promise<Itinerary> {
    await sleep(LATENCY_MS);
    this.checkBase(baseVersion);
    const target = this.stored(version);
    return this.push(target.itinerary, "restore", `Restored v${version}`, target.equals);
  }

  async undo(_id: string, baseVersion: number): Promise<Itinerary> {
    await sleep(LATENCY_MS);
    this.checkBase(baseVersion);
    const current = this.stored(this.headStored.equals);
    if (current.parent_version === null) throw new PlannerError("There is nothing to undo.", "input");
    const target = this.stored(current.parent_version);
    return this.push(target.itinerary, "undo", `Undid: ${current.summary}`, target.equals);
  }

  async head(): Promise<{ version: number; updated_at: string }> {
    return { version: this.headStored.version, updated_at: this.headStored.created_at };
  }

  async searchPois(_region: string, q: string): Promise<PoiSummary[]> {
    await sleep(LATENCY_MS / 2);
    const needle = q.trim().toLowerCase();
    if (!needle) return [];
    return this.regionPoisSync().filter((p) => p.name.toLowerCase().includes(needle)).slice(0, 12);
  }

  async regionPois(): Promise<PoiSummary[]> {
    return this.regionPoisSync();
  }

  private regionPoisSync(): PoiSummary[] {
    const planned = MOCK_PLAN.itinerary.days.flatMap((d) => d.visits).map((v) => ({ poi_id: v.poi_id, name: v.name, category: v.category, lat: v.lat, lon: v.lon }));
    return [...planned, ...CANDIDATES.map((p) => ({ poi_id: p.poi_id, name: p.name, category: p.category, lat: p.lat, lon: p.lon }))];
  }

  // ---------- conditions and monitor (sections 2.5 and 3) ----------

  private weather: MockWeather = "usual";
  private readonly proposalStore: Proposal[] = [];
  private readonly declined = new Set<string>();

  private report(itinerary: Itinerary): ConditionsReport {
    const days = mockDays(itinerary.days, this.weather);
    const stops = itinerary.days.flatMap((day) => {
      const hours = days.find((d) => d.day === day.day)?.hours ?? [];
      return day.visits.map((v) => stopReport(v, day.day, hours));
    });
    return {
      generated_at: new Date().toISOString(),
      sources: { weather: "mock", closures: "curated+manual" },
      notes: ["Offline example: the weather here is made up, not a forecast."],
      days,
      stops,
    };
  }

  /**
   * The mock "replan with consent:false": take the affected stops out, fill the gap with indoor
   * places, and push any stop the new times pull into the bad weather to the end of the day
   * (or drop it if that does not fit).
   */
  private replanAround(base: Itinerary, impacts: Impact[]): Itinerary {
    let it = clone(base);
    const req = (r: Partial<EditRequest>) => ({ base_version: 0, commit: true, ...r }) as EditRequest;
    const tryApply = (r: Partial<EditRequest>): boolean => {
      try {
        const out = this.apply(it, req(r));
        if (out.violations.length > 0) return false;
        it = out.itinerary;
        return true;
      } catch {
        return false;
      }
    };

    const movable = impacts.filter((imp) => !findVisit(it, imp.poi_id).visit.locked);
    // Where the first affected stop of each day was: the indoor places go into that gap.
    const gap = new Map<number, number>();
    for (const imp of movable) if (!gap.has(imp.day)) gap.set(imp.day, findVisit(it, imp.poi_id).index);
    for (const imp of movable) tryApply({ op: "remove_stop", poi_id: imp.poi_id });

    for (const [dayNumber, index] of gap) {
      let wanted = movable.filter((m) => m.day === dayNumber).length;
      let at = index;
      for (const poi of CANDIDATES) {
        if (wanted === 0) break;
        const inTrip = it.days.some((d) => d.visits.some((v) => v.poi_id === poi.poi_id));
        if (!poi.indoor || inTrip || this.rejected.has(poi.poi_id)) continue;
        if (tryApply({ op: "insert_stop", day: dayNumber, poi_id: poi.poi_id, position: "index", index: at })) {
          const added = findVisit(it, poi.poi_id).visit;
          added.added_by = "monitor";
          added.reason = "Indoor place added because of the rain.";
          wanted--;
          at++;
        }
      }
    }

    for (let round = 0; round < 3; round++) {
      const more = findImpacts(it, this.report(it)).filter((imp) => !findVisit(it, imp.poi_id).visit.locked);
      if (more.length === 0) break;
      for (const imp of more) {
        const day = dayOf(it, imp.day);
        const moved = tryApply({ op: "move_stop", poi_id: imp.poi_id, to_day: imp.day, to_index: day.visits.length - 1 });
        const stillBad = moved && findImpacts(it, this.report(it)).some((x) => x.poi_id === imp.poi_id);
        if (!moved || stillBad) tryApply({ op: "remove_stop", poi_id: imp.poi_id });
      }
    }
    return it;
  }

  private buildProposal(head: Stored, found: Found[], signature: string): Proposal {
    const before = head.itinerary;
    const preview = this.replanAround(before, found);
    const changes = diffItineraries(before, preview);
    const kind = found.some((f) => f.kind === "rain") ? "rain" : "fog";
    const hours = found.flatMap((f) => f.hours);
    const dayNumbers = [...new Set(found.map((f) => f.day))];
    const window = windows([...new Set(hours.map((h) => h.hour))]).map(windowText).join(", ");
    const heavy = hours.some((h) => (h.mm ?? 0) >= HEAVY_MM);
    const pop = Math.max(...hours.map((h) => h.pop ?? 0));
    const reason =
      kind === "rain"
        ? `${heavy ? "Heavy rain" : "Rain"} forecast on day ${dayNumbers.join(", ")}, ${window} (${pop}%)`
        : `Fog expected on day ${dayNumbers.join(", ")}, ${window}`;

    const name = (id: string) => findVisit(before, id).visit.name;
    const removed = changes.filter((c) => c.action === "removed").map((c) => c.name);
    const added = changes.filter((c) => c.action === "added").map((c) => c.name);
    const moved = changes.filter((c) => c.action === "moved").map((c) => c.name);
    const parts = [`${listText(found.map((f) => name(f.poi_id)))} ${found.length === 1 ? "is" : "are"} outdoors in that window.`];
    const affected = new Set(found.map((f) => name(f.poi_id)));
    const direct = removed.filter((n) => affected.has(n));
    const knockOn = removed.filter((n) => !affected.has(n));
    if (direct.length) {
      const indoor = added.length ? ` and adds ${listText(added)}, which ${added.length === 1 ? "is" : "are"} indoors` : "";
      parts.push(`This takes out ${listText(direct)}${indoor}.`);
    }
    if (knockOn.length) parts.push(`${listText(knockOn)} would then fall in the rain too and no later slot fits, so ${knockOn.length === 1 ? "it is" : "they are"} dropped.`);
    if (moved.length) parts.push(`${listText(moved)} ${moved.length === 1 ? "moves" : "move"} out of the window.`);
    if (changes.length === 0) parts.push("No change fits, so the plan stays as it is.");

    const firstStart = found
      .map((f) => {
        const v = findVisit(before, f.poi_id);
        return `${v.day.date}T${v.visit.arrival}:00+05:30`;
      })
      .sort()[0];

    return {
      id: `p_${this.proposalStore.length + 1}`,
      itinerary_id: before.itinerary_id,
      base_version: head.version,
      status: "pending",
      source: kind === "rain" ? "monitor_rain" : "monitor_fog",
      severity: heavy || found.length >= 2 ? "high" : "medium",
      created_at: new Date().toISOString(),
      expires_at: firstStart ?? null,
      signature,
      reason,
      impacts: found.map(({ poi_id, day, kind: k, detail }) => ({ poi_id, day, kind: k, detail })),
      changes,
      delta: deltaOf(before, preview),
      preview_itinerary: preview,
      explanation: parts.join(" "),
      explanation_source: "deterministic",
    };
  }

  /** Pending proposals made for an older version are superseded. */
  private expireStale() {
    for (const p of this.proposalStore) if (p.status === "pending" && p.base_version !== this.headStored.version) p.status = "superseded";
  }

  /** Made-up hours for the place's day (mockWeather.ts "usual"), shaped like GET /api/weather. */
  async weatherAt(_lat: number, _lon: number, day: string): Promise<WeatherReply> {
    await sleep(LATENCY_MS / 2);
    const hours = mockDays([{ day: 1, date: day }], "usual")[0].hours;
    const hourly = hours.map((h) => ({ at: `${day}T${String(h.hour).padStart(2, "0")}:00:00`, condition: skyOfHour(h), precipitation_mm: h.mm, temp_c: h.temp_c }));
    return { provider: "mock", condition: hourly[0]?.condition ?? "unknown", hourly };
  }

  async conditions(): Promise<ConditionsReport> {
    await sleep(LATENCY_MS);
    return this.report(this.headStored.itinerary);
  }

  async proposals(): Promise<Proposal[]> {
    await sleep(LATENCY_MS / 2);
    this.expireStale();
    return clone(this.proposalStore.filter((p) => p.status === "pending"));
  }

  async check(): Promise<Proposal | null> {
    await sleep(LATENCY_MS * 2);
    this.expireStale();
    const head = this.headStored;
    const found = findImpacts(head.itinerary, this.report(head.itinerary));
    if (found.length === 0) return null;

    const hours = [...new Set(found.flatMap((f) => f.hours.map((h) => h.hour)))];
    const span = windows(hours).map(([a, b]) => `${a}-${b}`).join(",");
    const days = [...new Set(found.map((f) => f.day))].join("+");
    const signature = `${found[0].kind}:day${days}:${found.map((f) => f.poi_id).sort().join(",")}:${span}`;
    if (this.declined.has(signature)) return null;

    const pending = this.proposalStore.find((p) => p.status === "pending" && p.signature === signature);
    if (pending) return clone(pending);

    const proposal = this.buildProposal(head, found, signature);
    this.proposalStore.push(proposal);
    return clone(proposal);
  }

  async acceptProposal(proposalId: string, baseVersion: number): Promise<Itinerary> {
    await sleep(LATENCY_MS);
    this.checkBase(baseVersion);
    this.expireStale();
    const p = this.proposalStore.find((x) => x.id === proposalId);
    if (!p) throw new PlannerError("This suggestion does not exist.", "data");
    if (p.status !== "pending") throw new PlannerError(`This suggestion is ${p.status} and cannot be applied.`, "input");
    p.status = "accepted";
    return this.push(p.preview_itinerary, "monitor", p.reason);
  }

  async declineProposal(proposalId: string): Promise<void> {
    await sleep(LATENCY_MS / 2);
    const p = this.proposalStore.find((x) => x.id === proposalId);
    if (!p || p.status !== "pending") return;
    p.status = "declined";
    this.declined.add(p.signature);
  }

  /** Mock simulator (mockRuntime.ts): a pending proposal that takes `poiIds` out of the head plan, for the closure,
   * delay and traffic scenarios. It joins the same list as monitor proposals, so Apply, Decline and Undo work
   * unchanged. Null when the same change was declined before or nothing would change. */
  proposeRemoval(source: Proposal["source"], kind: ImpactKind, poiIds: string[], reason: string, explanation: string): Proposal | null {
    this.expireStale();
    const head = this.headStored;
    const signature = `${source}:${[...poiIds].sort().join(",")}`;
    if (this.declined.has(signature)) return null;

    const pending = this.proposalStore.find((p) => p.status === "pending" && p.signature === signature);
    if (pending) return clone(pending);

    let preview = head.itinerary;
    for (const poiId of poiIds) {
      preview = this.apply(preview, { op: "remove_stop", poi_id: poiId, base_version: head.version, commit: true }).itinerary;
    }

    const changes = diffItineraries(head.itinerary, preview);
    if (changes.length === 0) return null;

    const impacts = poiIds.map((poiId) => ({ poi_id: poiId, day: findVisit(head.itinerary, poiId).day.day, kind, detail: reason }));
    const proposal: Proposal = {
      id: `p_${this.proposalStore.length + 1}`,
      itinerary_id: head.itinerary.itinerary_id,
      base_version: head.version,
      status: "pending",
      source,
      severity: poiIds.length >= 2 ? "high" : "medium",
      created_at: new Date().toISOString(),
      expires_at: null,
      signature,
      reason,
      impacts,
      changes,
      delta: deltaOf(head.itinerary, preview),
      preview_itinerary: preview,
      explanation,
      explanation_source: "deterministic",
    };
    this.proposalStore.push(proposal);
    return clone(proposal);
  }

  /** "I'm running late": the stops after `from_time` that no longer fit before the day ends are proposed for removal
   * (last stop first), as a user_delay proposal; "unchanged" when everything still fits. */
  async reportDelay(_id: string, delay: DelayReport): Promise<DelayResult> {
    await sleep(LATENCY_MS);
    const head = this.headStored.itinerary;
    const day = head.days.find((d) => d.day === delay.day);
    if (!day) throw new PlannerError(`Day ${delay.day} is not in this trip.`, "input");

    const later = day.visits.filter((v) => toMinutes(v.departure) > toMinutes(delay.from_time) && !v.locked);
    const lastEnd = toMinutes(lastOf(day.visits)?.departure ?? DAY_END) + delay.minutes;
    const over = lastEnd - toMinutes(DAY_END);
    if (over <= 0 || later.length === 0) return { status: "unchanged", proposal: null, warnings: [] };

    // Drop stops from the end of the day until the lateness is absorbed.
    const drop: Visit[] = [];
    let saved = 0;
    for (const v of [...later].reverse()) {
      if (saved >= over) break;
      drop.push(v);
      saved += v.stay_minutes + v.travel_minutes;
    }
    const proposal = this.proposeRemoval(
      "user_delay", "delay", drop.map((v) => v.poi_id),
      `You are running ${delay.minutes} minutes late on day ${delay.day}`,
      `Starting ${delay.minutes} minutes late from ${delay.from_time} pushes the day past ${DAY_END}. This drops ${listText(drop.map((v) => v.name))} so the rest still fits.`,
    );
    return { status: proposal ? "proposal" : "unchanged", proposal, warnings: [] };
  }

  /** Mock simulator: where a proposal stands (for the run's accepted and declined counts). */
  proposalStatus(proposalId: string): ProposalStatus | null {
    return this.proposalStore.find((p) => p.id === proposalId)?.status ?? null;
  }

  /** Dev only (mock): switch the made-up weather, e.g. to the demo storm. */
  simulateWeather(kind: MockWeather) {
    this.weather = kind;
  }

  get weatherMode(): MockWeather {
    return this.weather;
  }

  /** Dev only: another device edits the plan, so this page's next edit gets a 409. */
  simulateRemoteEdit() {
    const it = clone(this.headStored.itinerary);
    const visit = it.days[0]?.visits[0];
    if (visit) visit.notes = "Changed on another device";
    this.push(it, "user_edit", visit ? `Added a note to ${visit.name} (another device)` : "Edited on another device");
  }
}

const lastOf = <T,>(items: T[]): T | undefined => items[items.length - 1];

/** The feasible position with the least added driving; if none is feasible, the cheapest one (the retime reports why). */
function bestIndex(itinerary: Itinerary, dayNumber: number, visit: Visit): number {
  const base = dayOf(itinerary, dayNumber).visits.reduce((n, v) => n + v.travel_minutes, 0);
  let best = { index: 0, cost: Infinity, feasible: false };

  for (let i = 0; i <= dayOf(itinerary, dayNumber).visits.length; i++) {
    const trial = clone(itinerary);
    const day = dayOf(trial, dayNumber);
    day.visits.splice(i, 0, clone(visit));
    const feasible = retimeDay(trial, day).length === 0;
    const cost = day.visits.reduce((n, v) => n + v.travel_minutes, 0) - base;
    if ((feasible && !best.feasible) || (feasible === best.feasible && cost < best.cost)) best = { index: i, cost, feasible };
  }

  return best.index;
}
