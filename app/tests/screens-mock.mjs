// Detailed screen checks at 390 x 844 against ?mock=1 (npm run test:e2e:flow). Starts its own Vite dev server, needs no
// backend. Each check uses a fresh browser context (empty localStorage) unless it says otherwise; any console error
// fails the check. Screenshots go to app/screenshots/ (git-ignored).
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";
import { createServer } from "vite";
import { returningUser, stubTiles } from "./helpers.mjs";

const ROOT = fileURLToPath(new URL("..", import.meta.url));
const SHOTS = fileURLToPath(new URL("../screenshots/", import.meta.url));
const PORT = 5185;
export const BASE = `http://localhost:${PORT}/?mock=1`;
const PHONE = { width: 390, height: 844 };
const ONLY = process.argv[2] ?? "";

mkdirSync(SHOTS, { recursive: true });
const server = await createServer({ root: ROOT, server: { port: PORT, strictPort: true }, logLevel: "error" });
await server.listen();
const browser = await chromium.launch();
let passed = 0;
let failed = 0;

async function check(name, fn, { viewport = PHONE } = {}) {
  if (ONLY && !name.includes(ONLY)) return;
  const context = await browser.newContext({ viewport });
  await returningUser(context);
  await stubTiles(context); // map tiles and the vector style: no network
  const page = await context.newPage();
  const errors = [];
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  page.on("pageerror", (e) => errors.push(String(e)));
  try {
    await fn(page, context);
    assert.deepEqual(errors, [], "no console errors");
    passed += 1;
    console.log(`PASS  ${name}`);
  } catch (e) {
    failed += 1;
    console.log(`FAIL  ${name}\n    ${String(e.message).split("\n").join("\n    ")}`);
    await page.screenshot({ path: `${SHOTS}fail-${name.replace(/\W+/g, "-")}.png` }).catch(() => {});
  } finally {
    await context.close();
  }
}

async function tab(page, id) {
  await page.getByTestId(`tab-${id}`).click();
  await page.locator(`.tab[aria-current="page"][data-testid="tab-${id}"]`).waitFor();
}

async function noOverflow(page) {
  const { s, c } = await page.evaluate(() => ({ s: document.documentElement.scrollWidth, c: document.documentElement.clientWidth }));
  assert.ok(s <= c, `no horizontal scroll (${s} > ${c})`);
}

/** Plan the example trip through the form; returns when the Itinerary tab shows it. */
/** Plan from the map home: "Where to?" opens the Plan sheet; after Create the route is on the map and the sheet drops
 * to its summary (spec 5); then the Itinerary section is raised so its cards can be used. */
async function planTrip(page) {
  await page.goto(BASE);
  await page.getByTestId("search-pill").click();
  await page.getByTestId("plan-submit").click();
  await page.getByTestId("planning").waitFor();
  await page.getByTestId("planning").waitFor({ state: "detached", timeout: 15000 });
  await page.locator('.tab[aria-current="page"][data-testid="tab-itinerary"]').waitFor();
  await page.locator('[data-testid="bottom-sheet"][data-snap="peek"]').waitFor();
  await page.getByTestId("tab-itinerary").click();
  await page.locator('[data-testid="bottom-sheet"][data-snap="half"]').waitFor();
}

// ---------- weather (chip beside the search, weather on each stop) ----------

await check("weather: chip on the map, weather on each stop, tap opens the Trip weather card", async (page) => {
  await planTrip(page);
  const chip = page.getByTestId("weather-chip");
  await chip.waitFor({ timeout: 10000 });
  assert.match(await chip.getAttribute("aria-label"), /^Weather at .+: (Clear|Cloudy|Fog|Rain|Heavy rain|Thunderstorm|Hot)( · \d+°)?$/);
  assert.match(await chip.getAttribute("title"), /example data/);
  await page.getByTestId("stop-weather").first().waitFor({ timeout: 10000 });
  const tags = await page.getByTestId("stop-weather").allTextContents();
  assert.ok(tags.length >= 2 && tags.every((t) => /\d+°/.test(t)), `each stop shows the weather (${tags.join(" | ")})`);
  await noOverflow(page);
  const off = await page.evaluate(() => [...document.querySelectorAll(".home-top *")].filter((e) => { const r = e.getBoundingClientRect(); return r.width > 0 && (r.left < 0 || r.right > innerWidth + 0.5); }).length);
  assert.equal(off, 0, "nothing in the top bar is cut off");
  await chip.click();
  await page.getByTestId("conditions").waitFor({ timeout: 10000 });
});

// ---------- 5.1 Plan ----------

await check("plan: plain-language box fills the form, shows missing and assumptions", async (page) => {
  await page.goto(BASE);
  await page.getByTestId("nl-text").fill("3 days in Munnar from 19 December, we love tea and waterfalls, budget 20000, no long drives");
  await page.getByTestId("nl-fill").click();
  await page.getByTestId("nl-result").waitFor();
  assert.equal(await page.getByTestId("nl-source").textContent(), "Rules");
  assert.match(await page.getByTestId("nl-missing").textContent(), /how many people/);
  assert.match(await page.getByTestId("nl-assumptions").textContent(), /Budget taken as rupees/);
  assert.equal(await page.getByTestId("field-days").inputValue(), "3");
  assert.equal(await page.getByTestId("field-budget").inputValue(), "20000");
  assert.match(await page.getByTestId("field-start-date").inputValue(), /-12-19$/);
  assert.ok(await page.locator(".field.needs-attention").filter({ has: page.getByTestId("field-group-size") }).count(), "People highlighted");
  assert.equal(await page.getByTestId("field-interests").locator('[aria-pressed="true"]').count(), 2, "tea and waterfalls");
  await noOverflow(page);
  await page.screenshot({ path: `${SHOTS}plan-nl-filled-390.png`, fullPage: true });
});

