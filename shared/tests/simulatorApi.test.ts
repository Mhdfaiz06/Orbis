import { ApiError } from "../runtimeApi";
import { SIM_KEY_NEEDED, createSimulatorApi, virtualNow } from "../simulatorApi";
import { equal, rejects, test } from "./harness";

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

type Seen = { url: string; method: string; body: string | null; headers: Record<string, string> };

function recorder(status = 200, body: unknown = {}) {
  const seen: Seen[] = [];
  const fetchFn = async (url: string, init?: RequestInit) => {
    seen.push({ url, method: init?.method ?? "GET", body: (init?.body as string | undefined) ?? null, headers: (init?.headers ?? {}) as Record<string, string> });
    return json(status, body);
  };
  return { seen, fetchFn };
}

test("simulator: paths, methods and bodies follow simulator/server.py", async () => {
  const { seen, fetchFn } = recorder();
  const sim = createSimulatorApi("http://sim:8100", () => "", fetchFn);
  await sim.health();
  await sim.state();
  await sim.scenarios();
  await sim.setClock({ speed: 60, paused: false });
  await sim.weather({ date: "2026-12-19", from: "11:00", to: "14:00", condition: "rain" });
  await sim.traffic({ from: "2026-12-19T08:00", to: "2026-12-19T20:00", factor: 1.8 });
  await sim.closure({ poi_id: "munnar_070", from: "2026-12-19T00:00", to: "2026-12-19T23:59", reason: "Landslide" });
  await sim.crowd({ poi_id: "munnar_012", from: "2026-12-19T10:00", to: "2026-12-19T15:00", level: "high" });
  await sim.traveller({ itinerary_id: "abc", style: "punctual" });
  await sim.scenario("rain at noon", { itinerary_id: "abc" });
  await sim.reset();
  equal(seen.map((s) => `${s.method} ${s.url.replace("http://sim:8100", "")}`), [
    "GET /health",
    "GET /sim/state",
    "GET /sim/scenarios",
    "POST /sim/control/clock",
    "POST /sim/control/weather",
    "POST /sim/control/traffic",
    "POST /sim/control/closure",
    "POST /sim/control/crowd",
    "POST /sim/control/traveller",
    "POST /sim/control/scenario/rain%20at%20noon",
    "POST /sim/control/reset",
  ], "requests");
  equal(seen[4].body, JSON.stringify({ date: "2026-12-19", from: "11:00", to: "14:00", condition: "rain" }), "weather body");
  equal(seen[10].body, "{}", "reset sends an empty JSON body");
});

test("simulator: the key goes only on control calls, read at call time", async () => {
  const { seen, fetchFn } = recorder();
  let key = "";
  const sim = createSimulatorApi("http://sim", () => key, fetchFn);
  await sim.reset();
  key = " s3cret ";
  await sim.state();
  await sim.reset();
  equal(seen[0].headers["X-Sim-Token"], undefined, "no key yet");
  equal(seen[1].headers["X-Sim-Token"], undefined, "reads never carry it");
  equal(seen[2].headers["X-Sim-Token"], "s3cret", "trimmed key on control");
});

test("simulator: 401 asks for the key; a wrong key says so; down is a network error naming the address", async () => {
  const denied = recorder(401, { error: { code: "unauthorized", message: "needs X-Sim-Token", details: {} } });
  await rejects(createSimulatorApi("http://sim", () => "", denied.fetchFn).reset(), (e) => {
    equal([(e as ApiError).status, (e as ApiError).message], [401, SIM_KEY_NEEDED], "no key");
  }, "401 without key");
  await rejects(createSimulatorApi("http://sim", () => "bad", denied.fetchFn).reset(), (e) => {
    equal((e as ApiError).message, "The simulator key was not accepted.", "wrong key");
  }, "401 with key");

  const down = createSimulatorApi("http://sim:8100", () => "", async () => {
    throw new TypeError("fetch failed");
  });
  await rejects(down.state(), (e) => {
    equal((e as ApiError).code, "network", "network");
    equal((e as ApiError).message, "The simulator did not answer. (http://sim:8100)", "names the address");
  }, "down");

  const bad = recorder(422, { error: { code: "invalid_request", message: "The request is not valid.", details: {} } });
  await rejects(createSimulatorApi("http://sim", () => "", bad.fetchFn).weather({ date: "x", from: "1", to: "2", condition: "rain" }), (e) => {
    equal((e as ApiError).message, "The request is not valid.", "envelope message shown as is");
  }, "422");
});

test("virtualNow runs at the clock's speed and stands still when paused", () => {
  const clock = { now: "2026-12-19T09:00:00", speed: 60, paused: false };
  equal(virtualNow(clock, 1_000, 61_000), "2026-12-19T10:00:00", "one real minute at 60x is an hour");
  equal(virtualNow({ ...clock, paused: true }, 1_000, 61_000), "2026-12-19T09:00:00", "paused");
  equal(virtualNow(clock, 5_000, 1_000), "2026-12-19T09:00:00", "never runs backwards");
});
