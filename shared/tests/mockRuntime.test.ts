import { MOCK_PLAN, MockBackend } from "../mock";
import { MOCK_SCENARIOS, MockRuntime } from "../mockRuntime";
import { ApiError } from "../runtimeApi";
import { equal, ok, rejects, test } from "./harness";

function setup() {
  const backend = new MockBackend(MOCK_PLAN.itinerary);
  const runtime = new MockRuntime(() => backend, { today: "2026-12-02", latencyMs: 0 });
  return { backend, runtime, id: MOCK_PLAN.itinerary.itinerary_id };
}

const LIVE_KEYS = ["itinerary_id", "day", "status", "current_poi_id", "next_poi_id", "minutes_behind", "eta_next", "pending_proposal_id"];

test("mode starts in simulation with the contract fields; switching keeps the simulated world", async () => {
  const { runtime } = setup();
  const mode = await runtime.getMode();
  equal([mode.mode, mode.weather, mode.traffic, mode.gps, mode.sim_reachable], ["sim", "mock", "sim", "simulator", true], "sim mode");
  const sim = runtime.simulator("");
  await sim.traffic({ from: "2026-12-19T08:00", to: "2026-12-19T20:00", factor: 1.8 });

  const live = await runtime.setMode({ mode: "live" });
  equal([live.mode, live.gps, live.sim_reachable], ["live", "device", null], "live mode");
  equal((await sim.state()).traffic.length, 1, "the simulator is a separate service: a mode switch does not clear it");
  await rejects(runtime.setMode({ mode: "space" as "sim" }), (e) => equal((e as ApiError).code, "validation", "bad mode"), "bad mode");
});

test("offline simulator: the four scenarios, validation like the real one, reset", async () => {
  const { runtime } = setup();
  const sim = runtime.simulator("");
  equal((await sim.scenarios()).map((x) => x.name), ["landslide_closure", "lingerer_delay", "rain_at_noon", "traffic_jam"], "scenarios");
  await rejects(sim.scenario("meteor", {}), (e) => equal((e as ApiError).code, "not_found", "unknown scenario"), "unknown");
  await rejects(sim.traffic({ from: "a", to: "b", factor: 9 }), (e) => equal((e as ApiError).code, "invalid_request", "factor range"), "factor");
  await rejects(sim.weather({ date: "2026-12-19", from: "14:00", to: "11:00", condition: "rain" }), (e) => equal((e as ApiError).status, 400, "to after from"), "order");
  const after = await sim.traffic({ from: "2026-12-19T08:00", to: "2026-12-19T20:00", factor: 1.8 });
  equal(after.traffic, [{ from: "2026-12-19T08:00", to: "2026-12-19T20:00", factor: 1.8 }], "state echoes the window");
  const reset = await sim.reset();
  equal([reset.traffic.length, reset.log.map((x) => x.kind)], [0, ["reset"]], "reset clears the world");
});

test("offline simulator: the clock starts paused, jumps, and runs at the chosen speed", async () => {
  const { runtime } = setup();
  const sim = runtime.simulator("");
  const first = MOCK_PLAN.itinerary.days[0];
  const start = await sim.state();
  equal([start.clock.now, start.clock.paused], [`${first.date}T09:00:00`, true], "trip day 1, 09:00, paused");
  const jumped = await sim.setClock({ now: `${first.date}T11:30` });
  equal(jumped.clock.now, `${first.date}T11:30:00`, "jump");
  const fast = await sim.setClock({ speed: 60, paused: false });
  equal([fast.clock.speed, fast.clock.paused], [60, false], "running at 60x");
  equal((await runtime.getMode()).clock?.slice(0, 16), `${first.date}T11:30`, "GET /api/mode shows the same clock");
  await rejects(sim.setClock({ now: "soon" }), (e) => equal((e as ApiError).status, 400, "bad time"), "bad time");
});

for (const scenario of MOCK_SCENARIOS) {
  test(`scenario ${scenario.name}: a proposal in the normal list that can be accepted`, async () => {
    const { backend, runtime, id } = setup();
    const state = await runtime.simulator("").scenario(scenario.name, { itinerary_id: id });
    ok(state.log.some((x) => x.message === `scenario ${scenario.name} started`), "logged");
    equal(state.travellers.map((t) => t.itinerary_id), [id], "the traveller follows this trip");

    const pending = await backend.proposals();
    equal(pending.length, 1, "proposal is in the normal pending list");
    ok(["monitor_rain", "monitor_closure", "user_delay"].includes(pending[0].source), "known source");
    await backend.acceptProposal(pending[0].id, pending[0].base_version);
    equal((await backend.proposals()).length, 0, "accepted");
  });
}

test("closing a place in the plan proposes taking it out", async () => {
  const { backend, runtime } = setup();
  const visit = MOCK_PLAN.itinerary.days[0].visits.find((v) => !v.locked)!;
  await runtime.simulator("").closure({ poi_id: visit.poi_id, from: "2026-12-19T00:00", to: "2026-12-19T23:59", reason: "Landslide" });
  const [p] = await backend.proposals();
  equal(p.source, "monitor_closure", "closure proposal");
});