await check("plan: empty sentence is a plain error; invalid form is not sent", async (page) => {
  await page.goto(BASE);
  await page.getByTestId("nl-text").fill("   x");
  await page.getByTestId("nl-text").fill("");
  assert.ok(await page.getByTestId("nl-fill").isDisabled(), "Fill disabled when empty");
  await page.getByTestId("field-budget").fill("0");
  await page.getByTestId("plan-submit").click();
  await page.getByText("Enter a budget above zero.").waitFor();
  assert.equal(await page.getByTestId("planning").count(), 0, "not planning");
});

await check("plan: progress screen with stages, Cancel keeps the form", async (page) => {
  await page.goto(BASE);
  await page.getByTestId("field-budget").fill("12345");
  await page.getByTestId("plan-submit").click();
  await page.getByTestId("planning").waitFor();
  assert.equal(await page.getByTestId("planning-stage").textContent(), "Finding places");
  await page.screenshot({ path: `${SHOTS}planning-390.png` });
  await page.getByTestId("planning-cancel").click();
  await page.getByTestId("planning").waitFor({ state: "detached" });
  assert.match(await page.getByTestId("plan-error").textContent(), /cancelled/);
  assert.equal(await page.getByTestId("field-budget").inputValue(), "12345", "values kept");
});

await check("plan: success opens the Itinerary tab and saves to My trips", async (page) => {
  await planTrip(page);
  const saved = await page.evaluate(() => JSON.parse(localStorage.getItem("orbis.trips.v1") ?? "[]"));
  assert.equal(saved.length, 1, "one trip saved");
  assert.equal(saved[0].kind, "solo");
  assert.match(saved[0].title, /^Munnar · /);
});

// ---------- 5.2 Itinerary ----------

const dayStops = (page, day) => page.getByTestId(`day-list-${day}`).getByTestId("stop-name").allTextContents();

await check("itinerary: the stop sheet shows curated place details with sources; unknowns say so", async (page) => {
  await planTrip(page);
  await page.getByTestId("day-list-1").getByTestId("stop-actions").first().click();
  const details = page.getByTestId("stop-sheet").getByTestId("place-details");
  await details.waitFor();
  assert.match(await details.getByTestId("place-hours").textContent(), /Open \d{2}:\d{2}–17:30\s*Example/);
  assert.match(await details.getByTestId("place-phone").textContent(), /Phone not known/);
  assert.equal(await details.getByTestId("place-website").locator("a").getAttribute("href"), "https://www.keralatourism.org");
  assert.match(await details.getByTestId("place-rating").textContent(), /Not rated/);
  assert.match(await details.getByTestId("place-fee").textContent(), /Entry fee not known/);
  assert.equal(await details.getByTestId("place-booking").count(), 0, "no booking without a source URL");
  await details.getByTestId("place-unverified").waitFor();
  assert.match(await details.getByTestId("place-meta").textContent(), /Last checked \d{4}-\d{2}-\d{2}/);
  await noOverflow(page);
});

await check("places (spec 11): source and age badges, stale and unverified tags, Refresh states, budget line", async (page) => {
  await planTrip(page);
  await page.getByTestId("day-list-1").getByTestId("stop-actions").nth(1).click(); // the demo's stale fixture
  const details = page.getByTestId("stop-sheet").getByTestId("place-details");
  await details.waitFor();
  const hours = await details.getByTestId("place-hours").textContent();
  assert.match(hours, /Example · updated 9 days ago · may be out of date/, hours);
  await details.getByTestId("hours-unverified").waitFor();
  assert.match(await details.getByTestId("fact-chips").textContent(), /Open \d{2}:\d{2}–17:30 \(Example, 9 days ago\)/);
  assert.equal(await details.getByTestId("google-attribution").count(), 0, "no Google data: no Google attribution");
  const refresh = details.getByTestId("place-refresh");
  assert.equal(await refresh.getAttribute("data-state"), "ready");
  await details.getByTestId("refresh-details").click();
  await page.locator('[data-testid="place-refresh"][data-state="rate_limited"]').waitFor();
  assert.ok(await details.getByTestId("refresh-details").isDisabled(), "once per place per hour");
  assert.match(await details.getByTestId("refresh-note").textContent(), /Refreshed recently; again in \d+ min/);
  assert.match(await details.getByTestId("place-hours").textContent(), /updated today/);
  assert.doesNotMatch(await details.getByTestId("place-hours").textContent(), /may be out of date/);
  await noOverflow(page);
  await page.keyboard.press("Escape");
  await tab(page, "more");
  assert.match(await page.getByTestId("places-budget").textContent(), /This month: 312 \/ 700 \(high tier\)/);
});

