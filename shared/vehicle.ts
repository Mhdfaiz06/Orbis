// The simulated vehicle for the offline demo (?mock=1): the same rules as simulator/vehicle.py. Parked at a start,
// drives drive/dwell segments at a cruising speed slowed by traffic windows (exact), waits at stops; position is a
// pure function of simulated time (milliseconds on the demo clock), so any clock speed gives the same place.
import { bearing, metres, type LonLat } from "./navigation";
import type { SimPosition, SimSegment, SimVehicleState } from "./simulatorApi";

/** [fromMs, toMs, factor >= 1] on the simulated clock. */
export type TrafficWindow = [number, number, number];

export const VEHICLE_MIN_KMH = 20;
export const VEHICLE_MAX_KMH = 120;
export const VEHICLE_DEFAULT_KMH = 50;

interface Seg {
  kind: "drive" | "dwell";
  path: LonLat[];
  cum: number[];
  dwellMin: number;
  poi: string | null;
  name: string;
  wait: boolean;
}

function seg(s: SimSegment): Seg {
  if (s.kind === "drive") {
    const path = s.path.map((p) => [p[0], p[1]] as LonLat);
    const cum = [0];
    for (let i = 1; i < path.length; i += 1) cum.push(cum[i - 1] + metres(path[i - 1], path[i]));
    return { kind: "drive", path, cum, dwellMin: 0, poi: s.to_poi_id ?? null, name: s.name ?? "", wait: false };
  }
  return { kind: "dwell", path: [], cum: [0], dwellMin: s.dwell_minutes, poi: s.poi_id ?? null, name: s.name ?? "", wait: !!s.wait };
}

const lengthOf = (s: Seg) => (s.kind === "drive" ? s.cum[s.cum.length - 1] : 0);

function at(s: Seg, d: number): { p: LonLat; heading: number } {
  const { path, cum } = s;
  if (path.length === 1) return { p: path[0], heading: 0 };
  const dd = Math.min(Math.max(d, 0), cum[cum.length - 1]);
  let i = 0;
  while (i < cum.length - 2 && cum[i + 1] < dd) i += 1;
  while (i < path.length - 2 && cum[i + 1] - cum[i] === 0) i += 1;
  const len = cum[i + 1] - cum[i];
  const k = len === 0 ? 0 : (dd - cum[i]) / len;
  const a = path[i];
  const b = path[i + 1];
  return { p: [a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k], heading: len === 0 ? 0 : bearing(a, b) };
}

const factorAt = (t: number, w: TrafficWindow[]) => Math.max(1, ...w.filter(([a, b]) => a <= t && t < b).map(([, , f]) => f));
const breaks = (after: number, w: TrafficWindow[]) => [...new Set(w.flatMap(([a, b]) => [a, b]).filter((t) => t > after))].sort((x, y) => x - y);

/** When `m` metres are covered from `start` (ms) at `v` m/s, slowed by the windows. */
export function timeToCover(start: number, m: number, v: number, w: TrafficWindow[]): number {
  let t = start;
  let left = m;
  for (const bp of [...breaks(start, w), Infinity]) {
    const speed = v / factorAt(t, w);
    const span = (bp - t) / 1000;
    if (speed * span >= left) return t + (left / speed) * 1000;
    left -= speed * span;
    t = bp;
  }
  return t;
}

/** Metres covered from `start` to `end` (ms). */
export function coveredBetween(start: number, end: number, v: number, w: TrafficWindow[]): number {
  if (end <= start) return 0;
  let total = 0;
  let t = start;
  for (const bp of [...breaks(start, w).filter((b) => b < end), end]) {
    total += (v / factorAt(t, w)) * ((bp - t) / 1000);
    t = bp;
  }
  return total;
}

const iso = (ms: number) => new Date(ms).toISOString().slice(0, 19);

export class SimVehicleModel {
  origin: LonLat;
  speedKmh: number;
  itineraryId: string | null;
  private segs: Seg[] = [];
  private t0: number | null = null;
  parked = true;
  private legsBefore = 0;
  private metresBefore = 0;

