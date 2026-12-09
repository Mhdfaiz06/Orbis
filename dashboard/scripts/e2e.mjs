// End-to-end checks of the edit UI in mock mode (npm run test:e2e). Starts its own Vite dev
// server, so nothing else needs to run. Uses the `playwright` library (no test runner dependency).
// Screenshots at 390, 900 and 1280 px go to dashboard/screenshots/ (git-ignored); each is
// checked for horizontal overflow.
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";
import { createServer } from "vite";

const ROOT = fileURLToPath(new URL("..", import.meta.url));
const OUT = fileURLToPath(new URL("../screenshots/", import.meta.url));
mkdirSync(OUT, { recursive: true });

const server = await createServer({ root: ROOT, server: { port: 5179, strictPort: true }, logLevel: "error" });
await server.listen();
const BASE = "http://localhost:5179/?mock=1";

const browser = await chromium.launch();
const results = [];

async function test(name, fn, viewport = { width: 1280, height: 860 }) {
  const page = await browser.newPage({ viewport });
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  try {
    await fn(page);
    assert.deepEqual(errors, [], "no uncaught page errors");
    results.push([name, "PASS"]);
    console.log(`PASS  ${name}`);
  } catch (e) {
    results.push([name, "FAIL"]);
    console.log(`FAIL  ${name}\n      ${String(e.message ?? e).split("\n").join("\n      ")}`);
    await page.screenshot({ path: `${OUT}fail-${name.replace(/\W+/g, "-")}.png` }).catch(() => {});
  } finally {
    await page.close();
  }
}

async function openPlan(page) {
  await page.goto(BASE);
  await page.getByRole("button", { name: "Plan trip" }).click();
  await page.locator(".trip").waitFor();
}

async function startEditing(page) {
  await openPlan(page);
  await page.getByRole("button", { name: "Edit stops" }).click();
  await page.locator(".handle").first().waitFor();
}

/** Stop names of one day, in order. */
async function dayStops(page, day) {
  return page.locator(`section.day[data-day="${day}"] .card-name`).allTextContents();
}

async function dayTimes(page, day) {
  return page.locator(`section.day[data-day="${day}"] .card-time`).allTextContents();
}

async function overflow(page) {
  return page.evaluate(() => {
    const doc = document.documentElement;
    const offenders = [...document.querySelectorAll("body *")]
      .filter((el) => {
        const r = el.getBoundingClientRect();
        return r.width > 0 && r.right > window.innerWidth + 1 && !el.closest(".leaflet-container");
      })
      .slice(0, 5)
      .map((el) => `${el.tagName.toLowerCase()}.${String(el.className).split(" ").join(".")}`);
    return { scroll: doc.scrollWidth > window.innerWidth, offenders };
  });
}