await check("places (spec 11): a paused budget says so and disables Refresh; planning still works", async (page) => {
  await page.goto(`${BASE}&places=paused`);
  await page.getByTestId("search-pill").click();
  await page.getByTestId("plan-submit").click();
  await page.getByTestId("planning").waitFor({ state: "detached", timeout: 15000 });
  await page.getByTestId("tab-itinerary").click();
  await page.getByTestId("day-list-1").getByTestId("stop-actions").first().click();
  const details = page.getByTestId("stop-sheet").getByTestId("place-details");
  await details.getByTestId("places-paused").waitFor();
  assert.match(await details.getByTestId("places-paused").textContent(), /paused for this month\. Showing saved details\./);
  assert.equal(await details.getByTestId("place-refresh").getAttribute("data-state"), "paused");
  assert.ok(await details.getByTestId("refresh-details").isDisabled());
  await page.keyboard.press("Escape");
  await tab(page, "more");
  assert.match(await page.getByTestId("places-budget").textContent(), /700 \/ 700 \(high tier\) · paused/);
});

await check("itinerary: day tabs, map, stop cards, totals", async (page) => {
  await planTrip(page);
  await page.getByTestId("itinerary").waitFor();
  assert.equal(await page.locator('[data-testid^="day-tab-"]').count(), 3, "three days");
  await page.getByTestId("trip-map").waitFor(); // the home map, behind the sheet
  assert.equal((await dayStops(page, 1)).length, 4, "day 1 has 4 stops");
  assert.equal(await page.getByTestId("map-stop").count(), 4, "four pins on the map");
  await page.getByTestId("day-tab-2").click();
  assert.equal((await dayStops(page, 2)).length, 6, "day 2 has 6 stops");
  await page.getByTestId("sheet-summary").filter({ hasText: "Day 2" }).waitFor();
  await page.locator('[data-testid="map-stop"]').nth(5).waitFor(); // the map follows the chosen day
  await page.getByTestId("map-stop").first().click(); // a pin opens its stop
  await page.getByTestId("stop-sheet").waitFor();
  await page.keyboard.press("Escape");
  await noOverflow(page);
  await page.getByTestId("day-tab-1").click();
  await page.waitForTimeout(800); // tiles
  await page.screenshot({ path: `${SHOTS}itinerary-390.png` });
});

await check("itinerary: replace a stop with a suggestion, then undo", async (page) => {
  await planTrip(page);
  const before = await dayStops(page, 1);
  await page.getByTestId("day-list-1").getByTestId("stop-actions").first().click();
  await page.getByTestId("stop-sheet").waitFor();
  await page.getByTestId("action-replace").click();
  await page.getByTestId("suggestions-sheet").waitFor();
  await page.getByTestId("add-suggestion").first().waitFor();
  await page.screenshot({ path: `${SHOTS}replace-sheet-390.png` });
  const name = (await page.getByTestId("suggestions-sheet").locator(".suggestion .stop-name").first().textContent()).trim();
  await page.getByTestId("add-suggestion").first().click();
  await page.getByTestId("suggestions-sheet").waitFor({ state: "detached" });
  await page.getByTestId("snackbar").filter({ hasText: `Added ${name}` }).waitFor();
  assert.ok((await dayStops(page, 1)).includes(name), "suggestion added");
  assert.ok(!(await dayStops(page, 1)).includes(before[0]), "first stop replaced");
  await page.getByTestId("undo").click();
  await page.waitForFunction((n) => ![...document.querySelectorAll('[data-testid="day-list-1"] [data-testid="stop-name"]')].some((e) => e.textContent === n), name);
});

await check("itinerary: remove without replacing, move down, change duration", async (page) => {
  await planTrip(page);
  const before = await dayStops(page, 1);
  await page.getByTestId("day-list-1").getByTestId("stop-actions").nth(1).click();
  await page.getByTestId("action-remove").click();
  await page.getByTestId("leave-removed").click();
  await page.getByTestId("suggestions-sheet").waitFor({ state: "detached" });
  await page.waitForFunction(() => document.querySelectorAll('[data-testid="day-list-1"] [data-testid="stop-name"]').length === 3);
  assert.ok(!(await dayStops(page, 1)).includes(before[1]), "removed");
  await page.getByTestId("snackbar").getByTestId("undo").waitFor();

  const now = await dayStops(page, 1);
  await page.getByTestId("day-list-1").getByTestId("move-down").first().click();
  await page.waitForFunction((first) => document.querySelector('[data-testid="day-list-1"] [data-testid="stop-name"]').textContent !== first, now[0]);
  assert.equal((await dayStops(page, 1))[1], now[0], "first stop moved down");

  await page.getByTestId("day-list-1").getByTestId("stop-actions").first().click();
  await page.getByTestId("action-duration").click();
  await page.getByTestId("duration-select").selectOption("120");
  await page.getByTestId("duration-save").click();
  await page.getByTestId("day-list-1").locator(".stop-meta").first().filter({ hasText: "2 h" }).waitFor();
});

