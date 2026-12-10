import { appNow, clockLabel, earliestStart, keralaNow, nextSlot } from "../clock";
import { MOCK_PLAN, MockBackend, setMockClock } from "../mock";
import { equal, ok, test } from "./harness";

test("clock: next 5-minute slot rounds up (19:11 -> 19:15, 19:15 stays, seconds count, none past midnight)", () => {
  equal(nextSlot("2026-12-10T19:11:00"), "19:15", "19:11");
  equal(nextSlot("2026-12-10T19:15:00"), "19:15", "on the slot");
  equal(nextSlot("2026-12-10T19:15:20"), "19:20", "seconds past the slot");
  equal(nextSlot("2026-12-10T09:59:59"), "10:00", "hour boundary");
  equal(nextSlot("2026-12-10T23:57:00"), null, "past midnight");
});

test("clock: earliest start is the next slot today, free on later days, none for past dates", () => {
  const now = "2026-12-10T19:11:30";
  equal(earliestStart("2026-12-10", now), "19:15", "today");
  equal(earliestStart("2026-12-11", now), null, "tomorrow: any time");
  equal(earliestStart("2026-12-09", now), "", "past date: no valid start");
});

test("clock: Live is Kerala time, Simulation follows the simulator clock between reads", () => {
  equal(keralaNow(Date.parse("2026-12-10T13:48:00Z")), "2026-12-10T19:18:00", "IST is UTC+5:30");
  const sim = { clock: { now: "2026-11-03T10:00:00", speed: 60, paused: false }, syncedAt: 1_000 };
  equal(appNow("sim", sim as never, 1_000 + 2_000), "2026-11-03T10:02:00", "2 s at 60x = 2 min");
  equal(appNow("live", sim as never, Date.parse("2026-12-10T13:48:00Z")), "2026-12-10T19:18:00", "live ignores the simulator");
  equal(clockLabel("sim", "2026-11-03T10:02:00"), "Sim 10:02", "sim label");
  equal(clockLabel("live", "2026-12-10T19:18:00"), "Live 19:18", "live label");
});

test("mock replan_from_here: done stops stay, the rest start no earlier than now or are dropped with a note", async () => {
  const backend = new MockBackend(MOCK_PLAN.itinerary);
  const it = MOCK_PLAN.itinerary;
  setMockClock(() => 11 * 60 + 2); // 11:02 on the demo day
  const first = it.days[0].visits[0];
  const marked = await backend.edit(it.itinerary_id, { op: "mark_status", day: 1, poi_id: first.poi_id, status: "completed", base_version: it.version, commit: true });
  const result = await backend.edit(it.itinerary_id, { op: "replan_from_here", day: 1, base_version: marked.itinerary.version, commit: true });
  ok(result.status === "applied", "applied");
  const visits = result.itinerary.days[0].visits;
  equal(visits[0].poi_id, first.poi_id, "the done stop is still first");
  equal(visits[0].arrival, first.arrival, "and keeps its time");
  ok(visits.length > 1, "11:02 leaves room for more stops");
  ok(visits.slice(1).every((v) => v.arrival >= "11:05"), "nothing upcoming before 11:05");
  equal(result.warnings[0], "Rebuilt the rest of day 1 from 11:05.", "says what it did");
});