// 1. Flagship: remove -> pick a suggestion -> undo (twice returns the original day exactly).
await test("remove, pick a suggestion, undo", async (page) => {
  await startEditing(page);
  const original = await dayStops(page, 2);
  const originalTimes = await dayTimes(page, 2);
  assert.ok(original.includes("Mattupetty Dam"));

  await page.getByRole("button", { name: "Actions for Mattupetty Dam" }).click();
  await page.getByRole("button", { name: "Remove", exact: true }).click();
  await page.getByRole("button", { name: "Not interested" }).click();

  await page.getByText("Removed Mattupetty Dam.").waitFor();
  assert.ok(!(await dayStops(page, 2)).includes("Mattupetty Dam"), "stop removed");
  await page.getByRole("heading", { name: "Instead of Mattupetty Dam, try" }).waitFor();
  const cards = page.locator(".suggestion");
  const count = await cards.count();
  assert.ok(count >= 3 && count <= 5, `3-5 suggestion cards, got ${count}`);
  // "Not interested" in a nature stop: no other nature place is offered.
  const categories = await page.locator(".suggestion .card-meta > span:first-child").allTextContents();
  assert.ok(!categories.includes("Nature"), `no nature suggestions after "not interested", got ${categories}`);

  // Hover shows a ghost marker on the map.
  await cards.first().hover();
  await page.locator(".pin-ghost").waitFor();

  // "Not this" hides a card.
  const hidden = await cards.nth(1).locator(".card-name").textContent();
  await cards.nth(1).getByRole("button", { name: `Not ${hidden}` }).click();
  assert.equal(await page.locator(".suggestion").count(), count - 1);

  const pick = await cards.first().locator(".card-name").textContent();
  await cards.first().getByRole("button", { name: `Add ${pick}` }).click();
  await page.getByText(`Added ${pick} to day 2.`).waitFor();
  assert.ok((await dayStops(page, 2)).includes(pick), "suggestion added to day 2");
  const summary = await page.locator(".diff-summary").textContent();
  assert.match(summary, new RegExp(`Removed Mattupetty Dam, added ${pick}`));
  assert.ok((await page.locator(".leaflet-overlay-pane path[stroke='#7B8587']").count()) > 0, "old route drawn dashed grey");

  await page.screenshot({ path: `${OUT}e2e-after-add-1280.png` });

  const undo = page.getByRole("toolbar", { name: "Editing" }).getByRole("button", { name: "Undo" });
  await undo.click();
  await page.waitForFunction((name) => ![...document.querySelectorAll('section.day[data-day="2"] .card-name')].some((n) => n.textContent === name), pick);
  await undo.click();
  await page.waitForFunction(() => [...document.querySelectorAll('section.day[data-day="2"] .card-name')].some((n) => n.textContent === "Mattupetty Dam"));
  assert.deepEqual(await dayStops(page, 2), original, "two undos restore the original stops");
  assert.deepEqual(await dayTimes(page, 2), originalTimes, "and the original times");

  // Redo brings the removal back.
  await page.getByRole("button", { name: "Redo" }).click();
  await page.waitForFunction(() => ![...document.querySelectorAll('section.day[data-day="2"] .card-name')].some((n) => n.textContent === "Mattupetty Dam"));
});

// 2. Drag onto an infeasible slot: red message, nothing changes.
await test("drag onto an infeasible slot reverts", async (page) => {
  await startEditing(page);
  await page.getByRole("tab", { name: "Day 3" }).click();
  const before = await dayStops(page, 3);
  const beforeTimes = await dayTimes(page, 3);

  const handle = page.getByRole("button", { name: "Drag Lockhart Tea Museum to move it" });
  const target = page.locator('li.stop[data-poi="munnar_059"] .card'); // Kallimali View Point, the last stop
  const h = await handle.boundingBox();
  const t = await target.boundingBox();
  await page.mouse.move(h.x + h.width / 2, h.y + h.height / 2);
  await page.mouse.down();
  await page.mouse.move(h.x + h.width / 2, h.y + h.height / 2 + 12, { steps: 4 });
  await page.mouse.move(t.x + t.width / 2, t.y + t.height * 0.75, { steps: 20 });
  await page.locator(".drag-status.bad").waitFor({ timeout: 5000 });
  const live = await page.locator(".drag-status").textContent();
  assert.match(live, /Lockhart Tea Museum closes 16:00/);
  await page.screenshot({ path: `${OUT}e2e-drag-infeasible-1280.png` });
  await page.mouse.up();

  await page.getByText(/^Not moved\./).waitFor();
  assert.deepEqual(await dayStops(page, 3), before, "order unchanged");
  assert.deepEqual(await dayTimes(page, 3), beforeTimes, "times unchanged");
}, { width: 1280, height: 1400 });

// 3. A feasible drag commits.
await test("feasible drag commits and shows a green tick first", async (page) => {
  await startEditing(page);
  await page.getByRole("tab", { name: "Day 1" }).click();
  const handle = page.getByRole("button", { name: "Drag Green Valley View to move it" });
  const target = page.locator('li.stop[data-poi="munnar_002"] .card'); // Anaimudi view, first stop
  const h = await handle.boundingBox();
  const t = await target.boundingBox();
  await page.mouse.move(h.x + h.width / 2, h.y + h.height / 2);
  await page.mouse.down();
  await page.mouse.move(h.x + h.width / 2, h.y + h.height / 2 - 10, { steps: 4 });
  await page.mouse.move(t.x + t.width / 2, t.y + t.height * 0.25, { steps: 20 });
  await page.locator(".drag-status.ok").waitFor({ timeout: 5000 });
  await page.mouse.up();
  await page.waitForFunction(() => document.querySelector('section.day[data-day="1"] .card-name')?.textContent === "Green Valley View");
});

