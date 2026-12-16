// Turn-by-turn navigation maths (docs/webapp/5_MAPS_UX_PROMPT.md "Navigation mode"). Pure functions, no React:
// snap-to-route (project the position onto the leg's line), progress (passed / remaining line, next maneuver,
// distance to it, remaining distance and time), off-route detection (> 40 m for > 8 s), arrival (within 60 m) and
// when the Start button shows.
import type { SimSegment } from "./simulatorApi";
import type { Day, Itinerary, NavStep, Visit } from "./types";
import { toMinutes } from "./format";

export type LonLat = [number, number];

export const OFF_ROUTE_M = 40;
export const OFF_ROUTE_MS = 8000;
export const ARRIVE_M = 60;
/** Start shows this many minutes before the first planned departure of the day. */
export const START_WINDOW_MIN = 10;

/** A leg being driven: from where navigation (re)started to one stop of the trip. */
export interface NavLeg {
  to_poi_id: string;
  name: string;
  line: LonLat[];
  steps: NavStep[];
  distance_m: number;
  duration_s: number;
  source: string;
  /** The route goes through an active closure: no road around it was found (spec 9). */
  no_alternative?: boolean;
}

/** Metres between two [lon, lat] points (equirectangular: exact enough for a few km). */
export function metres(a: LonLat, b: LonLat): number {
  const lat = (((a[1] + b[1]) / 2) * Math.PI) / 180;
  return Math.hypot((b[0] - a[0]) * 111320 * Math.cos(lat), (b[1] - a[1]) * 110540);
}

/** Compass bearing from a to b, degrees clockwise from north. */
export function bearing(a: LonLat, b: LonLat): number {
  const r = Math.PI / 180;
  const y = Math.sin((b[0] - a[0]) * r) * Math.cos(b[1] * r);
  const x = Math.cos(a[1] * r) * Math.sin(b[1] * r) - Math.sin(a[1] * r) * Math.cos(b[1] * r) * Math.cos((b[0] - a[0]) * r);
  return ((Math.atan2(y, x) / r) % 360 + 360) % 360;
}

export function lineLength(line: LonLat[]): number {
  let total = 0;
  for (let i = 1; i < line.length; i += 1) total += metres(line[i - 1], line[i]);
  return total;
}

export interface Snap {
  /** Metres along the line to the projected point. */
  along: number;
  /** Metres from the position to the line. */
  offset: number;
  point: LonLat;
  /** Index of the segment the point is on (line[segment] -> line[segment + 1]). */
  segment: number;
  /** Bearing of that segment (the road's direction). */
  heading: number;
}

/** Project `pos` onto the line: the nearest point of the polyline (local metre plane per segment). */
export function project(pos: LonLat, line: LonLat[]): Snap {
  if (line.length === 0) return { along: 0, offset: 0, point: pos, segment: 0, heading: 0 };
  if (line.length === 1) return { along: 0, offset: metres(pos, line[0]), point: line[0], segment: 0, heading: 0 };
  let best: Snap = { along: 0, offset: Infinity, point: line[0], segment: 0, heading: 0 };
  let bestOffset: number | null = null;
  let lastHeading = 0;
  let walked = 0;
  for (let i = 0; i < line.length - 1; i += 1) {
    const a = line[i];
    const b = line[i + 1];
    const lat = (a[1] * Math.PI) / 180;
    const kx = 111320 * Math.cos(lat);
    const ky = 110540;
    const bx = (b[0] - a[0]) * kx;
    const by = (b[1] - a[1]) * ky;
    const px = (pos[0] - a[0]) * kx;
    const py = (pos[1] - a[1]) * ky;
    const len2 = bx * bx + by * by;
    const t = len2 === 0 ? 0 : Math.max(0, Math.min(1, (px * bx + py * by) / len2));
    const point: LonLat = [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t];
    const offset = Math.hypot(px - bx * t, py - by * t);
    const seg = Math.sqrt(len2);
    if (seg > 0) lastHeading = bearing(a, b);
    if (bestOffset === null || offset < bestOffset - 0.01) {
      bestOffset = offset;
      best = { along: walked + seg * t, offset, point, segment: i, heading: lastHeading };
    }
    walked += seg;
  }
  return best;
}

