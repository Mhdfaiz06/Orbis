import { MOCK_PLAN } from "../mock";
import {
  ARRIVE_M,
  cutAt,
  distanceText,
  lineLength,
  maneuverIcon,
  metres,
  offRoute,
  progressOf,
  project,
  startState,
  straightLeg,
  vehiclePassed,
  vehicleStillAt,
  type LonLat,
  type NavLeg,
} from "../navigation";
import type { Itinerary, NavStep } from "../types";
import { equal, ok, test } from "./harness";

// An L-shaped road near Munnar: ~1.1 km east, then ~1.1 km north.
const A: LonLat = [77.0, 10.0];
const B: LonLat = [77.01, 10.0];
const C: LonLat = [77.01, 10.01];
const LINE = [A, B, C];

function step(type: string, modifier: string | null, distance_m: number, location: LonLat, instruction: string): NavStep {
  return { type, modifier, name: "", distance_m, duration_s: distance_m / 10, location, geometry: { type: "LineString", coordinates: [location, location] }, instruction };
}

const LEG: NavLeg = {
  to_poi_id: "p",
  name: "Echo Point",
  line: LINE,
  steps: [step("depart", null, 1096, A, "Head east"), step("turn", "left", 1105, B, "Turn left"), step("arrive", null, 0, C, "Arrive at Echo Point")],
  distance_m: 2201,
  duration_s: 220,
  source: "plan",
};

test("snap: a point beside the road projects onto it, with the road's heading and the offset", () => {
  const s = project([77.005, 10.0002], LINE); // ~22 m north of the east-going part
  ok(Math.abs(s.point[1] - 10.0) < 1e-9 && Math.abs(s.point[0] - 77.005) < 1e-9, "foot of the perpendicular");
  ok(Math.abs(s.offset - 22.1) < 0.5, `offset ~22 m (${s.offset})`);
  ok(Math.abs(s.along - 548) < 3, `along ~548 m (${s.along})`);
  ok(Math.abs(s.heading - 90) < 0.5 && s.segment === 0, "heading east on segment 0");
  const north = project([77.0102, 10.005], LINE);
  ok(north.segment === 1 && Math.abs(north.heading) < 0.5, "second segment heads north");
});

test("cut: passed + remaining share the cut point and add up to the line", () => {
  const total = lineLength(LINE);
  const [passed, rest] = cutAt(LINE, 1500);
  ok(Math.abs(lineLength(passed) - 1500) < 1, "passed length");
  ok(Math.abs(lineLength(passed) + lineLength(rest) - total) < 1, "lengths add up");
  equal(passed[passed.length - 1], rest[0], "same cut point");
});

test("progress: next maneuver, distance to it, remaining distance and time, arrival within 60 m", () => {
  const p = progressOf(LEG, [77.005, 10.0]);
  equal(p.next, 1, "the left turn is next");
  ok(Math.abs(p.toNext_m - 548) < 5, `~548 m to the turn (${p.toNext_m})`);
  ok(Math.abs(p.remaining_m - (lineLength(LINE) - 548)) < 5, "remaining distance");
  ok(Math.abs(p.remaining_s - 220 * (p.remaining_m / lineLength(LINE))) < 0.5, "time scales with distance");
  ok(!p.arrived, "not there yet");
  const turned = progressOf(LEG, [77.01, 10.004]);
  equal(turned.next, 2, "after the turn the arrival is next");
  const near = progressOf(LEG, [77.01, 10.01 - (ARRIVE_M - 10) / 110540]);
  ok(near.arrived, "within 60 m is arrived");
});

test("off-route: more than 40 m for more than 8 s; coming back resets", () => {
  let st = offRoute(55, 0, null);
  ok(!st.off && st.since === 0, "just left the road");
  st = offRoute(60, 7000, st.since);
  ok(!st.off, "7 s is not enough");
  st = offRoute(60, 8500, st.since);
  ok(st.off, "8.5 s off the road");
  st = offRoute(20, 9000, st.since);
  ok(!st.off && st.since === null, "back on the road");
});

test("distance text and maneuver icons", () => {
  equal([distanceText(4), distanceText(347), distanceText(1234), distanceText(23400)], ["0 m", "350 m", "1.2 km", "23 km"], "rounded like a banner");
  equal(maneuverIcon({ type: "turn", modifier: "slight left" }), "slight-left", "modifier");
  equal(maneuverIcon({ type: "rotary", modifier: "right" }), "roundabout", "roundabout");
  equal(maneuverIcon({ type: "continue", modifier: "uturn" }), "uturn", "uturn");
});

test("start button: 10 minutes before the first departure; a muted 'Starts' before; nothing when done", () => {
  const it: Itinerary = JSON.parse(JSON.stringify(MOCK_PLAN.itinerary));
  const day = it.days[0];
  const first = day.visits[0];
  const leaveMin = Number(first.arrival.slice(0, 2)) * 60 + Number(first.arrival.slice(3)) - first.travel_minutes;
  const hhmm = (m: number) => `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
  equal(startState(it, day.date, hhmm(leaveMin - 11)), { kind: "later", label: `Starts ${hhmm(leaveMin)}` }, "11 min before");
  equal(startState(it, day.date, hhmm(leaveMin - 10)), { kind: "start", day: day.day }, "10 min before");
  const before = startState(it, "2026-01-01", "09:00");
  ok(before?.kind === "later" && /^Starts \w{3} \d\d:\d\d$/.test(before.label), "a later day names the day");
  for (const v of day.visits) v.status = "completed";
  equal(startState(it, day.date, "10:00"), null, "today's stops all done");
});

test("straight leg: depart and arrive, ~1.4 x the straight distance", () => {
  const leg = straightLeg({ lat: 10.0, lon: 77.0 }, { lat: 10.01, lon: 77.0 }, "Echo Point");
  equal(leg.steps.map((s) => s.instruction), ["Head north", "Arrive at Echo Point"], "two steps");
  ok(Math.abs(leg.distance_m - metres([77, 10], [77, 10.01]) * 1.4) < 1, "road factor");
});

test("vehicle passed a stop: only at it, or driving to a LATER stop (no cascade to 'trip finished')", () => {
  const order = ["a", "b", "c", "d"];
  ok(vehiclePassed({ state: "dwelling", poi_id: "b", next_poi_id: "c" }, "b", order), "dwelling at the target");
  ok(vehiclePassed({ state: "driving", poi_id: null, next_poi_id: "c" }, "b", order), "already driving on to c");
  // arrival seen by distance while the car still covers its last metres to a: b must not count as passed
  ok(!vehiclePassed({ state: "driving", poi_id: null, next_poi_id: "a" }, "b", order), "still finishing the leg to a");
  // a position read before a reroute to c (the car was still heading for b, which the replan dropped)
  ok(!vehiclePassed({ state: "driving", poi_id: null, next_poi_id: "x" }, "c", order), "unknown next stop");
  ok(!vehiclePassed({ state: "driving", poi_id: null, next_poi_id: "b" }, "b", order), "driving to the target");
  ok(!vehiclePassed({ state: "parked", poi_id: null, next_poi_id: "d" }, "b", order), "parked is not a pass");
});

test("vehicle still at the stop it arrived at: dwelling, or still pulling in", () => {
  ok(vehicleStillAt({ state: "dwelling", poi_id: "a", next_poi_id: "b" }, "a"), "dwelling");
  ok(vehicleStillAt({ state: "driving", poi_id: null, next_poi_id: "a" }, "a"), "last metres to a");
  ok(!vehicleStillAt({ state: "driving", poi_id: null, next_poi_id: "b" }, "a"), "left for b");
});