await check("itinerary: history preview and restore", async (page) => {
  await planTrip(page);
  await page.getByTestId("day-list-1").getByTestId("stop-actions").first().click();
  await page.getByTestId("action-remove").click();
  await page.getByTestId("leave-removed").click();
  await page.waitForFunction(() => document.querySelectorAll('[data-testid="day-list-1"] [data-testid="stop-name"]').length === 3);
  await page.getByTestId("open-history").click();
  await page.getByTestId("history-sheet").waitFor();
  await page.getByTestId("version-1").locator(".version-button").click();
  await page.getByTestId("version-preview").waitFor();
  assert.match(await page.getByTestId("version-preview").textContent(), /Added/);
  await page.screenshot({ path: `${SHOTS}history-sheet-390.png` });
  await page.getByTestId("restore-version").click();
  await page.getByTestId("history-sheet").waitFor({ state: "detached" });
  await page.getByTestId("snackbar").filter({ hasText: "Restored version 1" }).waitFor();
  await page.waitForFunction(() => document.querySelectorAll('[data-testid="day-list-1"] [data-testid="stop-name"]').length === 4);
});

await check("itinerary: a change made elsewhere shows the reload dialog (409)", async (page) => {
  await planTrip(page);
  await page.evaluate(() => window.orbisDemo.remoteEdit());
  await page.getByTestId("day-list-1").getByTestId("move-down").first().click();
  await page.getByTestId("conflict-dialog").waitFor();
  await page.getByTestId("conflict-dialog").getByRole("button", { name: "Reload" }).click();
  await page.getByTestId("conflict-dialog").waitFor({ state: "detached" });
});

// ---------- 5.3 Trip ----------

async function startScenario(page, name) {
  await tab(page, "trip");
  await page.getByTestId("sim-handle").click();
  await page.getByTestId(`sim-start-${name}`).click();
  await page.getByTestId("sim-log").filter({ hasText: `scenario ${name} started` }).waitFor({ timeout: 10000 });
}

await check("trip: next stop, live lateness and the Navigate link", async (page) => {
  await planTrip(page);
  await tab(page, "trip");
  await page.getByTestId("next-stop-name").waitFor();
  await page.getByTestId("minutes-behind").waitFor();
  const href = await page.getByTestId("navigate").getAttribute("href");
  assert.match(href, /^https:\/\/www\.google\.com\/maps\/dir\/\?api=1&destination=[\d.]+,[\d.]+&travelmode=driving$/);
  assert.equal(await page.getByTestId("navigate").getAttribute("target"), "_blank");
  assert.equal(await page.getByTestId("share-location").count(), 0, "no location toggle while the simulator supplies position");
  await noOverflow(page);
  await page.screenshot({ path: `${SHOTS}trip-390.png` });
});

await check("clock: Sim time in the header; plans follow it; Replan from here rebuilds the rest of today", async (page) => {
  await page.goto(BASE);
  // the demo runs in Simulation with its clock on the trip's first day, 09:00 (paused)
  await page.getByTestId("clock-chip").filter({ hasText: /^Sim \d\d:\d\d$/ }).waitFor();
  const min = await page.getByTestId("field-start-date").getAttribute("min");
  assert.equal(await page.getByTestId("field-start-date").inputValue() >= min, true, "the form never defaults to a past date");
  await planTrip(page);
  await tab(page, "trip");
  await page.getByTestId("replan-here").waitFor();
  await page.getByTestId("replan-here-button").click();
  await page.getByTestId("snackbar").filter({ hasText: "Rest of day 1 rebuilt" }).waitFor();
  await noOverflow(page);
});

await check("navigation: Start shows near the first departure; the arrow drives, the banner and ETA update; End returns", async (page) => {
  await planTrip(page);
  // the demo clock is on day 1 at 09:00, the first stop's departure: Start is offered (U4)
  await page.getByTestId("start-trip").waitFor();
  const box = await page.getByTestId("start-trip").boundingBox();
  assert.ok(box.width >= 56 && box.height >= 56 && box.x < 40, "round 56 px button on the left");
  await tab(page, "trip");
  await page.getByTestId("sim-handle").click();
  await page.getByTestId("sim-speed-10").click();
  await page.getByTestId("sim-handle").click();
  await page.getByTestId("start-trip").click();
  await page.getByTestId("nav-banner").waitFor();
  await page.getByTestId("nav-instruction").waitFor();
  assert.equal(await page.getByTestId("bottom-sheet").count(), 0, "the sheet steps aside while navigating");
  const first = await page.getByTestId("nav-bottom").textContent();
  await page.waitForFunction((t) => document.querySelector('[data-testid="nav-bottom"]')?.textContent !== t, first, { timeout: 15000 });
  assert.match(await page.getByTestId("nav-eta").textContent(), /^\d\d:\d\d$/);
  await page.getByTestId("map-me").waitFor();
  await noOverflow(page);
  await page.screenshot({ path: `${SHOTS}navigation-390.png` });
  await page.getByTestId("nav-end").click();
  await page.getByTestId("bottom-sheet").waitFor();
});