function snapAt(line: LonLat[], along: number, pos: LonLat): Snap {
  let walked = 0;
  for (let i = 0; i < line.length - 1; i += 1) {
    const d = metres(line[i], line[i + 1]);
    if (walked + d >= along || i === line.length - 2) {
      const k = d === 0 ? 0 : Math.min(1, (along - walked) / d);
      const point: LonLat = [line[i][0] + (line[i + 1][0] - line[i][0]) * k, line[i][1] + (line[i + 1][1] - line[i][1]) * k];
      return { along, offset: metres(point, pos), point, segment: i, heading: d > 0 ? bearing(line[i], line[i + 1]) : 0 };
    }
    walked += d;
  }
  return { along, offset: line.length ? metres(line[0], pos) : 0, point: line[0] ?? pos, segment: 0, heading: 0 };
}

/** The line cut at `along` metres: [passed part, remaining part], both including the cut point. */
export function cutAt(line: LonLat[], along: number): [LonLat[], LonLat[]] {
  if (line.length < 2) return [line.slice(), line.slice()];
  let walked = 0;
  for (let i = 0; i < line.length - 1; i += 1) {
    const d = metres(line[i], line[i + 1]);
    if (walked + d >= along) {
      const k = d === 0 ? 0 : (along - walked) / d;
      const p: LonLat = [line[i][0] + (line[i + 1][0] - line[i][0]) * k, line[i][1] + (line[i + 1][1] - line[i][1]) * k];
      return [[...line.slice(0, i + 1), p], [p, ...line.slice(i + 1)]];
    }
    walked += d;
  }
  return [line.slice(), [line[line.length - 1]]];
}

export interface Progress {
  snap: Snap;
  passed: LonLat[];
  remaining: LonLat[];
  /** The step whose maneuver comes next (index into leg.steps). */
  next: number;
  toNext_m: number;
  remaining_m: number;
  remaining_s: number;
  /** Within ARRIVE_M of the stop. */
  arrived: boolean;
}

/** Where along the leg the traveller is. Step starts come from the steps' distances, scaled to the drawn line.
 * `alongHint`: metres along the line when the source knows it exactly (the simulated vehicle drives this very line),
 * which is monotonic and immune to hairpins where the nearest point of the line is on another bend. */
export function progressOf(leg: NavLeg, pos: LonLat, alongHint?: number): Progress {
  const total = lineLength(leg.line);
  const snap = alongHint === undefined ? project(pos, leg.line) : snapAt(leg.line, Math.min(Math.max(alongHint, 0), total), pos);
  const [passed, remaining] = cutAt(leg.line, snap.along);
  const stepsTotal = leg.steps.reduce((n, s) => n + s.distance_m, 0);
  const scale = stepsTotal > 0 && total > 0 ? total / stepsTotal : 1;
  let start = 0;
  let next = leg.steps.length - 1;
  for (let i = 0; i < leg.steps.length; i += 1) {
    // step i's maneuver is at `start`; the next maneuver is the first one still ahead (5 m tolerance)
    if (start > snap.along + 5) {
      next = i;
      break;
    }
    start += leg.steps[i].distance_m * scale;
  }
  let at = 0;
  for (let i = 0; i < next; i += 1) at += leg.steps[i].distance_m * scale;
  const remaining_m = Math.max(0, total - snap.along);
  const end = leg.line[leg.line.length - 1];
  return {
    snap,
    passed,
    remaining,
    next,
    toNext_m: Math.max(0, at - snap.along),
    remaining_m,
    remaining_s: total > 0 ? (leg.duration_s * remaining_m) / total : 0,
    // Arrival by progress along the leg (spec 8): the remaining distance, not only the distance to the end point, so a
    // fix that jumps past the end (high clock speed) or a place off the road still counts.
    arrived: !!end && (metres(pos, end) <= ARRIVE_M || (total > 0 && remaining_m <= ARRIVE_M)),
  };
}

