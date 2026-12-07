// Shell checks for the traveller app (npm run test:e2e:shell, app/tests/shell.mjs). Starts its own Vite dev server, needs no backend:
// ?mock=1 for the full shell, and stubbed /api answers for capability gating. Fails on any console error.
// Writes app/screenshots/app-shell-390.png and app-shell-1280.png (git-ignored; docs/screens comes from tests/screenshots.mjs).
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";
import { createServer } from "vite";

const ROOT = fileURLToPath(new URL("..", import.meta.url));
const SCREENS = fileURLToPath(new URL("../screenshots/", import.meta.url));
const PORT = 5184;
const BASE = `http://localhost:${PORT}/`;
const PHONE = { width: 390, height: 844 };
const LAPTOP = { width: 1280, height: 800 };
const TABS = ["plan", "itinerary", "trip", "group", "more"];
const ALL_OFF = { version: 2, features: Object.fromEntries(["mode", "sim", "live", "reminders", "push", "checkup", "nl_parse", "results", "split", "traffic_google", "groups", "agent"].map((f) => [f, false])) };

mkdirSync(SCREENS, { recursive: true });
const server = await createServer({ root: ROOT, server: { port: PORT, strictPort: true }, logLevel: "error" });
await server.listen();
const browser = await chromium.launch();
let passed = 0;
let failed = 0;

async function check(name, viewport, fn, { offline = false, routes = null, allowFailedLoads = false } = {}) {
  const context = await browser.newContext({ viewport });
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
  await check(`mock shell at ${label} px: five tabs switch, mode chip, empty states`, viewport, async (page) => {
    await page.goto(`${BASE}?mock=1`);
    await page.getByTestId("mode-chip").filter({ hasText: "Simulation · demo" }).waitFor();
    assert.equal(await page.locator(".tab").count(), 5, "five tabs");
    assert.equal(await activeTab(page), "tab-plan", "Plan first");

    for (const tab of TABS) {
      await page.getByTestId(`tab-${tab}`).click();
      await page.waitForFunction((t) => window.location.hash === `#/${t}`, tab);
      await waitActive(page, tab);
      await noHorizontalOverflow(page);
      const box = await page.getByTestId(`tab-${tab}`).boundingBox();
      assert.ok(box && box.height >= 44 && box.width >= 44, `${tab} tap target is at least 44 px`);
    }

    await page.getByTestId("tab-itinerary").click();
    await waitActive(page, "itinerary");
    assert.match(await page.getByTestId("empty-state").textContent(), /No trip yet/);
    await page.getByRole("link", { name: "Plan a trip" }).click();
    await waitActive(page, "plan");

    await page.getByTestId("tab-more").click();
    await waitActive(page, "more");
    assert.equal(await page.locator('[data-testid^="feature-"][data-on="true"]').count(), 12, "all 12 features on in mock");

    // Layout: bottom bar on phones, left rail on wide screens.
    const bar = await page.locator(".tab-bar").boundingBox();
    if (viewport.width < 768) {
      assert.ok(bar.y + bar.height >= viewport.height - 1 && bar.width >= viewport.width - 1, "bottom tab bar");
    } else {
      assert.ok(bar.x === 0 && bar.width < 120 && bar.height >= viewport.height - 1, "left rail");
      const content = await page.locator(".content").boundingBox();
      assert.ok(content.x >= bar.width, "content is right of the rail");
      assert.ok(content.width <= 960, "content max width");
    }

    const shot = viewport.width < 768 ? "itinerary" : "more";
    await page.getByTestId(`tab-${shot}`).click();
    await waitActive(page, shot);
    await page.screenshot({ path: `${SCREENS}app-shell-${label}.png` });
  });
}

await check("deep link #/trip opens the Trip tab; back button returns", PHONE, async (page) => {
  await page.goto(`${BASE}?mock=1#/trip`);
  await page.locator('.tab[aria-current="page"]').waitFor();
  assert.equal(await activeTab(page), "tab-trip");
  await page.getByTestId("tab-more").click();
  await waitActive(page, "more");
  await page.goBack();
  await waitActive(page, "trip");
});