await check("route overview (app/design.md 5): the rest of today, edit, remove a stop, Reroute keeps driving", async (page) => {
  await planTrip(page);
  await page.getByTestId("start-trip").click();
  await page.getByTestId("nav-banner").waitFor();
  await page.getByTestId("nav-overview").click();
  const panel = page.getByTestId("route-overview");
  await panel.waitFor();
  const before = await page.getByTestId("route-stop").count();
  assert.ok(before >= 2, `the rest of today is listed (${before})`);
  assert.ok(await page.getByTestId("route-reroute").isDisabled(), "nothing changed: Reroute waits, and says why");
  await page.screenshot({ path: `${SHOTS}route-overview-390.png` });
  await page.getByTestId("route-edit").click();
  await page.getByTestId("route-remove").nth(1).click();
  assert.equal(await page.getByTestId("route-stop").count(), before - 1);
  await page.getByTestId("route-reroute").click();
  await panel.waitFor({ state: "detached" });
  await page.getByTestId("route-notice").filter({ hasText: "Route changed" }).waitFor();
  await page.getByTestId("nav-banner").waitFor(); // still navigating
  await page.getByTestId("nav-overview").click();
  await panel.waitFor();
  assert.equal(await page.getByTestId("route-stop").count(), before - 1, "the plan lost that stop");
  await page.getByTestId("route-close").click();
});

await check("reroute: a traffic jam's proposal pops up while navigating; Accept changes the plan in place; a manual reroute can be kept", async (page) => {
  await planTrip(page);
  await startScenario(page, "traffic_jam");
  await page.getByTestId("proposal").first().waitFor({ timeout: 15000 });
  // the scenario starts the clock at 08:00; jump to the day's first departure (09:00 on the drawer's jump field)
  await page.getByTestId("sim-jump").click();
  await page.getByTestId("clock-chip").filter({ hasText: "Sim 09:00" }).waitFor();
  await page.getByTestId("sim-handle").click();
  const version = await page.evaluate(() => JSON.parse(localStorage.getItem("orbis.trips.v1") ?? "[]")[0]?.itinerary_id);
  await page.getByTestId("start-trip").click();
  await page.getByTestId("nav-banner").waitFor();
  const card = page.getByTestId("reroute-card");
  await card.waitFor({ timeout: 15000 });
  assert.equal(await card.getAttribute("data-kind"), "proposal");
  assert.match(await card.textContent(), /Heavy traffic/);
  const box = await card.boundingBox();
  assert.ok(box.y > 844 / 2, "the card is at the bottom of the map");
  await page.screenshot({ path: `${SHOTS}reroute-390.png` });
  const urlBefore = page.url();
  await page.getByTestId("reroute-accept").click();
  await page.getByTestId("reroute-notice").filter({ hasText: "Plan changed" }).waitFor();
  await card.waitFor({ state: "detached" });
  assert.equal(page.url(), urlBefore, "no navigation away");
  await page.getByTestId("nav-banner").waitFor(); // still navigating, no reload
  assert.ok(version, "trip kept");
  // the Reroute button offers a route from here; Keep current closes it
  await page.getByTestId("nav-reroute").click();
  await card.waitFor();
  assert.equal(await card.getAttribute("data-kind"), "manual");
  await page.getByTestId("reroute-keep").click();
  await card.waitFor({ state: "detached" });
});

await check("sim drive: set the start on the map, Start, 60x arrives with the toast, End parks and the dot stays", async (page) => {
  await planTrip(page);
  // lower the sheet to its summary so the map is free
  await page.getByTestId("sheet-handle").focus();
  await page.keyboard.press("ArrowDown"); // half -> peek
  await page.locator('[data-testid="bottom-sheet"][data-snap="peek"]').waitFor();
  const map = await page.getByTestId("trip-map").boundingBox();
  await page.mouse.click(map.x + map.width / 2, map.y + 200, { button: "right" }); // "Set simulated location here"
  await page.getByTestId("sim-location-note").waitFor();
  await page.getByTestId("map-me").waitFor({ timeout: 5000 }); // the parked car is "you are here" (V1)
  await page.getByTestId("start-trip").click();
  await page.getByTestId("nav-banner").waitFor();
  assert.equal(await page.getByTestId("nav-notice").count(), 0, "a chosen start needs no notice");
  await page.getByTestId("nav-speed-60").click();
  await page.getByTestId("nav-sim-chip").filter({ hasText: "60×" }).waitFor();
  await page.getByTestId("nav-arrived").waitFor({ timeout: 30000 }); // progress-based arrival at 60x (V4)
  await page.screenshot({ path: `${SHOTS}sim-drive-60x-390.png` });
  await page.getByTestId("arrival-end").click(); // at a stop, End is on the arrival card
  await page.getByTestId("bottom-sheet").waitFor();
  await page.getByTestId("map-me").waitFor({ timeout: 5000 }); // parked where it was (V8)
});

await check("arrival: the card waits (Ask me), no turn is shown while dwelling, Stay +15, Next drives on, the last stop finishes", async (page) => {
  await planTrip(page);
  await page.getByTestId("start-trip").click();
  await page.getByTestId("nav-banner").waitFor();
  await page.getByTestId("nav-speed-60").click();
  const card = page.getByTestId("arrival-card");
  await card.waitFor({ timeout: 30000 });
  await page.getByTestId("nav-dwell").waitFor(); // W2: the banner shows the visit
  assert.equal(await page.getByTestId("nav-instruction").count(), 0, "no turn instruction while dwelling");
  assert.match(await card.textContent(), /Arrived at .+Leaves at \d\d:\d\d \(simulated\)/);
  assert.match(await page.getByTestId("arrival-next").textContent(), /^Next: /);
  await page.screenshot({ path: `${SHOTS}arrival-card-390.png` });
  const leave = await page.getByTestId("arrival-leave").textContent();
  await page.getByTestId("arrival-stay").click();
  await page.waitForFunction((l) => document.querySelector('[data-testid="arrival-leave"]')?.textContent !== l, leave, { timeout: 10000 });
  await page.getByTestId("arrival-next").click(); // W1: drives on at once
  await card.waitFor({ state: "detached", timeout: 10000 });
  await page.getByTestId("nav-instruction").waitFor({ timeout: 10000 });
  for (let i = 0; i < 6; i++) {
    await card.waitFor({ timeout: 40000 });
    if ((await card.getAttribute("data-last")) === "true") break;
    await page.getByTestId("arrival-next").click();
    await card.waitFor({ state: "detached", timeout: 10000 });
  }
  assert.equal(await card.getAttribute("data-last"), "true", "the last stop finishes the trip");
  assert.match(await card.textContent(), /Trip finished/);
  await page.getByTestId("arrival-end").click();
  await page.getByTestId("bottom-sheet").waitFor();
});

