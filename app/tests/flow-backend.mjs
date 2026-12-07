// 7.2 The minimum traveller journey against the real backend (npm run test:e2e:backend), on the production build the
// backend serves at /. Starts the backend itself in demo settings (memory store, mock weather, canned recommender,
// ALNS_ITERATIONS=20) on port 8012 and stops it by process id. Needs `npm run build` first.
// Skips (exit 0, with the reason) when the build is missing or the backend cannot start.
// plan through the form -> itinerary -> remove a stop and take a replacement -> Undo -> history and restore -> Trip
// screen -> reload: My trips reopens the trip from the server. Features the server does not have stay hidden.
import assert from "node:assert/strict";
import { existsSync } from "node:fs";
import { chromium } from "playwright";
import { APP, dayStops, makeRunner, noOverflow, startBackend, stopCount, stubTiles, tab } from "./helpers.mjs";

const PORT = 8012;

if (!existsSync(`${APP}dist/index.html`)) {
  console.log("SKIP  app/dist is missing: run npm run build first");
  process.exit(0);
}

const backend = await startBackend(PORT);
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
    assert.equal(await page.getByTestId("my-trip").count(), 1, "one trip in My trips");
    if (!capabilities.features.mode) assert.equal(await page.getByTestId("mode-switch").count(), 0, "no mode switch without mode");
  });
} finally {
  await browser.close();
  backend.stop();
}

const { passed, failed } = summary();
console.log(`\n${passed} passed, ${failed} failed`);
if (failed > 0) process.exitCode = 1;