// 4. Every action works without dragging: menu move, lock, stay, note, mark done.
await test("menu actions without dragging", async (page) => {
  await startEditing(page);
  await page.getByRole("tab", { name: "Day 1" }).click();

  await page.getByRole("button", { name: "Actions for Green Valley View" }).click();
  await page.getByRole("button", { name: "Move to day or position" }).click();
  await page.getByRole("combobox", { name: "Position" }).selectOption("1");
  await page.getByRole("button", { name: "Move", exact: true }).click();
  await page.waitForFunction(() => document.querySelector('section.day[data-day="1"] .card-name')?.textContent === "Green Valley View");

  await page.getByRole("button", { name: "Actions for Lakkam Waterfalls" }).click();
  await page.getByRole("button", { name: "Lock", exact: true }).click();
  await page.getByRole("button", { name: "Drag Lakkam Waterfalls to move it" }).waitFor({ state: "detached" });
  assert.equal(await page.getByLabel("Lakkam Waterfalls is locked and cannot be dragged").count(), 1);

  await page.getByRole("button", { name: "Actions for Kanthalloor Waterfalls" }).click();
  await page.getByRole("button", { name: "Change stay" }).click();
  await page.getByLabel("Stay (minutes)").fill("600");
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await page.locator(".stop-menu .problem").waitFor();
  assert.match(await page.locator(".stop-menu .problem").textContent(), /between \d+ and \d+ min/);
  await page.getByLabel("Stay (minutes)").fill("90");
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await page.locator('li.stop[data-poi="munnar_061"]').getByText("Stay 1 h 30 min").waitFor();

  await page.getByRole("button", { name: "Actions for Anaimudi view" }).click();
  await page.getByRole("button", { name: "Add note" }).click();
  await page.getByLabel("Note").fill("Bring a jacket");
  await page.getByRole("button", { name: "Save note" }).click();
  await page.getByText("Note: Bring a jacket").waitFor();

  await page.getByRole("button", { name: "Actions for Anaimudi view" }).click();
  await page.getByRole("button", { name: "Mark done" }).click();
  await page.locator('li.stop.done[data-poi="munnar_002"]').waitFor();
});

// 5. Add place by search (infeasible case is reported, nothing changes), then a feasible add.
await test("add place by search", async (page) => {
  await startEditing(page);
  await page.getByRole("button", { name: "Add place" }).click();
  await page.getByLabel("Search places").fill("jeep");
  const row = page.locator(".search-results li", { hasText: "Jeep Safari" });
  await row.getByRole("button", { name: "Add to day 2" }).click();
  await row.locator(".problem-text").waitFor();
  assert.match(await row.locator(".problem-text").textContent(), /Day 2 would end|closes 12:00/);
  assert.ok(!(await dayStops(page, 2)).includes("Jeep Safari"));

  await page.getByLabel("Search places").fill("church");
  await page.locator(".search-results li", { hasText: "C.S.I Christ Church" }).getByRole("button", { name: "Add to day 1" }).click();
  await page.waitForFunction(() => [...document.querySelectorAll('section.day[data-day="1"] .card-name')].some((n) => n.textContent === "C.S.I Christ Church"));
});