/** Off-route: more than OFF_ROUTE_M from the line for more than OFF_ROUTE_MS. Keep `since` between calls. */
export function offRoute(offset: number, nowMs: number, since: number | null): { off: boolean; since: number | null } {
  if (offset <= OFF_ROUTE_M) return { off: false, since: null };
  const first = since ?? nowMs;
  return { off: nowMs - first > OFF_ROUTE_MS, since: first };
}

/** "350 m", "1.2 km", "12 km". Rounded like a navigation banner (to 10 m under 1 km). */
export function distanceText(m: number): string {
  if (m < 1000) return `${Math.max(0, Math.round(m / 10) * 10)} m`;
  return m < 10000 ? `${(m / 1000).toFixed(1)} km` : `${Math.round(m / 1000)} km`;
}

/** Icon name for a maneuver: "depart", "arrive", "uturn", "roundabout", "left", "slight-left", "sharp-left", ... */
export function maneuverIcon(step: Pick<NavStep, "type" | "modifier"> | undefined): string {
  if (!step) return "straight";
  if (step.type === "arrive" || step.type === "depart") return step.type;
  if (step.type === "roundabout" || step.type === "rotary" || step.type === "roundabout turn") return "roundabout";
  const m = (step.modifier ?? "straight").replace(" ", "-");
  return m === "uturn" ? "uturn" : m;
}

/** The day being driven today and its next planned stop, or null. */
export function todayDay(itinerary: Itinerary, date: string): Day | null {
  return itinerary.days.find((d) => d.date === date) ?? null;
}

export const isPlanned = (v: Visit): boolean => (v.status ?? "planned") === "planned";

/** What the simulated vehicle reports, as far as passing a stop is concerned. */
export interface VehicleStop {
  state?: string;
  poi_id: string | null;
  next_poi_id: string | null;
}

/** The vehicle is past `target` (Simulation): it is at that stop, or it drives to a stop that comes LATER in the day
 * (`order`: today's stops in plan order). A next stop that comes earlier, or that is unknown, is the car still
 * finishing an earlier leg or a position read before the last reroute: never a pass (else every stop after it would
 * be marked done in a few fixes and navigation would say the trip has ended). */
export function vehiclePassed(sim: VehicleStop, target: string, order: string[]): boolean {
  if (sim.poi_id === target) return true;
  if (sim.state !== "driving" || !sim.next_poi_id || sim.next_poi_id === target) return false;
  const at = order.indexOf(target);
  const next = order.indexOf(sim.next_poi_id);
  return at >= 0 && next > at;
}

/** The vehicle is still at (or still pulling into) the stop it arrived at: dwelling, parked or finished, or still
 * driving its last metres towards that very stop. */
export function vehicleStillAt(sim: VehicleStop, poiId: string): boolean {
  if (sim.state === "dwelling" || sim.state === "parked" || sim.state === "finished") return true;
  return sim.state === "driving" && sim.next_poi_id === poiId;
}