await check("alerts: the demo's scripted rain shows in the alert bar while driving; details offer honest actions", async (page) => {
  await planTrip(page);
  await page.getByTestId("start-trip").click();
  await page.getByTestId("nav-banner").waitFor();
  const alert = page.getByTestId("alert").first();
  await alert.waitFor({ timeout: 15000 });
  assert.match(await alert.textContent(), /^Heavy rain at .+ · now$/);
  await page.screenshot({ path: `${SHOTS}alert-bar-390.png` });
  await alert.click();
  await page.getByTestId("alert-sheet").waitFor();
  await page.getByTestId("alert-action-continue").waitFor();
  await page.getByTestId("alert-action-replan").waitFor();
  await page.getByTestId("alert-dismiss").click();
  await page.getByTestId("alert-bar").waitFor({ state: "detached" });
  await noOverflow(page);
});

await check("sim drive: Start without a chosen start says where the car starts", async (page) => {
  await planTrip(page);
  await page.getByTestId("start-trip").click();
  await page.getByTestId("nav-notice").filter({ hasText: "No start was chosen" }).waitFor();
  await page.getByTestId("nav-end").click();
});

await check("trip: rain_at_noon scenario makes a proposal; Apply, then Undo", async (page) => {
  await planTrip(page);
  await startScenario(page, "rain_at_noon");
  await page.getByTestId("proposal").first().waitFor({ timeout: 15000 });
  assert.match(await page.getByTestId("proposal").first().textContent(), /Rain expected/);
  await page.getByTestId("proposal").first().scrollIntoViewIfNeeded();
  await page.screenshot({ path: `${SHOTS}proposal-390.png` });
  await page.getByTestId("proposal-apply").first().click();
  await page.getByTestId("snackbar").filter({ hasText: "Applied" }).waitFor();
  await page.getByTestId("undo").click();
  await page.getByTestId("snackbar").filter({ hasText: "Applied" }).waitFor({ state: "detached" });
});

await check("changes applied (app/design.md 5): Apply shows what changed, highlights the stops, OK closes", async (page) => {
  await planTrip(page);
  await startScenario(page, "rain_at_noon");
  await page.getByTestId("proposal").first().waitFor({ timeout: 15000 });
  await page.getByTestId("proposal-apply").first().click();
  const panel = page.getByTestId("changes-applied");
  await panel.waitFor();
  assert.match(await panel.textContent(), /Changes applied/);
  assert.ok((await panel.locator(".changes-group").count()) >= 1, "at least one group of changes");
  await noOverflow(page);
  await page.screenshot({ path: `${SHOTS}changes-applied-390.png` });
  await page.getByTestId("changes-ok").click();
  await panel.waitFor({ state: "detached" });
});

await check("trip: simulator drawer: speed, jump, rain and closure tiles, log, key field", async (page) => {
  await planTrip(page);
  await tab(page, "trip");
  await page.getByTestId("sim-time").filter({ hasText: "paused" }).waitFor();
  await page.getByTestId("sim-handle").click();
  await page.getByTestId("sim-speed-60").click();
  await page.getByTestId("sim-speed-60").and(page.locator('[aria-pressed="true"]')).waitFor();
  await page.getByTestId("sim-pause").click();
  await page.getByTestId("sim-pause").filter({ hasText: "Resume" }).waitFor();
  await page.getByTestId("sim-jump-input").fill(await page.getByTestId("sim-jump-input").inputValue().then((v) => v.slice(0, 11) + "10:15"));
  await page.getByTestId("sim-jump").click();
  await page.getByTestId("sim-clock-now").filter({ hasText: "10:15" }).waitFor();
  await page.getByTestId("sim-time").filter({ hasText: "10:15" }).waitFor();

  await page.getByTestId("sim-tile-rain").click();
  await page.getByTestId("sim-rain-add").click();
  await page.getByTestId("proposal").first().waitFor({ timeout: 15000 });
  await page.getByTestId("sim-tile-closure").click();
  await page.getByTestId("sim-closure-add").click();
  await page.getByTestId("sim-log").filter({ hasText: "closed (Landslide)" }).waitFor();
  await page.getByTestId("sim-log").filter({ hasText: "rain on" }).waitFor();
  await page.getByTestId("sim-monitor").filter({ hasText: "Monitor last ran" }).waitFor();
  assert.equal(await page.getByTestId("sim-panel-link").count(), 0, "no panel link in the demo (no simulator address)");
  await page.locator(".sim-key summary").click();
  await page.getByTestId("sim-key").fill("team-key");
  await page.getByTestId("sim-key-save").click();
  assert.equal(await page.evaluate(() => localStorage.getItem("orbis.sim.key")), "team-key", "key kept on this device");

  await page.getByTestId("sim-reset").click();
  await page.getByTestId("sim-reset-dialog").getByRole("button", { name: "Reset world" }).click();
  await page.getByTestId("sim-log").filter({ hasText: "world reset" }).waitFor();
  await noOverflow(page);
});

