// Shell checks for the traveller app (npm run test:e2e:shell, app/tests/shell.mjs). Starts its own Vite dev server, needs no backend:
// ?mock=1 for the full shell, and stubbed /api answers for capability gating. Fails on any console error.
// Writes app/screenshots/app-shell-390.png and app-shell-1280.png (git-ignored; docs/screens comes from tests/screenshots.mjs).
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";
import { createServer } from "vite";
import { returningUser, stubTiles } from "./helpers.mjs";

const ROOT = fileURLToPath(new URL("..", import.meta.url));
const SCREENS = fileURLToPath(new URL("../screenshots/", import.meta.url));
const PORT = 5184;
const BASE = `http://localhost:${PORT}/`;
const PHONE = { width: 390, height: 844 };
const LAPTOP = { width: 1280, height: 800 };
// spec 15: the dock shows inside a trip (#/map); Plan opens the wizard, the others are sheet sections
const TABS = ["itinerary", "trip", "group", "more"];
/** GET /api/weather: one clear day (the weather chip beside the search). */
const WEATHER = { provider: "open-meteo", condition: "clear", hourly: Array.from({ length: 24 }, (_, h) => ({ at: `2026-12-19T${String(h).padStart(2, "0")}:00:00`, condition: "clear", precipitation_mm: 0, temp_c: 20 })) };

const ALL_OFF = { version: 2, features: Object.fromEntries(["mode", "sim", "live", "reminders", "push", "checkup", "nl_parse", "results", "split", "traffic_google", "groups", "agent", "place_search"].map((f) => [f, false])) };

mkdirSync(SCREENS, { recursive: true });
const server = await createServer({ root: ROOT, server: { port: PORT, strictPort: true }, logLevel: "error" });
await server.listen();
let browser;
try {
  browser = await chromium.launch();
} catch {
  browser = await chromium.launch({ channel: "chrome" });
}
let passed = 0;
let failed = 0;

async function check(name, viewport, fn, { offline = false, routes = null, allowFailedLoads = false, fresh = false, reducedMotion = "no-preference" } = {}) {
  const context = await browser.newContext({ viewport, reducedMotion });
  if (!fresh) await returningUser(context); // fresh: a first visit ever (intro tests)
  await stubTiles(context);
  const page = await context.newPage();
  const errors = [];
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  page.on("pageerror", (e) => errors.push(String(e)));
  if (routes) await page.route("http://localhost:8000/**", routes);

  try {
    await fn(page, context);
    if (offline) await context.setOffline(false);
    // A stubbed 4xx answer makes the browser log "Failed to load resource"; only checks that stub one allow it.
    const real = allowFailedLoads ? errors.filter((e) => !e.startsWith("Failed to load resource")) : errors;
    assert.deepEqual(real, [], "no console errors");
    passed += 1;
    console.log(`PASS  ${name}`);
  } catch (e) {
    failed += 1;
    console.log(`FAIL  ${name}\n    ${e.message.split("\n").join("\n    ")}`);
  } finally {
    await context.close();
  }
}

async function noHorizontalOverflow(page) {
  const { scroll, client } = await page.evaluate(() => ({ scroll: document.documentElement.scrollWidth, client: document.documentElement.clientWidth }));
  assert.ok(scroll <= client, `no horizontal scroll (${scroll} > ${client})`);
}

async function activeTab(page) {
  return page.locator('.tab[aria-current="page"]').getAttribute("data-testid");
}

/** Wait until React has marked `tab` as the current tab (the hash changes first, the render follows). */
async function waitActive(page, tab) {
  await page.locator(`.tab[aria-current="page"][data-testid="tab-${tab}"]`).waitFor({ timeout: 5000 });
}

