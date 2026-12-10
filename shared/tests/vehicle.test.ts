import { MOCK_PLAN } from "../mock";
import { drivePlan, metres, monotonicNext, pollMs, progressOf, showThen, type LonLat, type NavLeg } from "../navigation";
import type { NavStep } from "../types";
import { SimVehicleModel, coveredBetween, timeToCover } from "../vehicle";
import { equal, ok, test } from "./harness";

const T0 = Date.parse("2026-12-19T09:00:00Z");
const EAST: LonLat[] = Array.from({ length: 31 }, (_, i) => [77 + i * 0.01, 10] as LonLat);
const V50 = 50 / 3.6;

test("vehicle: distance is speed x simulated time; parked before the drive", () => {
  const car = new SimVehicleModel(10, 77);
  equal(car.position(T0 + 600000).state, "parked", "parked until a drive");
  car.drive([{ kind: "drive", path: EAST, to_poi_id: "far" }], T0, []);
  const p = car.position(T0 + 10 * 60000);
  ok(Math.abs((p.distance_m_along ?? 0) - 50000 / 6) < 0.5, `8333 m after 10 min (${p.distance_m_along})`);
  ok(Math.abs((p.heading ?? 0) - 90) < 0.5 && p.status === "travelling", "heading east, travelling");
});

test("vehicle: traffic slows it exactly; dwell uses simulated time; reroute and speed change do not jump", () => {
  const w: [number, number, number][] = [[T0 + 5 * 60000, T0 + 15 * 60000, 2]];
  equal(Math.round(coveredBetween(T0, T0 + 20 * 60000, V50, w)), Math.round(V50 * 300 + (V50 / 2) * 600 + V50 * 300), "integral through the window");
  ok(Math.abs(timeToCover(T0, V50 * 600, V50, w) - (T0 + 15 * 60000)) < 1, "inverse");

  const car = new SimVehicleModel(10, 77);
  const a: LonLat[] = [[77, 10], [77.05, 10]];
  car.drive([{ kind: "drive", path: a, to_poi_id: "s1" }, { kind: "dwell", dwell_minutes: 30, poi_id: "s1" }, { kind: "drive", path: [[77.05, 10], [77.1, 10]], to_poi_id: "s2" }], T0, []);
  const legMs = (metres(a[0], a[1]) / V50) * 1000;
  const there = car.position(T0 + legMs + 60000);
  ok(there.status === "at_stop" && there.poi_id === "s1" && there.next_poi_id === "s2", "waiting at s1");
  ok(car.position(T0 + legMs + 31 * 60000).status === "travelling", "leaves after 30 simulated minutes");

  const mid = T0 + legMs + 35 * 60000;
  const before = car.position(mid);
  car.setSpeed(100, mid, []);
  const same = car.position(mid);
  ok(Math.abs(same.lon - before.lon) < 1e-9, "speed change keeps the place");
  car.reroute([{ kind: "drive", path: [[before.lon, 10.05]], to_poi_id: "n" }], mid, []);
  const after = car.position(mid);
  ok(Math.abs(after.lon - before.lon) < 1e-9 && Math.abs(after.lat - before.lat) < 1e-9, "reroute does not jump");
  ok(Math.abs((car.position(mid + 60000).heading ?? 99) - 0) < 0.5, "now heading north");
});

function legOf(line: LonLat[], turns: number[]): NavLeg {
  // a step at each index in `turns` (metres along), then arrive
  const steps: NavStep[] = [];
  let last = 0;
  for (const at of [...turns, Infinity]) {
    const end = Number.isFinite(at) ? at : 30000;
    steps.push({ type: steps.length ? "turn" : "depart", modifier: "left", name: "", distance_m: end - last, duration_s: (end - last) / V50, location: [0, 0], geometry: { type: "LineString", coordinates: [] }, instruction: `step ${steps.length}` });
    last = end;
  }
  steps.push({ type: "arrive", modifier: null, name: "", distance_m: 0, duration_s: 0, location: line[line.length - 1], geometry: { type: "LineString", coordinates: [] }, instruction: "Arrive" });
  return { to_poi_id: "far", name: "Far", line, steps, distance_m: 30000, duration_s: 30000 / V50, source: "plan" };
}

