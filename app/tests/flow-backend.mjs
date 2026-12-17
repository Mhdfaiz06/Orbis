// 7.2 The minimum traveller journey against the real backend (npm run test:e2e:backend), on the production build the
// backend serves at /. Starts the backend itself in demo settings (memory store, mock weather, canned recommender,
// ALNS_ITERATIONS=20) on port 8012 and stops it by process id. Needs `npm run build` first.
// Skips (exit 0, with the reason) when the build is missing or the backend cannot start.
// plan through the form -> itinerary -> remove a stop and take a replacement -> Undo -> history and restore -> Trip
// screen -> reload: My trips reopens the trip from the server. Features the server does not have stay hidden.
import assert from "node:assert/strict";
import { existsSync } from "node:fs";
import { chromium } from "playwright";
import { APP, dayStops, makeRunner, noOverflow, startBackend, stopCount, stubTiles, tab, raiseItinerary } from "./helpers.mjs";

const PORT = 8012;

if (!existsSync(`${APP}dist/index.html`)) {
  console.log("SKIP  app/dist is missing: run npm run build first");
  process.exit(0);
}

const backend = await startBackend(PORT, { LEARN_REFRESH_S: "0" }); // plans read new trip events at once
if (!backend.base) {
  console.log(`SKIP  ${backend.reason}`);
  process.exit(0);
}

const browser = await chromium.launch();
const { check, summary } = makeRunner(browser);