for (const [label, viewport] of [["390", PHONE], ["1280", LAPTOP]]) {
  await check(`mock shell at ${label} px: five tabs switch, mode toggle, empty states`, viewport, async (page) => {
    await page.goto(`${BASE}?mock=1#/map`);
    await page.locator('[data-testid="mode-toggle"][data-mode="sim"]').waitFor();
    assert.equal(await page.getByTestId("mode-sim").getAttribute("aria-pressed"), "true", "Simulation selected");
    assert.equal(await page.getByTestId("demo-badge").textContent(), "Demo", "demo badge");
    assert.equal(await page.locator(".home.is-simulation").count(), 1, "orange line state in Simulation");
    assert.equal(await page.locator(".tab").count(), 5, "five tabs");
    assert.equal(await activeTab(page), "tab-itinerary", "the itinerary first inside a trip");

    for (const tab of TABS) {
      await page.getByTestId(`tab-${tab}`).click();
      await waitActive(page, tab);
      assert.ok(["#/map"].includes(await page.evaluate(() => window.location.hash)), "sections are part of the map home: the address stays #/map");
      await noHorizontalOverflow(page);
      const box = await page.getByTestId(`tab-${tab}`).boundingBox();
      assert.ok(box && box.height >= 44 && box.width >= 44, `${tab} tap target is at least 44 px`);
    }

    await page.getByTestId("tab-itinerary").click();
    await waitActive(page, "itinerary");
    assert.match(await page.getByTestId("empty-state").textContent(), /No trip yet/);
    await page.getByRole("link", { name: "Plan a trip" }).click();
    await page.getByTestId("wizard").waitFor(); // planning is the wizard (spec 15)
    await page.goto(`${BASE}?mock=1#/map`);
    await page.getByTestId("tab-plan").click();
    await page.getByTestId("wizard").waitFor();
    await page.goto(`${BASE}?mock=1#/map`);

    await page.getByTestId("tab-more").click();
    await waitActive(page, "more");
    // the server card renders after capabilities resolve: wait for it before counting (flaked at 390 px)
    await page.waitForFunction(() => document.querySelectorAll('[data-testid^="feature-"][data-on="true"]').length >= 19, null, { timeout: 10000 }).catch(() => {});
    assert.equal(await page.locator('[data-testid^="feature-"][data-on="true"]').count(), 19, "all 19 features on in mock (events, learning, discover, places added in integration-v2; navigation in ux-maps-v1; alerts in sim-fixes-v1; place_search in M4)");

    // Layout (spec 5, U3): the map fills the screen; the sheet is at the bottom on phones, a left panel on wide screens.
    const map = await page.getByTestId("trip-map").boundingBox();
    if (viewport.width < 1024) {
      // spec 15 5.3: with the sheet at full the map is the live mini-map
      assert.ok(map.width <= 140 && map.height <= 184, "mini-map while the sheet is up");
    } else {
      assert.ok(map.x <= 0 && map.y <= 0 && map.width >= viewport.width - 1 && map.height >= viewport.height - 1, "full-screen map");
    }
    const sheet = await page.getByTestId("bottom-sheet").boundingBox();
    if (viewport.width < 1024) {
      assert.ok(sheet.y + sheet.height >= viewport.height - 1 && sheet.width >= viewport.width - 1, "bottom sheet");
    } else {
      assert.ok(sheet.x <= 24 && sheet.width <= 460 && sheet.height >= viewport.height * 0.8, "side panel");
    }

    const shot = viewport.width < 768 ? "itinerary" : "more";
    await page.getByTestId(`tab-${shot}`).click();
    await waitActive(page, shot);
    await page.screenshot({ path: `${SCREENS}app-shell-${label}.png` });
  });
}

await check("old routes: #/trip opens the Trip section of the map home and the address becomes #/map", PHONE, async (page) => {
  await page.goto(`${BASE}?mock=1#/trip`);
  await waitActive(page, "trip");
  await page.waitForFunction(() => window.location.hash === "#/map");
  assert.equal(await page.getByTestId("bottom-sheet").getAttribute("data-snap"), "half", "the sheet opens");
  await page.evaluate(() => (window.location.hash = "#/more"));
  await waitActive(page, "more");
  await page.waitForFunction(() => window.location.hash === "#/map");
  assert.equal(await page.getByTestId("bottom-sheet").getAttribute("data-snap"), "full");
});