test("high speed: fixes 800 m apart never skip the stop; the banner only moves forward", () => {
  const line: LonLat[] = [[77, 10], [77 + 30000 / (111320 * Math.cos((10 * Math.PI) / 180)), 10]];
  const leg = legOf(line, [5000, 5300, 5600, 12000]);
  const car = new SimVehicleModel(10, 77, 50);
  car.drive([{ kind: "drive", path: line, to_poi_id: "far" }, { kind: "dwell", dwell_minutes: 20, poi_id: "far" }], T0, []);
  let next: number | null = null;
  const seen: number[] = [];
  let arrived = false;
  const stepMs = (800 / V50) * 1000; // 800 m per fix (60x at one fix a second)
  for (let t = T0; t < T0 + 50 * 60000 && !arrived; t += stepMs) {
    const p = car.position(t);
    const pr = progressOf(leg, [p.lon, p.lat]);
    next = monotonicNext(next, pr.next);
    if (seen[seen.length - 1] !== next) seen.push(next);
    arrived = pr.arrived || p.status === "at_stop";
  }
  ok(arrived, "arrival is seen");
  ok(seen.every((v, i) => i === 0 || v > seen[i - 1]), `maneuvers only advance (${seen.join(",")})`);
  // three turns 300 m apart pass within one fix: the "then" line is on when turns come faster than ~2 s
  const near = progressOf(leg, [77 + 4500 / (111320 * Math.cos((10 * Math.PI) / 180)), 10]);
  ok(showThen(leg, near, 833), "then-line at 60x");
});

test("poll interval: one fix per simulated second, clamped to 150-1000 ms", () => {
  equal([pollMs(1), pollMs(2), pollMs(10), pollMs(60), pollMs(0.5)], [1000, 500, 150, 150, 1000], "clamp(1000 / speed, 150, 1000)");
});

test("drive plan: drive + dwell per planned stop, each drive ends at the place, first leg from the vehicle", () => {
  const day = MOCK_PLAN.itinerary.days[0];
  const v1 = day.visits[0];
  const first: NavLeg = { to_poi_id: v1.poi_id, name: v1.name, line: [[77.06, 10.08], [v1.lon - 0.001, v1.lat]], steps: [], distance_m: 1000, duration_s: 100, source: "osrm" };
  const plan = drivePlan(day, first, { lat: 10.08, lon: 77.05 });
  equal(plan.segments.map((s) => s.kind), day.visits.flatMap(() => ["drive", "dwell"]), "drive and dwell for every stop");
  const d0 = plan.segments[0];
  ok(d0.kind === "drive" && d0.path[0][0] === 77.05 && d0.path[d0.path.length - 1][0] === v1.lon, "from the vehicle to the place");
  equal(plan.segments[1], { kind: "dwell", dwell_minutes: v1.stay_minutes, poi_id: v1.poi_id, name: v1.name }, "visit time");
  equal(plan.legs[v1.poi_id].line, d0.kind === "drive" ? d0.path : [], "the shown leg is the driven line");
  const skip = drivePlan(day, { ...first, to_poi_id: day.visits[1].poi_id }, { lat: 10.08, lon: 77.05 }, new Set([v1.poi_id]));
  equal(skip.segments.length, (day.visits.length - 1) * 2, "done stops are left out");
});

test("vehicle: Ask me waits past the planned time; leave drives on without a jump; extend adds time", () => {
  const car = new SimVehicleModel(10, 77);
  const a: LonLat[] = [[77, 10], [77.05, 10]];
  car.drive([{ kind: "drive", path: a, to_poi_id: "s1", name: "One" }, { kind: "dwell", dwell_minutes: 30, poi_id: "s1", wait: true }, { kind: "drive", path: [[77.05, 10], [77.1, 10]], to_poi_id: "s2", name: "Two" }], T0, []);
  const legMs = (metres(a[0], a[1]) / V50) * 1000;
  const late = T0 + legMs + 5 * 3600000;
  const p = car.position(late);
  ok(p.state === "dwelling" && p.dwell_left_min === 0 && p.waits_for_next === true && p.next_name === "Two", "still waiting hours later");
  car.extend(15, late, []);
  ok((car.position(late).dwell_left_min ?? 0) > 14.9, "stay +15");
  car.leave(late, []);
  const after = car.position(late);
  ok(after.state === "driving" && after.lon === p.lon && after.lat === p.lat, "Next: driving from the stop, no jump");
});

test("drive plan: At each stop = ask / plan / quick", () => {
  const day = MOCK_PLAN.itinerary.days[0];
  const v1 = day.visits[0];
  const first: NavLeg = { to_poi_id: v1.poi_id, name: v1.name, line: [[77.06, 10.08], [v1.lon, v1.lat]], steps: [], distance_m: 1000, duration_s: 100, source: "osrm" };
  const dwell = (mode: "ask" | "plan" | "quick") => drivePlan(day, first, { lat: 10.08, lon: 77.05 }, new Set(), mode).segments[1];
  equal(dwell("ask"), { kind: "dwell", dwell_minutes: v1.stay_minutes, poi_id: v1.poi_id, name: v1.name, wait: true }, "ask waits");
  equal(dwell("plan"), { kind: "dwell", dwell_minutes: v1.stay_minutes, poi_id: v1.poi_id, name: v1.name }, "plan leaves on time");
  equal(dwell("quick"), { kind: "dwell", dwell_minutes: Math.min(5, v1.stay_minutes), poi_id: v1.poi_id, name: v1.name }, "quick: 5 min");
});