test("live state has the eight contract fields and follows the clock and position", async () => {
  const { runtime, id } = setup();
  const first = MOCK_PLAN.itinerary.days[0];
  const stop = first.visits[0];

  await runtime.simulator("").setClock({ now: `${first.date}T06:00` });
  const before = await runtime.getLive(id);
  equal(Object.keys(before).sort(), [...LIVE_KEYS].sort(), "eight fields");
  equal(before.status, "before_start", "before start");

  const at = await runtime.postPosition(id, { lat: stop.lat, lon: stop.lon });
  equal([at.status, at.current_poi_id], ["at_stop", stop.poi_id], "at the first stop");

  await rejects(runtime.getLive("someone-else"), (e) => equal((e as ApiError).code, "not_found", "unknown itinerary"), "404");
});

test("notifications: since filter; dispatch stores a reminder once", async () => {
  const { runtime, id } = setup();
  await runtime.dispatchReminders("dev"); // leave_now for the next stop
  await runtime.simulator("").scenario("rain_at_noon", { itinerary_id: id }); // rain_soon

  const all = await runtime.getNotifications(id, 0);
  ok(all.length >= 2, "leave_now and rain_soon");
  equal(all.map((n) => n.id), [...all.map((n) => n.id)].sort((a, b) => a - b), "oldest first");
  equal((await runtime.getNotifications(id, all[0].id)).length, all.length - 1, "since filter");
  ok(all.every((n) => n.sim === 1), "marked as simulation");

  await rejects(runtime.dispatchReminders(""), (e) => equal((e as ApiError).status, 401, "no token"), "no token");
  const second = await runtime.dispatchReminders("dev");
  equal([second.count, second.reminders], [0, []], "the same reminder is not sent twice");
});

test("check-up lists an injected closure; push key is 503 in demo; results are a marked placeholder", async () => {
  const { runtime, id } = setup();
  equal(await runtime.getCheckup(id), [], "all good at first");
  const visit = MOCK_PLAN.itinerary.days[1].visits[0];
  await runtime.simulator("").closure({ poi_id: visit.poi_id, from: "2026-12-19T00:00", to: "2026-12-19T23:59", reason: "Landslide" });
  const items = await runtime.getCheckup(id);
  equal(items, [{ id: `closed_day2_${visit.poi_id}`, severity: "warn", text: `${visit.name} is closed on day 2.`, day: 2 }], "closure item");

  await rejects(runtime.getPushKey(), (e) => equal((e as ApiError).code, "unavailable", "503"), "push key");
  await rejects(runtime.subscribePush({} as never), (e) => equal((e as ApiError).status, 422, "no endpoint"), "subscribe");
  const results = await runtime.getResults();
  equal(results.placeholder, true, "placeholder flag");
});

test("demo place details: only what the plan knows, unknowns stay null, flagged as demo data", async () => {
  const { runtime } = setup();
  const visit = MOCK_PLAN.itinerary.days[0].visits[0];
  const details = await runtime.getPlace(visit.poi_id);
  equal([details.place.name, details.place.phone, details.place.rating, details.place.entry_fee], [visit.name, null, null, null], "no invented contact or rating");
  equal([details.place.requires_verification, details.place.verification_reasons], [true, ["demo_data"]], "flagged");
  equal(details.place.provenance.website.source, "demo", "website marked as example");
  await rejects(runtime.getPlace("nope"), (e) => equal((e as ApiError).status, 404, "unknown"), "404");
  await rejects(runtime.reviewPlace(visit.poi_id, { action: "approve" }, ""), (e) => equal((e as ApiError).status, 401, "no token"), "401");
});

test("demo M4 search, provisional idempotent import, and insights omitting missing values", async () => {
  const { runtime } = setup();
  await rejects(runtime.searchPlaces("   "), (e) => equal((e as ApiError).status, 422, "empty search"), "422 search");

  const found = await runtime.searchPlaces("Tea");
  equal(found.source, "local", "mock search source");
  ok(found.results.length >= 1 && found.results.length <= 8, "search capped at 8");

  const imp1 = await runtime.importPlace("ChIJ_demo_spot", "munnar");
  const imp2 = await runtime.importPlace("ChIJ_demo_spot", "munnar");
  equal(imp1.confidence, "provisional", "provisional import");
  ok(imp1.defaulted.includes("opening_hours"), "defaulted fields listed");
  equal(imp1.poi.poi_key, imp2.poi.poi_key, "idempotent repeat import");

  const visit = MOCK_PLAN.itinerary.days[0].visits[0];
  const ins = await runtime.getPlaceInsights(visit.poi_id);
  ok(Array.isArray(ins.season) && ins.season.length > 0, "season returned");
  ok(Array.isArray(ins.hazard) && ins.hazard.length > 0, "hazard returned");
  equal("rating" in ins, false, "missing rating omitted");
  equal("learned_visits" in ins, false, "missing learned_visits omitted");
  await rejects(runtime.getPlaceInsights("missing_poi"), (e) => equal((e as ApiError).status, 404, "unknown insights"), "404 insights");
});