await check("offline banner appears and goes", PHONE, async (page, context) => {
  await page.goto(`${BASE}?mock=1#/map`);
  await page.getByTestId("tab-plan").waitFor();
  assert.equal(await page.getByTestId("offline-banner").count(), 0, "no banner online");
  await context.setOffline(true);
  await page.getByTestId("offline-banner").waitFor();
  await context.setOffline(false);
  await page.getByTestId("offline-banner").waitFor({ state: "detached" });
}, { offline: true });

await check("capabilities all false: Group hidden, no mode toggle, nothing throws", PHONE, async (page) => {
  await page.goto(`${BASE}#/group`);
  await page.getByTestId("tab-plan").waitFor();
  await page.waitForFunction(() => !document.body.textContent.includes("Checking"), null, { timeout: 5000 }).catch(() => {});
  await page.getByTestId("tab-more").click();
  await page.getByText("Reported by the server.").waitFor();
  assert.equal(await page.locator(".tab").count(), 4, "four tabs");
  assert.equal(await page.getByTestId("tab-group").count(), 0, "Group hidden");
  assert.equal(await page.getByTestId("mode-toggle").count(), 0, "no mode toggle");
  // Every gated part of More is hidden: mode switch, push, insights.
  assert.equal(await page.getByTestId("mode-switch").count(), 0, "no mode switch");
  assert.equal(await page.getByTestId("permission-notifications").count(), 0, "no push permission");
  assert.equal(await page.getByTestId("insights").count(), 0, "no insights");
  await page.getByTestId("tab-trip").click();
  await page.locator('.tab[aria-current="page"][data-testid="tab-trip"]').waitFor();
  assert.equal(await page.getByTestId("simulator").count(), 0, "no simulator");
  await page.goto(`${BASE}#/plan/extras`);
  await page.getByTestId("wizard").waitFor();
  assert.equal(await page.getByTestId("free-text").count(), 0, "no plain-language box");
  await page.goto(`${BASE}#/group`);
  await page.getByTestId("tab-plan").waitFor();
  assert.equal(await activeTab(page), "tab-itinerary", "a hidden section route shows the itinerary");
}, {
  routes: (route) => {
    const url = route.request().url();
    if (url.endsWith("/api/capabilities")) return route.fulfill({ json: ALL_OFF });
    if (url.endsWith("/api/health")) return route.fulfill({ json: { status: "ok" } });
    if (url.includes("/api/weather?")) return route.fulfill({ json: WEATHER });
    return route.abort();
  },
  allowFailedLoads: true, // the wizard asks for /api/regions and the pace profiles, which this stub refuses
});

await check("old backend (capabilities 404): v1 fallback, Group hidden", PHONE, async (page) => {
  await page.goto(`${BASE}#/map`);
  await page.getByTestId("tab-more").click();
  await page.getByText("The server did not say").waitFor();
  assert.equal(await page.getByTestId("tab-group").count(), 0, "Group hidden");
}, { routes: (route) => route.fulfill({ status: 404, json: { detail: "Not Found" } }), allowFailedLoads: true });

await check("server with groups and mode: Group shown, toggle says Live", PHONE, async (page) => {
  await page.goto(`${BASE}#/map`);
  await page.locator('[data-testid="mode-toggle"][data-mode="live"]').waitFor();
  assert.equal(await page.getByTestId("mode-live").getAttribute("aria-pressed"), "true", "Live selected");
  assert.equal(await page.locator(".home.is-simulation").count(), 0, "no orange line in Live");
  assert.equal(await page.getByTestId("tab-group").count(), 1, "Group shown");
}, {
  routes: (route) => {
    const url = route.request().url();
    if (url.endsWith("/api/capabilities")) return route.fulfill({ json: { version: 2, features: { ...ALL_OFF.features, groups: true, mode: true } } });
    if (url.endsWith("/api/mode")) return route.fulfill({ json: { mode: "live", clock: "2026-12-19T09:00:00", weather: "live", traffic: "osrm", ai: "gemini", ai_wanted: "gemini", gps: "device" } });
    if (url.endsWith("/api/health")) return route.fulfill({ json: { status: "ok" } });
    if (url.includes("/api/weather?")) return route.fulfill({ json: WEATHER });
    return route.abort();
  },
});