// 6. History: preview and restore; a stale write shows the 409 banner and Refresh fixes it.
await test("history restore and 409 conflict", async (page) => {
  await startEditing(page);
  await page.getByRole("button", { name: "Actions for Photo Point" }).click();
  await page.getByRole("button", { name: "Remove", exact: true }).click();
  await page.getByRole("button", { name: "Skip" }).click();
  await page.getByText("Removed Photo Point.").waitFor();

  await page.getByRole("button", { name: "History" }).click();
  const v1 = page.locator(".version", { hasText: "Planned the trip" });
  await v1.getByRole("button", { name: "Preview" }).click();
  await page.getByText(/Viewing v\d+\. This is read-only\./).waitFor();
  assert.ok((await dayStops(page, 2)).includes("Photo Point"), "preview shows the old version");
  await v1.getByRole("button", { name: "Restore" }).click();
  await page.getByText(/^Restored v\d+\.$/).waitFor();
  assert.ok((await dayStops(page, 2)).includes("Photo Point"), "restore brings it back");

  await page.getByRole("button", { name: "Simulate a change from another device" }).click();
  await page.getByText("Someone changed this plan. Refresh to load the latest version.").waitFor();
  await page.screenshot({ path: `${OUT}e2e-conflict-1280.png` });
  await page.getByRole("button", { name: "Refresh" }).click();
  await page.getByText("Note: Changed on another device").waitFor();
  assert.equal(await page.getByText("Someone changed this plan.").count(), 0);

  // An edit against the stale version is refused with 409 too.
  await page.getByRole("button", { name: "Simulate a change from another device" }).click();
  await page.getByRole("button", { name: "Refresh" }).waitFor();
  await page.getByRole("button", { name: "Actions for Hill Top View Point" }).click();
  await page.getByRole("button", { name: "Lock", exact: true }).click();
  await page.locator(".stop-menu .problem", { hasText: "Someone changed this plan" }).waitFor();
});

// 7. "Why this stop?" shows the reason, score parts and estimate tags.
await test("why this stop", async (page) => {
  await openPlan(page);
  await page.locator('li.stop[data-poi="munnar_072"] .card').click();
  await page.locator('li.stop[data-poi="munnar_072"]').getByRole("button", { name: "Why this stop?" }).click();
  const why = page.getByRole("region", { name: "Why Lockhart Tea Museum" });
  await why.getByText("Interests", { exact: true }).waitFor();
  await why.getByText("Opens 09:00 · closes 16:00").waitFor();
  assert.ok((await why.locator(".est").count()) > 0, "estimates are tagged");
});

// 8. No accessibility toggle (it produced an empty plan).
await test("no accessibility toggle", async (page) => {
  await page.goto(BASE);
  assert.equal(await page.getByText(/accessib|wheelchair/i).count(), 0);
});

// 9. Conditions strip: hourly weather per shown day, marked as example data; a day tab shows only that day.
await test("conditions strip", async (page) => {
  await openPlan(page);
  const strip = page.getByRole("region", { name: "Weather and conditions" });
  await strip.locator(".cond-day").first().waitFor();
  assert.equal(await strip.locator(".cond-day").count(), 3);
  assert.equal(await strip.locator(".cond-day").first().locator("li.hour").count(), 15, "06:00 to 20:00");
  await strip.getByText("Mist until 09:00").waitFor();
  assert.ok((await strip.locator(".est", { hasText: "example data" }).count()) >= 1, "mock weather is tagged");
  await page.getByRole("tab", { name: "Day 3" }).click();
  assert.equal(await strip.locator(".cond-day").count(), 1);
  await strip.getByRole("button", { name: "Check now" }).click();
  await page.getByText("Checked: nothing in the plan needs to change.").waitFor();
  assert.equal(await page.getByRole("region", { name: "Suggested change" }).count(), 0);
});