await check("trip: decline a closure proposal with a note", async (page) => {
  await planTrip(page);
  await startScenario(page, "landslide_closure");
  await page.getByTestId("proposal").first().waitFor({ timeout: 15000 });
  assert.match(await page.getByTestId("proposal").first().textContent(), /A place is closed/);
  await page.getByTestId("proposal-decline").first().click();
  await page.getByTestId("decline-sheet").locator("textarea").fill("We will go anyway");
  await page.getByTestId("decline-confirm").click();
  await page.getByTestId("no-proposals").waitFor();
  await page.getByTestId("snackbar").filter({ hasText: "Declined" }).waitFor();
});

await check("trip: running late, notifications and check-up", async (page) => {
  await planTrip(page);
  await tab(page, "trip");
  await page.getByTestId("running-late").click();
  await page.getByTestId("late-30").click();
  await page.getByTestId("snackbar").filter({ hasText: "Everything still fits" }).waitFor();

  await startScenario(page, "rain_at_noon");
  await page.getByTestId("notification").filter({ hasText: "Rain expected from 12:00" }).waitFor({ timeout: 15000 });
  await page.getByTestId("checkup").filter({ hasText: "Rain expected on day 1" }).waitFor({ timeout: 10000 });
  await page.screenshot({ path: `${SHOTS}simulator-390.png`, fullPage: true });
});

// ---------- 5.4 Group ----------

await check("group: create a trip, share link, plan together opens the itinerary", async (page) => {
  await page.goto(BASE);
  await tab(page, "group");
  await page.getByTestId("group-name").fill("Ravi");
  await page.getByTestId("group-submit").click();
  await page.getByTestId("group-view").waitFor();
  const code = (await page.getByTestId("trip-code").textContent()).trim();
  assert.match(code, /^[A-Z2-9]{6}$/, "six-character code");
  assert.ok((await page.getByTestId("invite-link").inputValue()).endsWith(`?mock=1&trip=${code}`), "invite link keeps mock and has the code");
  assert.equal(await page.getByTestId("member").count(), 1);
  await page.getByTestId("plan-together").click();
  await page.locator('.tab[aria-current="page"][data-testid="tab-itinerary"]').waitFor({ timeout: 10000 });
  await page.locator('[data-testid="bottom-sheet"][data-snap="peek"]').waitFor(); // the group's route on the map
  await tab(page, "itinerary");
  await page.getByTestId("itinerary").waitFor();
  const saved = await page.evaluate(() => JSON.parse(localStorage.getItem("orbis.trips.v1") ?? "[]"));
  assert.equal(saved[0].kind, "group");
  assert.equal(saved[0].trip_code, code);
});

await check("group: ?trip=CODE opens the join form; joining shows the members", async (page) => {
  await page.goto(BASE);
  await tab(page, "group");
  await page.getByTestId("group-mode-join").click();
  const code = (await page.getByTestId("demo-code").locator(".mono").textContent()).trim();
  await page.goto(`${BASE}&trip=${code}`);
  await page.locator('.tab[aria-current="page"][data-testid="tab-group"]').waitFor();
  assert.equal(await page.getByTestId("group-code").inputValue(), code, "code filled from the link");
  await page.getByTestId("group-name").fill("Meera");
  await page.getByTestId("group-submit").click();
  await page.getByTestId("group-view").waitFor();
  await page.getByTestId("member").nth(1).waitFor();
  assert.deepEqual((await page.getByTestId("member").locator("strong").allTextContents()), ["Anna", "Meera"]);
  assert.equal(await page.getByTestId("plan-together").count(), 0, "only the organiser plans");
  await noOverflow(page);
  await page.screenshot({ path: `${SHOTS}group-390.png`, fullPage: true });
});

await check("group: a wrong code is a plain message", async (page) => {
  await page.goto(BASE);
  await tab(page, "group");
  await page.getByTestId("group-mode-join").click();
  await page.getByTestId("group-name").fill("Sam");
  await page.getByTestId("group-code").fill("zzzz zz");
  await page.getByTestId("group-submit").click();
  await page.getByTestId("group-error").filter({ hasText: "No trip has the code ZZZZZZ" }).waitFor();
});

// ---------- 5.5 More and 5.6 My trips ----------