// E5 (docs/webapp/1_INTEGRATION_AND_BUILD.md): switching to Simulation with the simulator stopped switches anyway and
// shows a clear warning with "Check again" and "Switch back to Live"; nothing throws.
{
  const LIVE = { mode: "live", modes: ["live", "sim"], clock: "2026-12-19T09:00:00", weather: "mock", traffic: "osrm", ai: "offline", ai_wanted: "offline", gps: "device", sim_url: "http://localhost:8100", sim_public_url: "http://localhost:8100", sim_reachable: null };
  const SIM_DOWN = { ...LIVE, mode: "sim", clock: null, traffic: "sim", gps: "simulator", sim_reachable: false, warning: "The simulator is not reachable at http://localhost:8100; checks are skipped until it is." };
  let current = LIVE;
  await check("simulator stopped: switching to Simulation warns, Check again and Switch back to Live work", PHONE, async (page) => {
    current = LIVE;
    await page.goto(`${BASE}#/map`);
    await page.locator('[data-testid="mode-toggle"][data-mode="live"]').waitFor();
    await page.getByTestId("mode-toggle").getByTestId("mode-sim").click();
    await page.locator('[data-testid="mode-toggle"][data-mode="sim"]').waitFor();
    const warning = page.getByTestId("mode-warning");
    await warning.filter({ hasText: "The simulator is not reachable at http://localhost:8100. Checks are paused until it is." }).waitFor();
    assert.equal(await page.locator(".home.is-simulation").count(), 1, "the switch happened");
    await page.getByTestId("mode-recheck").click();
    await warning.waitFor(); // still down: still warned
    await page.getByTestId("mode-back-live").click();
    await page.locator('[data-testid="mode-toggle"][data-mode="live"]').waitFor();
    await warning.waitFor({ state: "detached" });
    await page.getByTestId("tab-trip").click();
    await page.getByTestId("tab-more").click();
    await page.getByTestId("mode-now").filter({ hasText: "Live" }).waitFor();
  }, {
    routes: (route) => {
      const request = route.request();
      const url = request.url();
      if (url.endsWith("/api/capabilities")) return route.fulfill({ json: { version: 2, features: { ...ALL_OFF.features, mode: true } } });
      if (url.endsWith("/api/mode")) {
        if (request.method() === "POST") current = JSON.parse(request.postData() ?? "{}").mode === "sim" ? SIM_DOWN : LIVE;
        return route.fulfill({ json: current });
      }
      if (url.endsWith("/api/health")) return route.fulfill({ json: { status: "ok" } });
      if (url.includes("/api/weather?")) return route.fulfill({ json: WEATHER });
    if (url.includes("/api/weather?")) return route.fulfill({ json: WEATHER });
      return route.abort();
    },
  });
}

// ---------- E9: intro (docs/webapp/2_DESIGN.md section 5) ----------

await check("first visit: splash once, then the Launch page; a reload has no intro", PHONE, async (page) => {
  await page.goto(BASE);
  await page.getByTestId("splash").waitFor();
  await page.getByTestId("splash").waitFor({ state: "detached", timeout: 3000 }); // at most 1.6 s
  await page.getByTestId("launch").waitFor(); // spec 15: Splash -> Launch; the welcome content is behind How it works
  await page.getByTestId("plan-a-trip").click();
  await page.getByTestId("wizard").waitFor();
  await page.reload();
  await page.getByTestId("wizard").waitFor();
  assert.equal(await page.getByTestId("splash").count(), 0, "splash only once per session");
}, { fresh: true, routes: (route) => route.abort(), allowFailedLoads: true });