// 10. Monitor: rain -> banner -> see changes (read-only) -> accept -> new version from the monitor.
await test("rain proposal: see changes and accept", async (page) => {
  await openPlan(page);
  await page.getByRole("button", { name: "Simulate heavy rain" }).click();
  const banner = page.getByRole("region", { name: "Suggested change" });
  await banner.waitFor();
  await banner.getByText(/^Heavy rain forecast on day 3, 14:00–16:00 \(85%\)\. Swap \d stops for 2 indoor places\?$/).waitFor();
  await banner.getByText("Nothing changes unless you accept.").waitFor();
  await page.locator('li.stop[data-poi="munnar_009"]').getByText("Rain likely 14:00–16:00 (85%)").waitFor();

  await banner.getByRole("button", { name: "See changes" }).click();
  await banner.getByText("Removed Anayirangal Dam from day 3").waitFor();
  assert.ok((await dayStops(page, 3)).includes("Munnar Daily Vegetable Market"), "the timeline shows the proposed plan");
  await page.getByRole("button", { name: "Edit stops" }).click();
  assert.equal(await page.locator(".handle").count(), 0, "the proposed plan is read-only");
  await page.getByRole("button", { name: "Edit stops" }).click();
  await banner.getByRole("button", { name: "Hide changes" }).click();
  assert.ok((await dayStops(page, 3)).includes("Anayirangal Dam"), "back to the current plan");

  await banner.getByRole("button", { name: "Accept" }).click();
  await page.getByText(/^Applied the change for: Heavy rain/).waitFor();
  assert.equal(await banner.count(), 0);
  await page.locator(".diffbar").waitFor();
  const day3 = await dayStops(page, 3);
  assert.ok(!day3.includes("Anayirangal Dam") && day3.includes("C.S.I Christ Church"), day3.join(", "));
  assert.equal(await page.locator(".card .badge", { hasText: "Rain likely" }).count(), 0, "no stop left in the rain");
  await page.getByText("Version: v2").waitFor();

  await page.getByRole("button", { name: "Edit stops" }).click();
  await page.getByRole("button", { name: "History" }).click();
  await page.locator(".version", { hasText: "Monitor" }).waitFor();

  await page.getByRole("button", { name: "Check now" }).click();
  await page.getByText("Checked: nothing in the plan needs to change.").waitFor();
});

// 11. Decline: nothing changes and the same proposal is not made again.
await test("rain proposal: decline is not repeated", async (page) => {
  await openPlan(page);
  await page.getByRole("button", { name: "Simulate heavy rain" }).click();
  const banner = page.getByRole("region", { name: "Suggested change" });
  await banner.getByRole("button", { name: "Decline" }).click();
  await page.getByText("Kept the plan as it is. This will not be suggested again.").waitFor();
  assert.ok((await dayStops(page, 3)).includes("Anayirangal Dam"));
  await page.getByText("Version: v1").waitFor();
  await page.getByRole("button", { name: "Check now" }).click();
  await page.getByText("Checked: nothing in the plan needs to change.").waitFor();
  assert.equal(await banner.count(), 0);
});

// 12. An edit after the proposal was made supersedes it (it was built for the old version).
await test("rain proposal: an edit supersedes it", async (page) => {
  await startEditing(page);
  await page.getByRole("button", { name: "Simulate heavy rain" }).click();
  const banner = page.getByRole("region", { name: "Suggested change" });
  await banner.waitFor();
  await page.getByRole("button", { name: "Actions for Hill Top View Point" }).click();
  await page.getByRole("button", { name: "Lock", exact: true }).click();
  await page.getByText("Version: v2").waitFor();
  await banner.waitFor({ state: "detached" });
  await page.getByRole("button", { name: "Check now" }).click();
  await banner.waitFor();
});

// Proposal screenshots at three widths, each checked for horizontal overflow.
for (const width of [390, 900, 1280]) {
  await test(`proposal screenshots at ${width} px, no horizontal overflow`, async (page) => {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 860 });
    await openPlan(page);
    await page.getByRole("tab", { name: "Day 3" }).click();
    await page.getByRole("button", { name: "Simulate heavy rain" }).click();
    const banner = page.getByRole("region", { name: "Suggested change" });
    await banner.getByRole("button", { name: "See changes" }).click();
    const o = await overflow(page);
    assert.ok(!o.scroll && o.offenders.length === 0, `overflow with the proposal: ${o.offenders.join(", ")}`);
    await page.waitForTimeout(800);
    await page.screenshot({ path: `${OUT}proposal-${width}.png`, fullPage: width === 390 });
  });
}