await check("my trips: the trip reopens after a reload; Remove asks first and keeps the server copy", async (page) => {
  await planTrip(page);
  await page.reload();
  await page.locator('[data-testid="bottom-sheet"][data-snap="peek"]').waitFor(); // the saved trip on the map
  await page.getByTestId("sheet-summary").filter({ hasText: "Day 1" }).waitFor();
  await tab(page, "itinerary");
  await page.getByTestId("itinerary").waitFor();
  await tab(page, "more");
  await page.getByTestId("my-trip").first().waitFor(); // the More tab loads on first open (code splitting)
  assert.equal(await page.getByTestId("my-trip").count(), 1);
  assert.match(await page.getByTestId("my-trip").textContent(), /open now/);
  await page.getByTestId("remove-trip").click();
  await page.getByTestId("remove-trip-dialog").getByRole("button", { name: "Cancel" }).click();
  assert.equal(await page.getByTestId("my-trip").count(), 1, "Cancel keeps it");
  await page.getByTestId("remove-trip").click();
  await page.getByTestId("remove-trip-dialog").getByRole("button", { name: "Remove" }).click();
  await page.getByTestId("my-trip").waitFor({ state: "detached" });
  await tab(page, "itinerary");
  await page.getByTestId("empty-state").waitFor();
});

await check("my trips: a trip the server no longer has offers removal", async (page) => {
  await page.goto(BASE);
  await page.evaluate(() => {
    localStorage.setItem("orbis.trips.v1", JSON.stringify([{ itinerary_id: "gone123", title: "Munnar · old", created_at: "2026-11-01T10:00:00Z", kind: "solo" }]));
    localStorage.setItem("orbis.trips.last", "gone123");
  });
  await page.reload();
  await tab(page, "itinerary");
  await page.getByTestId("trip-missing").filter({ hasText: "no longer on the server" }).waitFor();
  await page.getByTestId("forget-missing").click();
  await page.getByTestId("empty-state").waitFor();
  assert.equal(await page.evaluate(() => JSON.parse(localStorage.getItem("orbis.trips.v1")).length), 0);
});

// Doc 2 section 6: tapping the other segment switches at once (spinner, then a toast); no confirm dialog any more.
await check("more: mode switch with a toast; Live shows the location toggle and sends a position", async (page, context) => {
  await context.grantPermissions(["geolocation"]);
  await context.setGeolocation({ latitude: 10.0889, longitude: 77.0595 });
  await planTrip(page);
  await tab(page, "more");
  assert.equal(await page.getByTestId("mode-now").textContent(), "Simulation");
  await page.getByTestId("mode-switch").getByTestId("mode-live").click();
  await page.getByTestId("mode-toast").filter({ hasText: "Live mode." }).waitFor();
  await page.getByTestId("mode-now").filter({ hasText: "Live" }).waitFor();
  await page.locator('[data-testid="mode-toggle"][data-mode="live"]').waitFor();
  assert.equal(await page.locator(".shell.is-simulation").count(), 0, "orange line gone");
  await tab(page, "trip");
  await page.getByTestId("share-toggle").check();
  await page.getByTestId("share-location").filter({ hasText: "Position sent 1 time" }).waitFor({ timeout: 10000 });
  assert.equal(await page.getByTestId("simulator").count(), 0, "no simulator in Live");
});

await check("appearance (app/design.md 1.5): dark theme from Profile, kept after a reload", async (page) => {
  await planTrip(page);
  await tab(page, "more");
  await page.getByTestId("theme-dark").click();
  assert.equal(await page.evaluate(() => document.documentElement.dataset.theme), "dark");
  assert.equal(await page.getByTestId("theme-dark").getAttribute("aria-pressed"), "true");
  await noOverflow(page);
  await page.screenshot({ path: `${SHOTS}profile-dark-390.png` });
  await tab(page, "itinerary");
  await page.screenshot({ path: `${SHOTS}itinerary-dark-390.png` });
  await page.reload();
  await page.getByTestId("map-home").waitFor();
  assert.equal(await page.evaluate(() => document.documentElement.dataset.theme), "dark", "remembered on this device");
  await tab(page, "more");
  await page.getByTestId("theme-light").click();
  assert.equal(await page.evaluate(() => document.documentElement.dataset.theme), "light");
});

await check("more: install, permissions, push not set up, insights placeholder, server facts", async (page) => {
  await page.goto(BASE);
  await tab(page, "more");
  await page.getByTestId("install").waitFor();
  await page.getByTestId("permission-location").waitFor();
  await page.getByTestId("push-note").filter({ hasText: "not set up on this server" }).waitFor();
  await page.getByTestId("insights").filter({ hasText: "Example values" }).waitFor();
  assert.ok(await page.getByTestId("insights").locator("table").count() >= 2, "two result sections");
  await page.getByTestId("health").filter({ hasText: "Working" }).waitFor();
  assert.equal(await page.getByTestId("console-link").count(), 0, "no console link in demo mode");
  await noOverflow(page);
  await page.screenshot({ path: `${SHOTS}more-390.png`, fullPage: true });
});

// ---------- wide screens ----------

await check("wide: every screen fits at 1280 px", async (page) => {
  await planTrip(page);
  for (const id of ["itinerary", "trip", "group", "more", "plan"]) {
    await tab(page, id);
    await noOverflow(page);
  }
  await tab(page, "itinerary");
  await page.waitForTimeout(800);
  await page.screenshot({ path: `${SHOTS}itinerary-1280.png` });
}, { viewport: { width: 1280, height: 800 } });

await browser.close();
await server.close();
console.log(`\n${passed} passed, ${failed} failed. Screenshots: ${SHOTS}`);
if (failed > 0) process.exitCode = 1;