  constructor(lat: number, lon: number, speedKmh = VEHICLE_DEFAULT_KMH, itineraryId: string | null = null) {
    this.origin = [lon, lat];
    this.speedKmh = checkSpeed(speedKmh);
    this.itineraryId = itineraryId;
  }

  private rebase(now: number, w: TrafficWindow[]) {
    const p = this.read(now, w);
    if (this.parked || this.t0 === null) return p;
    const rest: Seg[] = [];
    if (p.seg !== null) {
      const cur = this.segs[p.seg];
      if (cur.kind === "drive") {
        const here = at(cur, p.d).p;
        const tail = cur.path.filter((_, i) => cur.cum[i] > p.d);
        rest.push(seg({ kind: "drive", path: [here, ...tail], to_poi_id: cur.poi ?? undefined, name: cur.name }));
      } else rest.push(seg({ kind: "dwell", dwell_minutes: Math.max(0, p.dwellLeftMin), poi_id: cur.poi ?? undefined, name: cur.name, wait: cur.wait }));
      rest.push(...this.segs.slice(p.seg + 1));
      this.legsBefore = p.pos.leg_index ?? this.legsBefore;
    }
    this.metresBefore = p.pos.distance_m_along ?? 0;
    this.origin = [p.pos.lon, p.pos.lat];
    this.segs = rest;
    this.t0 = now;
    if (!rest.length) this.parked = true;
    return p;
  }

  private fromOrigin(list: Seg[]): Seg[] {
    const out = [...list];
    const i = out.findIndex((s) => s.kind === "drive");
    if (i >= 0 && (!out[i].path.length || metres(out[i].path[0], this.origin) > 0.5)) {
      out[i] = seg({ kind: "drive", path: [this.origin, ...out[i].path], to_poi_id: out[i].poi ?? undefined, name: out[i].name });
    }
    return out;
  }

  drive(segments: SimSegment[], now: number, w: TrafficWindow[], itineraryId?: string) {
    if (!segments.length) throw new Error("a drive needs at least one segment");
    this.rebase(now, w);
    if (itineraryId) this.itineraryId = itineraryId;
    if (this.parked) {
      this.legsBefore = 0;
      this.metresBefore = 0;
    }
    this.segs = this.fromOrigin(segments.map(seg));
    this.t0 = now;
    this.parked = false;
  }

  reroute(segments: SimSegment[], now: number, w: TrafficWindow[]) {
    if (this.parked) throw new Error("the vehicle is parked; start a drive first");
    const p = this.rebase(now, w);
    const keep = p.pos.status === "at_stop" && this.segs[0]?.kind === "dwell" ? [this.segs[0]] : [];
    this.segs = this.fromOrigin([...keep, ...segments.map(seg)]);
    this.t0 = now;
    this.parked = false;
  }

  /** End the visit now and drive on from here. */
  leave(now: number, w: TrafficWindow[]) {
    if (this.position(now, w).state !== "dwelling") throw new Error("the vehicle is not at a stop");
    this.rebase(now, w);
    if (this.segs[0]?.kind === "dwell") this.segs = this.segs.slice(1);
    if (!this.segs.length) this.parked = true;
  }

  extend(extraMin: number, now: number, w: TrafficWindow[]) {
    if (!(extraMin > 0)) throw new Error("extra_minutes must be above 0");
    if (this.position(now, w).state !== "dwelling") throw new Error("the vehicle is not at a stop");
    this.rebase(now, w);
    this.segs[0].dwellMin += extraMin;
  }

  park(now: number, w: TrafficWindow[]) {
    const p = this.read(now, w).pos;
    this.origin = [p.lon, p.lat];
    this.segs = [];
    this.t0 = null;
    this.parked = true;
  }

  moveTo(lat: number, lon: number) {
    if (!this.parked) throw new Error("the vehicle is driving; park it before moving it");
    this.origin = [lon, lat];
  }