try {
  const capabilities = await (await fetch(`${backend.base}/api/capabilities`)).json();

  await check("journey (backend): plan -> remove with replacement -> undo -> restore -> trip -> My trips", async (page, context) => {
    await stubTiles(context);
    await page.goto(`${backend.base}/`);
    await page.getByTestId("plan-submit").waitFor();
    if (!capabilities.features.nl_parse) assert.equal(await page.getByTestId("nl-text").count(), 0, "no plain-language box without nl_parse");

    await page.getByTestId("plan-submit").click();
    await page.getByTestId("planning").waitFor();
    await page.getByTestId("planning").waitFor({ state: "detached", timeout: 120000 }); // the real planner
    await page.locator('.tab[aria-current="page"][data-testid="tab-itinerary"]').waitFor();
    await raiseItinerary(page);
    await page.getByTestId("itinerary").waitFor();
    await noOverflow(page);

    const before = await dayStops(page, 1);
    assert.ok(before.length >= 2, `day 1 has stops (${before.length})`);
    await page.getByTestId("day-list-1").getByTestId("stop-actions").first().click();
    await page.getByTestId("action-remove").click();
    await page.getByTestId("suggestions-sheet").waitFor();
    await page.getByTestId("add-suggestion").first().waitFor({ timeout: 30000 });
    const replacement = (await page.getByTestId("suggestions-sheet").locator(".suggestion .stop-name").first().textContent()).trim();
    await page.getByTestId("add-suggestion").first().click();
    await page.getByTestId("suggestions-sheet").waitFor({ state: "detached", timeout: 30000 });
    await page.getByTestId("snackbar").filter({ hasText: `Added ${replacement}` }).waitFor({ timeout: 30000 });
    assert.ok((await dayStops(page, 1)).includes(replacement), "replacement added");

    await page.getByTestId("undo").click();
    await page.waitForFunction((n) => ![...document.querySelectorAll('[data-testid="day-list-1"] [data-testid="stop-name"]')].some((e) => e.textContent === n), replacement, { timeout: 30000 });

    await page.getByTestId("open-history").click();
    await page.getByTestId("history-sheet").waitFor();
    await page.getByTestId("version-1").locator(".version-button").click();
    await page.getByTestId("version-preview").waitFor();
    await page.getByTestId("restore-version").click();
    await page.getByTestId("history-sheet").waitFor({ state: "detached", timeout: 30000 });
    await page.getByTestId("snackbar").filter({ hasText: "Restored version 1" }).waitFor({ timeout: 30000 });
    await stopCount(page, 1, before.length);

    await tab(page, "trip");
    await page.getByTestId("next-stop-name").or(page.locator(".next-name")).first().waitFor();
    if (!capabilities.features.sim) assert.equal(await page.getByTestId("simulator").count(), 0, "no simulator without sim");

    await page.reload();
    await tab(page, "itinerary");
    await page.getByTestId("itinerary").waitFor({ timeout: 30000 });
    assert.deepEqual(await dayStops(page, 1), before, "the server copy reopens after a reload");
    await tab(page, "more");
    await page.getByTestId("my-trip").first().waitFor(); // More loads on first open
    assert.equal(await page.getByTestId("my-trip").count(), 1, "one trip in My trips");
    if (!capabilities.features.mode) assert.equal(await page.getByTestId("mode-switch").count(), 0, "no mode switch without mode");
  });

  // A server that has a v2 feature only in part (seen on the lakshmi-v1 trial merge, 2026-12-08): /api/mode without
  // clock and the other section 3 fields, and 404 from /api/notifications and /checkup although the capabilities
  // turn them on. The Trip screen must not throw, falls back to the device clock, hides those cards and stops polling.
  await check(
    "partial v2 server: mode without clock, notifications and check-up 404 -> Trip still works",
    async (page, context) => {
      await stubTiles(context);
      const hits = { notifications: 0, checkup: 0 };
      const notFound = { status: 404, json: { error: { code: "not_found", message: "This address is not part of the Orbis API.", details: {} } } };
      await page.route(`${backend.base}/api/**`, (route) => {
        const path = new URL(route.request().url()).pathname;
        if (path === "/api/capabilities")
          return route.fulfill({ json: { version: 2, features: { ...capabilities.features, mode: true, reminders: true, checkup: true } } });
        if (path === "/api/mode") return route.fulfill({ json: { mode: "live", modes: ["live", "sim"], sim_url: "http://localhost:8100", sim_reachable: null } });
        if (path === "/api/notifications") return (hits.notifications += 1), route.fulfill(notFound);
        if (path.endsWith("/checkup")) return (hits.checkup += 1), route.fulfill(notFound);
        return route.continue();
      });
      const warnings = [];
      page.on("console", (m) => m.type() === "warning" && warnings.push(m.text()));

      await page.goto(`${backend.base}/`);
      await page.getByTestId("plan-submit").click();
      await page.getByTestId("planning").waitFor({ state: "detached", timeout: 120000 });
      await raiseItinerary(page);
      await page.getByTestId("itinerary").waitFor();
      await tab(page, "trip");
      await page.getByTestId("trip-screen").waitFor();
      await page.getByTestId("next-stop-name").or(page.locator(".next-name")).first().waitFor();
      await page.waitForTimeout(6500); // longer than one 5 s notification poll
      assert.equal(await page.getByTestId("notifications").count(), 0, "notifications card hidden after a 404");
      assert.equal(await page.getByTestId("checkup").count(), 0, "check-up card hidden after a 404");
      assert.equal(hits.notifications, 1, "notifications polled once, then stopped");
      assert.ok(warnings.some((w) => w.includes("GET /api/mode lacks clock")), "the missing clock is logged");
    },
    { allowFailedLoads: true }, // the two expected 404 loads; script errors still fail the check
  );

  // Last: it teaches the server that travellers visit every Munnar place, which changes later plans.
  await check("learning: places past travellers kept visiting say \"Popular with travellers\" on the card and in the sheet", async (page, context) => {
    await stubTiles(context);
    const pois = await (await fetch(`${backend.base}/api/pois?region=munnar`)).json();
    const ts = new Date().toISOString();
    const events = pois.flatMap((p) => [0, 1, 2, 3, 4].map((n) => ({ install_id: `e2e-${n}`, type: "stop_visited", itinerary_id: `e2e-${n}`, poi_key: p.poi_id, ts })));
    for (let i = 0; i < events.length; i += 50) {
      const r = await fetch(`${backend.base}/api/events`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ events: events.slice(i, i + 50) }) });
      assert.equal(r.status, 202, "events accepted");
    }

    await page.goto(`${backend.base}/`);
    await page.getByTestId("plan-submit").click();
    await page.getByTestId("planning").waitFor({ state: "detached", timeout: 120000 });
    await raiseItinerary(page);
    await page.getByTestId("itinerary").waitFor();
    const first = page.getByTestId("day-list-1").locator(".stop-card").first();
    await first.getByTestId("stop-popular").waitFor();
    assert.equal((await first.getByTestId("stop-popular").textContent()).trim(), "Popular with travellers");
    await first.getByTestId("stop-actions").click();
    await page.getByTestId("stop-sheet").getByTestId("stop-popular-why").waitFor();
    await noOverflow(page);
  });
} finally {
  await browser.close();
  backend.stop();
}

const { passed, failed } = summary();
console.log(`\n${passed} passed, ${failed} failed`);
if (failed > 0) process.exitCode = 1;
