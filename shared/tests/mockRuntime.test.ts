import { MOCK_PLAN, MockBackend } from "../mock";
import { EVENT_STEP, LAST_STEP, MOCK_SCENARIOS, MockRuntime } from "../mockRuntime";
import { ApiError } from "../runtimeApi";
import { equal, ok, rejects, test } from "./harness";

function setup() {
  const backend = new MockBackend(MOCK_PLAN.itinerary);
  const runtime = new MockRuntime(() => backend, { today: "2026-12-02", latencyMs: 0 });
  return { backend, runtime, id: MOCK_PLAN.itinerary.itinerary_id };
}

const LIVE_KEYS = ["itinerary_id", "day", "status", "current_poi_id", "next_poi_id", "minutes_behind", "eta_next", "pending_proposal_id"];

test("mode starts in simulation and switching to live makes sim calls answer 409", async () => {
  const { runtime } = setup();
  const mode = await runtime.getMode();
  equal([mode.mode, mode.weather, mode.traffic, mode.gps], ["sim", "mock", "sim", "simulator"], "sim mode");

  const live = await runtime.setMode({ mode: "live" });
  equal([live.mode, live.gps], ["live", "device"], "live mode");
  await rejects(runtime.postSimEvent({ type: "clear" }), (e) => {
    equal((e as ApiError).status, 409, "status");
    equal((e as ApiError).message, "This only works in Simulation mode.", "contract message");
  }, "sim event in live");
  await rejects(runtime.setMode({ mode: "space" as "sim" }), (e) => equal((e as ApiError).code, "validation", "bad mode"), "bad mode");
});

test("scenarios list matches the contract and an unknown event type is a conflict", async () => {
  const { runtime } = setup();
  equal(await runtime.listScenarios(), ["landslide_closure", "lingerer_delay", "rain_at_noon", "traffic_jam"], "scenarios");
  await rejects(runtime.postSimEvent({ type: "meteor" } as never), (e) => equal((e as ApiError).code, "conflict", "unknown type"), "unknown");
  equal(await runtime.postSimEvent({ type: "traffic", factor: 1.8, from: "2026-12-19T08:00:00", to: "2026-12-19T20:00:00" }), { ok: true, active: 1 }, "active count");
  equal(await runtime.postSimEvent({ type: "clear" }), { ok: true, active: 0 }, "clear");
});

for (const name of MOCK_SCENARIOS) {
  test(`scenario ${name}: a proposal after ${EVENT_STEP} polls, accept counts, finished with a summary`, async () => {
    const { backend, runtime, id } = setup();
    const started = await runtime.startScenario(name, { itinerary_id: id, speed: 10 });
    equal([started.finished, started.events, started.proposals], [false, 0, 0], "fresh run");

    let run = started;
    for (let i = 0; i < EVENT_STEP; i++) run = await runtime.getRun(started.run_id);
    equal(run.events, 1, "event fired");
    equal(run.proposals, 1, "one proposal");

    const pending = await backend.proposals();
    equal(pending.length, 1, "proposal is in the normal pending list");
    ok(["monitor_rain", "monitor_closure", "user_delay"].includes(pending[0].source), "known source");
    await backend.acceptProposal(pending[0].id, pending[0].base_version);

    for (let i = EVENT_STEP; i < LAST_STEP; i++) run = await runtime.getRun(started.run_id);
    equal(run.accepted, 1, "accepted counted");
    equal(run.finished, true, "finished");
    ok(run.summary !== null && typeof run.summary.stops_visited === "number" && typeof run.summary.day_complete === "boolean", "summary fields");
  });
}

test("pause stops the clock; stop finishes the run", async () => {
  const { runtime, id } = setup();
  const run = await runtime.startScenario("rain_at_noon", { itinerary_id: id });
  await runtime.pauseRun(run.run_id);
  const paused = await runtime.getRun(run.run_id);
  equal(paused.now, run.now, "clock did not move");
  const stopped = await runtime.stopRun(run.run_id);
  equal(stopped.finished, true, "stopped");
  await rejects(runtime.getRun("nope"), (e) => equal((e as ApiError).code, "not_found", "unknown run"), "unknown run");
});

test("live state has the eight contract fields and follows the clock and position", async () => {
  const { runtime, id } = setup();
  const first = MOCK_PLAN.itinerary.days[0];
  const stop = first.visits[0];

  await runtime.setSimClock(`${first.date}T06:00:00`);
  const before = await runtime.getLive(id);
  equal(Object.keys(before).sort(), [...LIVE_KEYS].sort(), "eight fields");
  equal(before.status, "before_start", "before start");

  const at = await runtime.postPosition(id, { lat: stop.lat, lon: stop.lon });
  equal([at.status, at.current_poi_id], ["at_stop", stop.poi_id], "at the first stop");

  await rejects(runtime.getLive("someone-else"), (e) => equal((e as ApiError).code, "not_found", "unknown itinerary"), "404");
});

test("notifications: since filter; dispatch stores a reminder once", async () => {
  const { runtime, id } = setup();
  const run = await runtime.startScenario("rain_at_noon", { itinerary_id: id });
  for (let i = 0; i < EVENT_STEP; i++) await runtime.getRun(run.run_id);

  const all = await runtime.getNotifications(id, 0);
  ok(all.length >= 2, "leave_now and rain_soon");
  equal(all.map((n) => n.id), [...all.map((n) => n.id)].sort((a, b) => a - b), "oldest first");
  equal((await runtime.getNotifications(id, all[0].id)).length, all.length - 1, "since filter");
  ok(all.every((n) => n.sim === 1), "marked as simulation");

  await rejects(runtime.dispatchReminders(""), (e) => equal((e as ApiError).status, 401, "no token"), "no token");
  const firstDispatch = await runtime.dispatchReminders("dev");
  const second = await runtime.dispatchReminders("dev");
  ok(firstDispatch.length <= 1, "at most one");
  equal(second, [], "second dispatch is empty");
});

test("check-up lists an injected closure; push key is 503 in demo; results are a marked placeholder", async () => {
  const { runtime, id } = setup();
  equal(await runtime.getCheckup(id), [], "all good at first");
  const visit = MOCK_PLAN.itinerary.days[1].visits[0];
  await runtime.postSimEvent({ type: "closure", poi_id: visit.poi_id, from: "2026-12-19T00:00:00", to: "2026-12-19T23:59:00", reason: "Landslide" });
  const items = await runtime.getCheckup(id);
  equal(items, [{ id: `closed_day2_${visit.poi_id}`, severity: "warn", text: `${visit.name} is closed on day 2.`, day: 2 }], "closure item");

  await rejects(runtime.getPushKey(), (e) => equal((e as ApiError).code, "unavailable", "503"), "push key");
  await rejects(runtime.subscribePush({} as never), (e) => equal((e as ApiError).status, 422, "no endpoint"), "subscribe");
  const results = await runtime.getResults();
  equal(results.placeholder, true, "placeholder flag");
});