await check("offline banner appears and goes", PHONE, async (page, context) => {
  await page.goto(`${BASE}?mock=1`);
  await page.getByTestId("tab-plan").waitFor();
  assert.equal(await page.getByTestId("offline-banner").count(), 0, "no banner online");
  await context.setOffline(true);
  await page.getByTestId("offline-banner").waitFor();
  await context.setOffline(false);
  await page.getByTestId("offline-banner").waitFor({ state: "detached" });
}, { offline: true });

await check("capabilities all false: Group hidden, no mode chip, nothing throws", PHONE, async (page) => {
  await page.goto(`${BASE}#/group`);
  await page.getByTestId("tab-plan").waitFor();
  await page.waitForFunction(() => !document.body.textContent.includes("Checking"), null, { timeout: 5000 }).catch(() => {});
  await page.getByTestId("tab-more").click();
  await page.getByText("Reported by the server.").waitFor();
  assert.equal(await page.locator(".tab").count(), 4, "four tabs");
  assert.equal(await page.getByTestId("tab-group").count(), 0, "Group hidden");
  assert.equal(await page.getByTestId("mode-chip").count(), 0, "no mode chip");
  // Every gated part of More is hidden: mode switch, push, insights.
  assert.equal(await page.getByTestId("mode-switch").count(), 0, "no mode switch");
  assert.equal(await page.getByTestId("permission-notifications").count(), 0, "no push permission");
  assert.equal(await page.getByTestId("insights").count(), 0, "no insights");
  await page.getByTestId("tab-plan").click();
  await page.getByTestId("plan-submit").waitFor();
  assert.equal(await page.getByTestId("nl-text").count(), 0, "no plain-language box");
  await page.getByTestId("tab-trip").click();
  await page.locator('.tab[aria-current="page"][data-testid="tab-trip"]').waitFor();
  assert.equal(await page.getByTestId("simulator").count(), 0, "no simulator");
  await page.goto(`${BASE}#/group`);
  await page.getByTestId("tab-plan").waitFor();
  assert.equal(await activeTab(page), "tab-plan", "hidden tab route shows Plan");
}, {
  routes: (route) => {
    const url = route.request().url();
    if (url.endsWith("/api/capabilities")) return route.fulfill({ json: ALL_OFF });
    if (url.endsWith("/api/health")) return route.fulfill({ json: { status: "ok" } });
    return route.abort();
  },
});

await check("old backend (capabilities 404): v1 fallback, Group hidden", PHONE, async (page) => {
  await page.goto(BASE);
  await page.getByTestId("tab-more").click();
  await page.getByText("The server did not say").waitFor();
  assert.equal(await page.getByTestId("tab-group").count(), 0, "Group hidden");
}, { routes: (route) => route.fulfill({ status: 404, json: { detail: "Not Found" } }), allowFailedLoads: true });

await check("server with groups and mode: Group shown, chip says Live", PHONE, async (page) => {
  await page.goto(BASE);
  await page.getByTestId("mode-chip").waitFor();
  assert.equal(await page.getByTestId("mode-chip").textContent(), "Live");
  assert.equal(await page.getByTestId("tab-group").count(), 1, "Group shown");
}, {
  routes: (route) => {
    const url = route.request().url();
    if (url.endsWith("/api/capabilities")) return route.fulfill({ json: { version: 2, features: { ...ALL_OFF.features, groups: true, mode: true } } });
    if (url.endsWith("/api/mode")) return route.fulfill({ json: { mode: "live", clock: "2026-12-19T09:00:00", weather: "live", traffic: "osrm", ai: "gemini", ai_wanted: "gemini", gps: "device" } });
    if (url.endsWith("/api/health")) return route.fulfill({ json: { status: "ok" } });
    return route.abort();
  },
});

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