// Screenshots at three widths, each checked for horizontal overflow.
for (const width of [390, 900, 1280]) {
  await test(`screenshots at ${width} px, no horizontal overflow`, async (page) => {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 860 });
    await startEditing(page);
    let o = await overflow(page);
    assert.ok(!o.scroll && o.offenders.length === 0, `overflow in edit mode: ${o.offenders.join(", ")}`);
    await page.waitForTimeout(800);
    await page.screenshot({ path: `${OUT}edit-${width}.png`, fullPage: width === 390 });

    await page.getByRole("button", { name: "Actions for Mattupetty Dam" }).click();
    await page.getByRole("button", { name: "Remove", exact: true }).click();
    o = await overflow(page);
    assert.ok(!o.scroll && o.offenders.length === 0, `overflow with the reason chips: ${o.offenders.join(", ")}`);
    await page.screenshot({ path: `${OUT}why-remove-${width}.png`, fullPage: width === 390 });
    await page.getByRole("button", { name: "Too crowded" }).click();
    await page.locator(".suggestion").first().waitFor();
    await page.locator(".suggestion").first().hover();
    o = await overflow(page);
    assert.ok(!o.scroll && o.offenders.length === 0, `overflow with suggestions: ${o.offenders.join(", ")}`);
    await page.waitForTimeout(800);
    await page.screenshot({ path: `${OUT}suggestions-${width}.png`, fullPage: width === 390 });

    await page.locator(".suggestion").first().getByRole("button", { name: /^Add / }).click();
    await page.locator(".diffbar").waitFor();
    await page.getByRole("button", { name: /^Show \d+ change/ }).click();
    o = await overflow(page);
    assert.ok(!o.scroll && o.offenders.length === 0, `overflow with the diff: ${o.offenders.join(", ")}`);
    await page.waitForTimeout(800);
    await page.screenshot({ path: `${OUT}diff-${width}.png`, fullPage: width === 390 });

    await page.getByRole("button", { name: "History" }).click();
    o = await overflow(page);
    assert.ok(!o.scroll && o.offenders.length === 0, `overflow with history: ${o.offenders.join(", ")}`);
    await page.screenshot({ path: `${OUT}history-${width}.png`, fullPage: width === 390 });
  });
}

// 13. Pipeline page (recorded real session): requests -> flow -> step details; providers; filters.
async function openPipeline(page, viewport) {
  if (viewport) await page.setViewportSize(viewport);
  await page.goto(BASE);
  await page.getByRole("button", { name: "Pipeline" }).click();
  await page.getByText("Recorded example session (no backend)").waitFor();
}

await test("pipeline: request flow and step details", async (page) => {
  await openPipeline(page);
  const requests = page.getByRole("region", { name: "Requests" });
  const listed = await requests.locator(".request .path").allTextContents();
  assert.ok(!listed.includes("/api/proposals") && !listed.some((p) => p.endsWith("/head")), "polling hidden by default");
  await requests.getByLabel("Hide polling").uncheck();
  assert.ok((await requests.locator(".request .path").allTextContents()).includes("/api/proposals"), "polling shown on request");
  await requests.getByLabel("Hide polling").check();

  await requests.locator(".request", { hasText: "/api/plan" }).click();
  const flow = page.getByRole("list", { name: "Request flow" });
  await flow.getByRole("button", { name: /^POST \/api\/plan/ }).waitFor();
  for (const step of ["Load places", "Rank places", "Validate ranking", "Travel times", "Improve plan", "Road shape", "Save version"]) {
    await flow.getByRole("button", { name: new RegExp(`^${step}`) }).waitFor();
  }
  await flow.getByRole("button", { name: /^Road shape ×2/ }).waitFor();

  await flow.getByRole("button", { name: /^Rank places/ }).click();
  const inspector = page.getByRole("region", { name: "Step details" });
  await inspector.getByRole("heading", { name: "Rank places" }).waitFor();
  await inspector.getByRole("button", { name: "Place ranking: canned" }).waitFor();
  await inspector.getByText("candidates:").first().waitFor();

  await page.getByRole("button", { name: /^Travel times/ }).first().click();
  await inspector.getByText("routing_source:").waitFor();
  await inspector.getByText('"cache"').waitFor();

  // The waterfall selects too, and the provider link opens the provider.
  await page.locator(".waterfall .wf-row", { hasText: "Save version" }).click();
  await inspector.getByRole("heading", { name: "Save version" }).waitFor();
  await page.locator(".waterfall .wf-row", { hasText: "Travel times" }).click();
  await inspector.getByRole("button", { name: "Road routing: osrm" }).click();
  await page.getByRole("region", { name: "Road routing provider" }).getByText("ROUTING_MODE", { exact: true }).waitFor();
});

