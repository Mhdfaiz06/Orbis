import { ApiError, NETWORK_MESSAGE, createHttpRuntime, navigateUrl, parseApiError } from "../runtimeApi";
import { equal, ok, rejects, test } from "./harness";

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

test("error envelope: code, message, details and status come from the server", async () => {
  const error = await parseApiError(
    json(409, { error: { code: "conflict", message: "This only works in Simulation mode.", details: { head_version: 3 } } }),
  );
  ok(error instanceof ApiError, "is an ApiError");
  equal(error.code, "conflict", "code");
  equal(error.message, "This only works in Simulation mode.", "message shown as is");
  equal(error.status, 409, "status");
  equal(error.details, { head_version: 3 }, "details");
});

test("error envelope without a message falls back to a plain sentence for the code", async () => {
  const error = await parseApiError(json(404, { error: { code: "not_found" } }));
  equal(error.code, "not_found", "code");
  ok(error.message.length > 0 && !error.message.includes("{"), "a sentence, not JSON");
});

test("FastAPI {detail} string is used as the message, code from the status", async () => {
  const error = await parseApiError(json(422, { detail: "Pick at least one interest." }));
  equal(error.code, "validation", "422 -> validation");
  equal(error.message, "Pick at least one interest.", "detail text");
});

test("non-JSON error body (HTML page) still gives a readable ApiError", async () => {
  const error = await parseApiError(new Response("<html>Bad gateway</html>", { status: 503 }));
  equal(error.code, "unavailable", "503 -> unavailable");
  ok(!error.message.includes("<html>"), "no HTML in the message");
});

test("unknown status maps to internal", async () => {
  const error = await parseApiError(new Response("", { status: 500 }));
  equal(error.code, "internal", "500 -> internal");
});

test("client: unreachable server becomes a network ApiError", async () => {
  const api = createHttpRuntime(async () => {
    throw new TypeError("Failed to fetch");
  }, "http://test");
  await rejects(api.getMode(), (e) => {
    ok(e instanceof ApiError, "ApiError");
    equal((e as ApiError).code, "network", "code network");
    equal((e as ApiError).status, 0, "status 0");
    equal((e as ApiError).message, NETWORK_MESSAGE, "message");
  }, "getMode");
});

test("client: failed response rejects with the parsed envelope", async () => {
  const api = createHttpRuntime(async () => json(409, { error: { code: "conflict", message: "This only works in Simulation mode.", details: {} } }), "http://test");
  await rejects(api.getLive("abc"), (e) => {
    equal((e as ApiError).code, "conflict", "code");
    equal((e as ApiError).message, "This only works in Simulation mode.", "message");
  }, "getLive");
});

test("client: paths, methods, bodies and headers follow the contract", async () => {
  const seen: { url: string; method: string; body: string | null; headers: Record<string, string> }[] = [];
  const api = createHttpRuntime(async (url, init) => {
    seen.push({ url, method: init?.method ?? "GET", body: (init?.body as string | undefined) ?? null, headers: (init?.headers ?? {}) as Record<string, string> });
    return json(200, {});
  }, "http://test");

  await api.getCapabilities();
  await api.setMode({ mode: "sim" });
  await api.getMonitorStatus();
  await api.getCheckup("abc");
  await api.postPosition("abc", { lat: 10.0889, lon: 77.0595 });
  await api.getLive("a b");
  await api.getNotifications("abc", 12);
  await api.dispatchReminders("dev");
  await api.nlParse("3 days in Munnar");

  equal(seen.map((s) => `${s.method} ${s.url.replace("http://test", "")}`), [
    "GET /api/capabilities",
    "POST /api/mode",
    "GET /api/monitor/status",
    "GET /api/itineraries/abc/checkup",
    "POST /api/itineraries/abc/position",
    "GET /api/itineraries/a%20b/live",
    "GET /api/notifications?itinerary_id=abc&since=12",
    "POST /api/reminders/dispatch",
    "POST /api/nl/parse",
  ], "requests");
  equal(seen[1].body, JSON.stringify({ mode: "sim" }), "mode body");
  equal(seen[1].headers["Content-Type"], "application/json", "JSON content type");
  equal(seen[7].headers["X-Monitor-Token"], "dev", "monitor token header");
  equal(seen[8].body, JSON.stringify({ text: "3 days in Munnar" }), "parse body");
});

test("navigateUrl opens Google Maps driving directions to the stop", () => {
  equal(
    navigateUrl(10.0889, 77.0595),
    "https://www.google.com/maps/dir/?api=1&destination=10.0889,77.0595&travelmode=driving",
    "url",
  );
});

test("client: the backend has no /api/sim routes; simulator() talks to the simulator service", async () => {
  const seen: string[] = [];
  const api = createHttpRuntime(async (url, init) => {
    seen.push(`${init?.method ?? "GET"} ${url}`);
    return json(200, { clock: { now: "2026-12-19T09:00:00", speed: 1, paused: false } });
  }, "http://test");
  const sim = api.simulator("http://sim.test:8100/");
  equal(sim.baseUrl, "http://sim.test:8100", "trailing slash dropped");
  await sim.state();
  equal(seen, ["GET http://sim.test:8100/sim/state"], "the simulator's own address, not the backend's");
});

test("client: place details, review list and review use the documented paths and the token header", async () => {
  const seen: { url: string; method: string; headers: Record<string, string>; body: string | null }[] = [];
  const api = createHttpRuntime(async (url, init) => {
    seen.push({ url, method: init?.method ?? "GET", headers: (init?.headers ?? {}) as Record<string, string>, body: (init?.body as string) ?? null });
    return json(200, {});
  }, "http://test");
  await api.getPlace("munnar 012");
  await api.getPlaceReview();
  await api.reviewPlace("munnar_012", { action: "approve" }, "tok");
  equal(seen.map((s) => `${s.method} ${s.url.replace("http://test", "")}`), [
    "GET /api/places/munnar%20012",
    "GET /api/places/review",
    "POST /api/places/munnar_012/review",
  ], "paths");
  equal(seen[2].headers["X-Monitor-Token"], "tok", "token header");
  equal(seen[2].body, JSON.stringify({ action: "approve" }), "body");
});

test("client: M4 search, import, 503 unavailable and place insights follow the contract", async () => {
  const seen: { url: string; method: string; body: string | null }[] = [];
  const api = createHttpRuntime(async (url, init) => {
    seen.push({ url, method: init?.method ?? "GET", body: (init?.body as string) ?? null });
    return json(200, {});
  }, "http://test");

  await api.searchPlaces("Tea Museum", 10.0889, 77.0595);
  await api.importPlace("ChIJ_123", "munnar");
  await api.getPlaceInsights("munnar_012");

  equal(seen.map((s) => `${s.method} ${s.url.replace("http://test", "")}`), [
    "GET /api/places/search?q=Tea+Museum&lat=10.0889&lon=77.0595",
    "POST /api/places/import",
    "GET /api/places/munnar_012/insights",
  ], "M4 paths");
  equal(seen[1].body, JSON.stringify({ google_place_id: "ChIJ_123", region: "munnar" }), "import body");

  const unavailableApi = createHttpRuntime(
    async () => json(503, { error: { code: "unavailable", message: "Place import is not set up on this server.", details: {} } }),
    "http://test",
  );
  await rejects(unavailableApi.importPlace("ChIJ_123", "munnar"), (e) => {
    const err = e as ApiError;
    equal([err.code, err.status, err.message], ["unavailable", 503, "Place import is not set up on this server."], "503 envelope");
  }, "import 503");
});
