// 7.2 One continuous traveller journey at 390 x 844 against ?mock=1 (npm run test:e2e:mock). Starts its own Vite dev
// server, needs no backend. The clock is fixed (helpers FIXED_NOW) so the run is the same every day.
// plain-language box -> progress screen -> itinerary -> remove a stop and take a replacement -> Undo -> history and
// restore (version 1 brings the removed stop back) -> Trip: rain_at_noon scenario -> Apply the proposal -> reload: My trips keeps the trip -> later date: the
// trip is read-only. Any console error fails the run.
import assert from "node:assert/strict";
import { chromium } from "playwright";
import { createServer } from "vite";
import { APP, FIXED_NOW, dayStops, makeRunner, noOverflow, stopCount, stubTiles, tab, raiseItinerary } from "./helpers.mjs";

const PORT = 5186;
const BASE = `http://localhost:${PORT}/?mock=1`;

const server = await createServer({ root: APP, server: { port: PORT, strictPort: true }, logLevel: "error" });
await server.listen();
const browser = await chromium.launch();
const { check, summary } = makeRunner(browser, { shots: process.env.ORBIS_FAIL_SHOTS ?? null });

await check("journey (mock): plan in words -> edit -> undo -> restore -> proposal -> My trips -> past trip", async (page, context) => {
  await stubTiles(context);
  await page.clock.setFixedTime(FIXED_NOW);
  await page.goto(BASE);

  // Plan with the plain-language box: it fills the form and says what is missing; the traveller presses Plan.
  await page.getByTestId("nl-text").fill("3 days in Munnar from 19 December, we love tea and waterfalls, budget 20000, no long drives");
  await page.getByTestId("nl-fill").click();
  await page.getByTestId("nl-result").waitFor();
  assert.equal(await page.getByTestId("field-start-date").inputValue(), "2026-12-19");
  assert.match(await page.getByTestId("nl-missing").textContent(), /how many people/);
  await page.getByTestId("field-group-size").fill("2");
  await page.getByTestId("plan-submit").click();
  await page.getByTestId("planning").waitFor();
  await page.getByTestId("planning").waitFor({ state: "detached", timeout: 15000 });
  await page.locator('.tab[aria-current="page"][data-testid="tab-itinerary"]').waitFor();
  await raiseItinerary(page);
  await page.getByTestId("itinerary").waitFor();
  await noOverflow(page);

  // Remove the first stop of day 1 and take a place that fits the gap.
  const before = await dayStops(page, 1);
  await page.getByTestId("day-list-1").getByTestId("stop-actions").first().click();
  await page.getByTestId("action-remove").click();
  await page.getByTestId("suggestions-sheet").waitFor();
  await page.getByTestId("add-suggestion").first().waitFor();
  const replacement = (await page.getByTestId("suggestions-sheet").locator(".suggestion .stop-name").first().textContent()).trim();
  await page.getByTestId("add-suggestion").first().click();
  await page.getByTestId("suggestions-sheet").waitFor({ state: "detached" });
  await page.getByTestId("snackbar").filter({ hasText: `Added ${replacement}` }).waitFor();
  const after = await dayStops(page, 1);
  assert.ok(!after.includes(before[0]) && after.includes(replacement), "first stop replaced");

  // Undo takes the replacement out again (the removal is its own earlier version, restored below).
  await page.getByTestId("undo").click();
  await page.waitForFunction((n) => ![...document.querySelectorAll('[data-testid="day-list-1"] [data-testid="stop-name"]')].some((e) => e.textContent === n), replacement);

  // History: restore the first version.
  await page.getByTestId("open-history").click();
  await page.getByTestId("history-sheet").waitFor();
  await page.getByTestId("version-1").locator(".version-button").click();
  await page.getByTestId("version-preview").waitFor();
  await page.getByTestId("restore-version").click();
  await page.getByTestId("history-sheet").waitFor({ state: "detached" });
  await page.getByTestId("snackbar").filter({ hasText: "Restored version 1" }).waitFor();
  await stopCount(page, 1, before.length);
  assert.deepEqual(await dayStops(page, 1), before, "version 1 is the plan as made");

  // Trip: run the rain scenario and apply the proposal it makes.
  await tab(page, "trip");
  await page.getByTestId("next-stop-name").waitFor();
  await page.getByTestId("sim-handle").click();
  await page.getByTestId("sim-start-rain_at_noon").click();
  await page.getByTestId("proposal").first().waitFor({ timeout: 15000 });
  await page.getByTestId("proposal-apply").first().click();
  await page.getByTestId("snackbar").filter({ hasText: "Applied" }).waitFor();

  // Reload: My trips keeps the trip and reopens it.
  await page.reload();
  await tab(page, "itinerary");
  await page.getByTestId("itinerary").waitFor();
  await tab(page, "more");
  await page.getByTestId("my-trip").first().waitFor(); // More loads on first open
  assert.equal(await page.getByTestId("my-trip").count(), 1, "one trip in My trips");
  const saved = await page.evaluate(() => JSON.parse(localStorage.getItem("orbis.trips.v1") ?? "[]"));
  assert.equal(saved.length, 1);
  assert.match(saved[0].title, /^Munnar · /);

  // A month later the trip is over: it opens read-only, with no edit buttons. One clock (spec 5): in Simulation the
  // simulator's date counts, so switch to Live, where the (device) date does.
  await page.clock.setFixedTime(new Date("2027-01-20T09:00:00+05:30"));
  await page.reload();
  await page.getByTestId("mode-toggle").getByTestId("mode-live").click();
  await page.locator('[data-testid="mode-toggle"][data-mode="live"]').waitFor();
  await page.getByTestId("clock-chip").filter({ hasText: "Live" }).waitFor();
  await tab(page, "itinerary");
  await page.getByTestId("read-only").waitFor();
  assert.equal(await page.getByTestId("stop-actions").count(), 0, "no stop menus on a past trip");
});

await browser.close();
await server.close();
const { passed, failed } = summary();
console.log(`\n${passed} passed, ${failed} failed`);
if (failed > 0) process.exitCode = 1;