await test("pipeline: nested monitor flow", async (page) => {
  await openPipeline(page);
  await page.locator(".request", { hasText: "/check" }).click();
  const inner = page.getByLabel("Inside Monitor run");
  await inner.getByRole("button", { name: /^Build proposal/ }).waitFor();
  await page.getByLabel("Inside Build proposal").getByRole("button", { name: /^Apply edit/ }).first().waitFor();
});

await test("pipeline: providers and filters", async (page) => {
  await openPipeline(page);
  const map = page.getByRole("list", { name: "Providers in pipeline order" });
  assert.equal(await map.getByRole("listitem").count(), 7);
  await map.getByRole("button", { name: "Weather: mock" }).click();
  const detail = page.getByRole("region", { name: "Weather provider" });
  await detail.getByText("WEATHER_MODE", { exact: true }).waitFor();
  assert.equal(await detail.locator(".option.on").first().textContent(), "mock");
  await detail.getByText(/To switch: set WEATHER_MODE to one of live, mock/).waitFor();
  await detail.getByRole("button", { name: /^Fetch weather/ }).click();
  await page.getByText("Requests that ran").waitFor();
  const paths = await page.locator(".request .path").allTextContents();
  assert.ok(paths.length >= 2 && paths.every((p) => /conditions|check|tick/.test(p)), paths.join(", "));

  await page.getByRole("button", { name: "Show all" }).click();
  await page.getByLabel("Problems only").check();
  const codes = await page.locator(".request .code").allTextContents();
  assert.ok(codes.length >= 2 && codes.every((c) => Number(c) >= 400), codes.join(", "));
  await page.getByLabel("Problems only").uncheck();
  await page.getByLabel("Search").fill("monitor/tick");
  assert.deepEqual(await page.locator(".request .path").allTextContents(), ["/api/monitor/tick"]);
});

for (const width of [390, 900, 1280]) {
  await test(`pipeline screenshots at ${width} px, no horizontal overflow`, async (page) => {
    await openPipeline(page);
    await page.locator(".request", { hasText: "/check" }).click();
    await page.getByRole("list", { name: "Request flow" }).getByRole("button", { name: /^Build proposal/ }).first().click();
    await page.getByRole("list", { name: "Providers in pipeline order" }).getByRole("button", { name: "Place ranking: canned" }).click();
    const o = await overflow(page);
    assert.ok(!o.scroll && o.offenders.length === 0, `overflow on the pipeline page: ${o.offenders.join(", ")}`);
    await page.screenshot({ path: `${OUT}pipeline-${width}.png`, fullPage: true });
  }, { width, height: 900 });
}

for (const width of [390, 1280]) {
  await test(`places review page at ${width} px: queue, sources, approve with the token`, async (page) => {
    await page.goto(BASE);
    await page.getByRole("button", { name: "Places", exact: true }).click();
    await page.getByTestId("review-item").first().waitFor();
    assert.match(await page.getByTestId("review-item").first().textContent(), /demo_data/);
    await page.getByTestId("review-token").fill("console-token");
    await page.getByTestId("review-approve").first().click();
    await page.getByTestId("review-empty").waitFor();
    const o = await overflow(page);
    assert.ok(!o.scroll && o.offenders.length === 0, `overflow on the places page: ${o.offenders.join(", ")}`);
    await page.screenshot({ path: `${OUT}places-${width}.png`, fullPage: true });
  }, { width, height: 900 });
}

await browser.close();
await server.close();

const failed = results.filter(([, r]) => r === "FAIL").length;
console.log(`\n${results.length - failed} passed, ${failed} failed. Screenshots: ${OUT}`);
process.exit(failed ? 1 : 0);