  setSpeed(kmh: number, now: number, w: TrafficWindow[]) {
    const v = checkSpeed(kmh);
    this.rebase(now, w);
    this.speedKmh = v;
  }

  state(now: number, w: TrafficWindow[]): SimVehicleState {
    return this.position(now, w).state as SimVehicleState;
  }

  position(now: number, w: TrafficWindow[] = []): SimPosition {
    return this.read(now, w).pos;
  }

  private read(now: number, w: TrafficWindow[]): { pos: SimPosition; seg: number | null; d: number; dwellLeftMin: number } {
    const base = { itinerary_id: this.itineraryId ?? "", at: iso(now), style: "vehicle", simulated: true as const, vehicle: true, cruise_kmh: this.speedKmh, minutes_behind: 0 };
    const [lon, lat] = this.origin;
    const nextPoi = (from: number) => this.segs.slice(from).find((s) => s.kind === "drive")?.poi ?? null;
    const nextName = (from: number) => {
      const s = this.segs.slice(from).find((x) => x.kind === "drive");
      return s ? s.name || s.poi : null;
    };
    if (this.parked || this.t0 === null || now < this.t0) {
      return { pos: { ...base, lat, lon, heading: null, speed_kmh: 0, state: "parked", status: "not_started", poi_id: null, next_poi_id: nextPoi(0), leg_index: this.legsBefore, progress: 0, distance_m_along: this.metresBefore }, seg: null, d: 0, dwellLeftMin: 0 };
    }
    const v = this.speedKmh / 3.6;
    let t = this.t0;
    let along = this.metresBefore;
    let legs = this.legsBefore;
    let prev: LonLat = this.origin;
    let lastPoi: string | null = null;
    for (const [i, s] of this.segs.entries()) {
      if (s.kind === "drive") {
        const len = lengthOf(s);
        const end = timeToCover(t, len, v, w);
        if (now < end) {
          const d = coveredBetween(t, now, v, w);
          const { p, heading } = at(s, d);
          return {
            pos: { ...base, lat: p[1], lon: p[0], heading: Math.round(heading * 10) / 10, speed_kmh: Math.round((this.speedKmh / factorAt(now, w)) * 10) / 10, state: "driving", status: "travelling", poi_id: null, next_poi_id: s.poi, leg_index: legs, progress: len ? d / len : 1, distance_m_along: along + d, distance_m_leg: d, remaining_m_leg: len - d, eta_next: iso(end) },
            seg: i,
            d,
            dwellLeftMin: 0,
          };
        }
        t = end;
        along += len;
        legs += 1;
        prev = s.path[s.path.length - 1] ?? prev;
        lastPoi = s.poi;
      } else {
        const end = t + s.dwellMin * 60000;
        if (now < end || s.wait) {
          const left = Math.max(0, (end - now) / 60000);
          return {
            pos: { ...base, lat: prev[1], lon: prev[0], heading: null, speed_kmh: 0, state: "dwelling", status: "at_stop", poi_id: s.poi ?? lastPoi, next_poi_id: nextPoi(i + 1), next_name: nextName(i + 1), leg_index: legs, progress: 1, distance_m_along: along, leave_at: iso(end), leaves_at: iso(end), dwell_left_min: Math.round(left * 100) / 100, waits_for_next: s.wait },
            seg: i,
            d: 0,
            dwellLeftMin: left,
          };
        }
        t = end;
      }
    }
    return { pos: { ...base, lat: prev[1], lon: prev[0], heading: null, speed_kmh: 0, state: "finished", status: "finished", poi_id: lastPoi, next_poi_id: null, leg_index: legs, progress: 1, distance_m_along: along }, seg: null, d: 0, dwellLeftMin: 0 };
  }
}

function checkSpeed(kmh: number): number {
  if (!(kmh >= VEHICLE_MIN_KMH && kmh <= VEHICLE_MAX_KMH)) throw new Error(`speed_kmh must be between ${VEHICLE_MIN_KMH} and ${VEHICLE_MAX_KMH}`);
  return kmh;
}