/** When to leave for the first planned stop today: its arrival minus the travel time to it ("HH:MM"). */
export function departureOf(day: Day): string | null {
  const v = day.visits.find(isPlanned);
  if (!v) return null;
  const m = Math.max(0, toMinutes(v.arrival) - (v.travel_minutes ?? 0));
  return `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
}

export type StartState = { kind: "start"; day: number } | { kind: "later"; label: string } | null;

/** Start button rule: shown from START_WINDOW_MIN before the day's first planned departure while stops are left;
 * before that a muted "Starts 19:45" (or "Starts Fri 09:12" on a later day); nothing once today's stops are done. */
export function startState(itinerary: Itinerary, date: string, time: string, windowMin = START_WINDOW_MIN): StartState {
  const today = todayDay(itinerary, date);
  if (today) {
    const leave = departureOf(today);
    if (!leave) return null;
    return toMinutes(time) >= toMinutes(leave) - windowMin ? { kind: "start", day: today.day } : { kind: "later", label: `Starts ${leave}` };
  }
  const next = itinerary.days.find((d) => d.date > date);
  const leave = next ? departureOf(next) : null;
  if (!next || !leave) return null;
  const day = new Date(`${next.date}T00:00:00Z`).toLocaleDateString("en-GB", { weekday: "short", timeZone: "UTC" });
  return { kind: "later", label: `Starts ${day} ${leave}` };
}

/** A leg from the plan (legs[i] with geometry and steps) when it has them. */
export function plannedLeg(day: Day, toPoiId: string, name: string): NavLeg | null {
  const leg = day.route?.legs.find((l) => l.to_poi_id === toPoiId);
  if (!leg?.geometry || !leg.steps?.length) return null;
  return {
    to_poi_id: toPoiId,
    name,
    line: leg.geometry.coordinates as LonLat[],
    steps: leg.steps,
    distance_m: leg.steps.reduce((n, s) => n + s.distance_m, 0),
    duration_s: leg.steps.reduce((n, s) => n + s.duration_s, 0),
    source: "plan",
  };
}

/** Heading from two fixes when the device gives none (null when they are too close to tell). */
export function headingFrom(prev: LonLat | null, cur: LonLat, minMetres = 3): number | null {
  if (!prev || metres(prev, cur) < minMetres) return null;
  return bearing(prev, cur);
}

const COMPASS = ["north", "northeast", "east", "southeast", "south", "southwest", "west", "northwest"];

/** The no-road stand-in (demo mode, or no OSRM): a straight line with a depart and an arrive step, like the
 * backend's routing.straight_leg. */
export function straightLeg(from: { lat: number; lon: number }, to: { lat: number; lon: number }, name: string, kmh = 30): Omit<NavLeg, "to_poi_id" | "source"> {
  const a: LonLat = [from.lon, from.lat];
  const b: LonLat = [to.lon, to.lat];
  const m = metres(a, b) * 1.4; // road factor, as the backend
  const s = (m / 1000 / kmh) * 3600;
  const head = COMPASS[Math.floor(((bearing(a, b) % 360) + 22.5) / 45) % 8];
  const line = { type: "LineString" as const, coordinates: [a, b] as [number, number][] };
  return {
    name,
    line: [a, b],
    distance_m: Math.round(m),
    duration_s: Math.round(s),
    steps: [
      { type: "depart", modifier: null, name: "", distance_m: Math.round(m), duration_s: Math.round(s), location: a, bearing_after: Math.round(bearing(a, b)), geometry: line, instruction: `Head ${head}` },
      { type: "arrive", modifier: null, name: "", distance_m: 0, duration_s: 0, location: b, bearing_after: null, geometry: { type: "LineString", coordinates: [b, b] }, instruction: `Arrive at ${name}` },
    ],
  };
}

/** A point `f` (0..1) of the way along a line, with the road's heading there. */
export function alongLine(line: LonLat[], f: number): { point: LonLat; heading: number } {
  const total = lineLength(line);
  const [, rest] = cutAt(line, Math.max(0, Math.min(1, f)) * total);
  const p = rest[0] ?? line[line.length - 1];
  const q = rest[1] ?? p;
  const prev = line[Math.max(0, line.length - 2)];
  return { point: p, heading: p[0] === q[0] && p[1] === q[1] ? bearing(prev, p) : bearing(p, q) };
}

/** Reroute card wording for a time difference in seconds (negative = faster): "Saves 6 min", "Adds 4 min". */
export function deltaText(seconds: number): string {
  const min = Math.round(seconds / 60);
  if (Math.abs(min) < 1) return "About the same time";
  return min < 0 ? `Saves ${-min} min` : `Adds ${min} min`;
}

/** The reroute card waits this long, then keeps the current route (a proposal is declined and logged). */
export const REROUTE_TIMEOUT_MS = 20_000;

// ---------- Simulation drive (spec 8) ----------

/** Poll interval for the simulated vehicle: about one fix per simulated second at 1x, never faster than 150 ms. */
export function pollMs(clockSpeed: number): number {
  return Math.round(Math.min(1000, Math.max(150, 1000 / Math.max(1, clockSpeed))));
}

/** Voice is muted above this clock speed (prompts would overlap). */
export const VOICE_MAX_SPEED = 10;

/** Show the maneuver after the next one when the two come within this much real time of each other. */
export const THEN_REAL_S = 2;

/** True when the maneuver after `next` is close enough (at this real speed) to say both at once. */
export function showThen(leg: NavLeg, p: Progress, realMetresPerSecond: number): boolean {
  const after = leg.steps[p.next + 1];
  if (!after || after.type === "arrive") return false;
  const total = lineLength(leg.line);
  const stepsTotal = leg.steps.reduce((n, s) => n + s.distance_m, 0);
  const gap = leg.steps[p.next].distance_m * (stepsTotal > 0 ? total / stepsTotal : 1);
  return p.toNext_m < 400 || gap < realMetresPerSecond * THEN_REAL_S;
}

/** The next-maneuver index never goes back on the same leg (fixes far apart cannot reorder the banner). */
export function monotonicNext(prev: number | null, computed: number): number {
  return prev === null ? computed : Math.max(prev, computed);
}

export interface DrivePlan {
  segments: SimSegment[];
  /** The leg shown for each stop, the same line the vehicle drives (keyed by poi_id). */
  legs: Record<string, NavLeg>;
}

/** The vehicle's route for the rest of the day: drive to each planned stop and wait there for its visit. The first
 * leg is `first` (a route from the vehicle); later legs use the plan's road geometry and steps (a straight line when
 * the plan has none). Each drive ends at the place itself, so a place off the road is reached. */
/** "At each stop" (Simulation): ask = wait for Next; plan = leave at the planned time; quick = leave after 5 min. */
export type StopMode = "ask" | "plan" | "quick";
export const QUICK_STOP_MIN = 5;

export function drivePlan(day: Day, first: NavLeg, from: { lat: number; lon: number }, done: Set<string> = new Set(), stopMode: StopMode = "plan"): DrivePlan {
  const todo = day.visits.filter((v) => isPlanned(v) && !done.has(v.poi_id));
  const segments: SimSegment[] = [];
  const legs: Record<string, NavLeg> = {};
  let prev: LonLat = [from.lon, from.lat];
  const start = todo.findIndex((v) => v.poi_id === first.to_poi_id);
  for (const v of todo.slice(Math.max(0, start))) {
    const here: LonLat = [v.lon, v.lat];
    const base = v.poi_id === first.to_poi_id ? first : plannedLeg(day, v.poi_id, v.name) ?? { ...straightLeg({ lat: prev[1], lon: prev[0] }, v, v.name), to_poi_id: v.poi_id, source: "straight" };
    const line: LonLat[] = [prev, ...base.line, here].filter((p, i, a) => i === 0 || metres(a[i - 1], p) > 0.5);
    legs[v.poi_id] = { ...base, line, to_poi_id: v.poi_id, name: v.name };
    segments.push({ kind: "drive", path: line, to_poi_id: v.poi_id, name: v.name });
    const dwell = stopMode === "quick" ? Math.min(QUICK_STOP_MIN, v.stay_minutes) : v.stay_minutes;
    segments.push({ kind: "dwell", dwell_minutes: dwell, poi_id: v.poi_id, name: v.name, ...(stopMode === "ask" ? { wait: true } : {}) });
    prev = here;
  }
  return { segments, legs };
}