await check("splash is skipped by a tap; See how it works: three cards, Next, Start planning", PHONE, async (page) => {
  await page.goto(BASE);
  await page.getByTestId("splash").waitFor();
  const t0 = Date.now();
  await page.mouse.click(200, 400);
  await page.getByTestId("splash").waitFor({ state: "detached", timeout: 1000 });
  assert.ok(Date.now() - t0 < 1000, "a tap ends the splash at once");
  await page.getByTestId("how-it-works").click();
  await page.getByTestId("onboarding-card-1").getByText("Tell us what you like").waitFor();
  await page.getByTestId("onboarding-next").click();
  await page.getByTestId("onboarding-card-2").getByText("Get a day-by-day plan").waitFor();
  await page.getByTestId("onboarding-next").click();
  await page.getByTestId("onboarding-card-3").getByText("Stay on track").waitFor();
  await page.getByTestId("onboarding-start").click();
  await page.getByTestId("wizard").waitFor();
  assert.equal(await page.evaluate(() => localStorage.getItem("orbis.onboarded")), "1");
  await page.goto(`${BASE}#/more`);
  await page.getByTestId("open-how").click();
  await page.getByTestId("onboarding-skip").click();
  await page.getByTestId("wizard").waitFor();
}, { fresh: true, routes: (route) => route.abort(), allowFailedLoads: true });

await check("intro never blocks ?mock=1 or ?trip=CODE", PHONE, async (page) => {
  await page.goto(`${BASE}?mock=1`);
  await page.getByTestId("launch").waitFor();
  assert.equal(await page.getByTestId("welcome").count(), 0, "no welcome in demo mode");
  await page.goto(`${BASE}?mock=1&trip=ABC123`);
  await page.getByTestId("tab-group").waitFor();
  assert.equal(await page.getByTestId("splash").count(), 0, "no splash over an invite");
  assert.equal(await page.getByTestId("welcome").count(), 0, "no welcome over an invite");
}, { fresh: true });

await check("reduced motion: the still logo for a moment, no running animation", PHONE, async (page) => {
  await page.goto(BASE);
  await page.getByTestId("splash").waitFor();
  const ring = await page.getByTestId("splash").locator(".logo-ring").evaluate((el) => getComputedStyle(el).animationDuration);
  assert.equal(ring, "0.001s", "animations cut to 1 ms");
  await page.getByTestId("splash").waitFor({ state: "detached", timeout: 1500 }); // 600 ms + fade
}, { fresh: true, reducedMotion: "reduce", routes: (route) => route.abort(), allowFailedLoads: true });

await check("manifest and icons are served and linked", PHONE, async (page) => {
  await page.goto(`${BASE}?mock=1`);
  assert.equal(await page.locator('link[rel="manifest"]').getAttribute("href"), "/manifest.webmanifest");
  assert.equal(await page.locator('meta[name="viewport"]').getAttribute("content"), "width=device-width, initial-scale=1.0, viewport-fit=cover");
  const manifest = await (await page.request.get(`${BASE}manifest.webmanifest`)).json();
  assert.equal(manifest.name, "Orbis");
  assert.equal(manifest.start_url, "/");
  assert.equal(manifest.scope, "/");
  assert.equal(manifest.display, "standalone");
  assert.ok(manifest.icons.some((i) => i.purpose === "maskable"), "maskable icon");
  for (const src of [...manifest.icons.map((i) => i.src), "/icons/apple-touch-icon.png", "/icons/icon.svg"]) {
    const response = await page.request.get(`${BASE}${src.slice(1)}`);
    assert.equal(response.status(), 200, src);
  }
});

await browser.close();
await server.close();
console.log(`\n${passed} passed, ${failed} failed. Screenshots: ${SCREENS}`);
if (failed > 0) process.exitCode = 1;
