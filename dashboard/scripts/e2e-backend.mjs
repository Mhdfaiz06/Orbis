// End-to-end checks of the edit UI against a running backend (npm run test:e2e:backend).
// Start the API first, offline is fine (the look-ahead covers a trip that starts tomorrow):
//   RECOMMENDER_MODE=canned WEATHER_MODE=mock ROUTING_MODE=haversine MONITOR_LOOKAHEAD_HOURS=48 //     uvicorn backend.app.main:app --port 8000
// This script starts Vite on 5173 (the origin the backend allows by default) and plans a fresh trip.
// Real data differs from the mock fixtures, so targets are picked from the plan the backend returns,
// and the infeasible drag is found by asking the backend to preview moves first.
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";
import { createServer } from "vite";

const API = process.env.VITE_API_URL ?? "http://localhost:8000";
const ROOT = fileURLToPath(new URL("..", import.meta.url));
const OUT = fileURLToPath(new URL("../screenshots/", import.meta.url));
mkdirSync(OUT, { recursive: true });

try {
  const health = await (await fetch(`${API}/api/health`)).json();
  console.log(`backend: ${API} (${health.recommender_mode}, weather ${health.weather_mode}, store ${health.itinerary_store})`);
} catch {
  console.log(`No backend at ${API}. Start it first (see the top of this file).`);
  process.exit(2);
}

const server = await createServer({ root: ROOT, server: { port: 5173, strictPort: true }, logLevel: "error" });
await server.listen();
const BASE = "http://localhost:5173/";

const browser = await chromium.launch();
const results = [];

async function test(name, fn, viewport = { width: 1280, height: 1400 }) {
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
    await page.screenshot({ path: `${OUT}backend-fail-${name.replace(/\W+/g, "-")}.png` }).catch(() => {});
  } finally {
    await page.close();
  }
}

/** Plans through the form and returns the itinerary the backend sent. */
async function openPlan(page) {
  await page.goto(BASE);
  const planned = page.waitForResponse((r) => r.url().endsWith("/api/plan") && r.request().method() === "POST", { timeout: 60000 });
  await page.getByRole("button", { name: "Plan trip" }).click();
  const response = await planned;
  assert.equal(response.status(), 200, "plan succeeded");
  await page.locator(".trip").waitFor();
  return (await response.json()).itinerary;
}

async function startEditing(page) {
  const itinerary = await openPlan(page);
  await page.getByRole("button", { name: "Edit stops" }).click();
  await page.locator(".handle").first().waitFor();
  return itinerary;
}

async function dayStops(page, day) {
  return page.locator(`section.day[data-day="${day}"] .card-name`).allTextContents();
}

async function dayTimes(page, day) {
  return page.locator(`section.day[data-day="${day}"] .card-time`).allTextContents();
}

async function showDay(page, day) {
  const tab = page.getByRole("tab", { name: `Day ${day}` });
  if (await tab.count()) await tab.click();
}

async function edit(itineraryId, body) {
  const r = await fetch(`${API}/api/itineraries/${itineraryId}/edit`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  return { status: r.status, body: await r.json() };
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

const movable = (v) => !v.locked && !v.anchor;

// 1. remove -> choose a suggestion -> undo twice returns the original day.
await test("backend: remove, pick a suggestion, undo", async (page) => {
  const itinerary = await startEditing(page);
  const day = itinerary.days.find((d) => d.visits.some(movable));
  assert.ok(day, "a day with a movable stop");
  const stop = day.visits.find(movable);
  await showDay(page, day.day);
  const original = await dayStops(page, day.day);
  const originalTimes = await dayTimes(page, day.day);

  await page.getByRole("button", { name: `Actions for ${stop.name}` }).click();
  await page.getByRole("button", { name: "Remove", exact: true }).click();
  await page.getByRole("button", { name: "Skip" }).click();
  await page.getByText(`Removed ${stop.name}.`).waitFor();
  assert.ok(!(await dayStops(page, day.day)).includes(stop.name), "stop removed");

  await page.getByRole("heading", { name: `Instead of ${stop.name}, try` }).waitFor();
  const cards = page.locator(".suggestion");
  const count = await cards.count();
  assert.ok(count >= 1 && count <= 5, `1-5 suggestion cards, got ${count}`);
  console.log(`      ${count} suggestions from the backend`);

  await cards.first().hover();
  await page.locator(".pin-ghost").waitFor();

  const pick = await cards.first().locator(".card-name").textContent();
  await cards.first().getByRole("button", { name: `Add ${pick}` }).click();
  await page.getByText(`Added ${pick} to day ${day.day}.`).waitFor();
  assert.ok((await dayStops(page, day.day)).includes(pick), "suggestion added");
  await page.screenshot({ path: `${OUT}backend-after-add-1280.png` });

  const undo = page.getByRole("toolbar", { name: "Editing" }).getByRole("button", { name: "Undo" });
  await undo.click();
  await page.waitForFunction(
    ([d, name]) => ![...document.querySelectorAll(`section.day[data-day="${d}"] .card-name`)].some((n) => n.textContent === name),
    [day.day, pick],
  );
  await undo.click();
  await page.waitForFunction(
    ([d, name]) => [...document.querySelectorAll(`section.day[data-day="${d}"] .card-name`)].some((n) => n.textContent === name),
    [day.day, stop.name],
  );
  assert.deepEqual(await dayStops(page, day.day), original, "two undos restore the original stops");
  assert.deepEqual(await dayTimes(page, day.day), originalTimes, "and the original times");

  const versions = await (await fetch(`${API}/api/itineraries/${itinerary.itinerary_id}/versions`)).json();
  assert.deepEqual(versions.map((v) => v.source), ["plan", "user_edit", "user_edit", "undo", "undo"]);
});

// 2. Drag onto an infeasible slot: red message, revert, nothing stored.
await test("backend: drag onto an infeasible slot reverts", async (page) => {
  const itinerary = await startEditing(page);
  const id = itinerary.itinerary_id;
  let found = null;

  search: for (const d of itinerary.days) {
    for (const [from, v] of d.visits.entries()) {
      if (!movable(v)) continue;
      for (let to = 0; to < d.visits.length; to++) {
        if (to === from || !movable(d.visits[to])) continue;
        const r = await edit(id, { base_version: 1, commit: false, op: "move_stop", day: d.day, poi_id: v.poi_id, to_day: d.day, to_index: to });
        if (r.status === 200 && r.body.status === "infeasible") {
          found = { day: d.day, visit: v, target: d.visits[to], from, to, violation: r.body.violations[0] };
          break search;
        }
      }
    }
  }
  assert.ok(found, "the backend rejects at least one same-day move in this plan");
  console.log(`      moving ${found.visit.name} to position ${found.to + 1} is infeasible: ${found.violation?.code}`);

  await showDay(page, found.day);
  const before = await dayStops(page, found.day);
  const beforeTimes = await dayTimes(page, found.day);
  const handle = page.getByRole("button", { name: `Drag ${found.visit.name} to move it` });
  const target = page.locator(`section.day[data-day="${found.day}"] li.stop[data-poi="${found.target.poi_id}"] .card`);
  const h = await handle.boundingBox();
  const t = await target.boundingBox();
  const down = found.to > found.from;
  await page.mouse.move(h.x + h.width / 2, h.y + h.height / 2);
  await page.mouse.down();
  await page.mouse.move(h.x + h.width / 2, h.y + h.height / 2 + (down ? 12 : -12), { steps: 4 });
  await page.mouse.move(t.x + t.width / 2, t.y + t.height * (down ? 0.75 : 0.25), { steps: 20 });
  await page.locator(".drag-status.bad").waitFor({ timeout: 8000 });
  await page.screenshot({ path: `${OUT}backend-drag-infeasible-1280.png` });
  await page.mouse.up();

  await page.getByText(/^Not moved\./).waitFor();
  assert.deepEqual(await dayStops(page, found.day), before, "order unchanged");
  assert.deepEqual(await dayTimes(page, found.day), beforeTimes, "times unchanged");
  const head = await (await fetch(`${API}/api/itineraries/${id}/head`)).json();
  assert.equal(head.version, 1, "nothing stored");
});

// 3. A change made elsewhere: the next UI edit gets 409 and the refresh banner.
await test("backend: stale edit shows the conflict banner", async (page) => {
  const itinerary = await startEditing(page);
  const day = itinerary.days.find((d) => d.visits.some(movable));
  const [first, second] = day.visits.filter(movable);
  const other = await edit(itinerary.itinerary_id, { base_version: 1, op: "set_note", day: day.day, poi_id: first.poi_id, note: "Changed on another device" });
  assert.equal(other.status, 200, "the out-of-band edit applied");

  await showDay(page, day.day);
  await page.getByRole("button", { name: `Actions for ${(second ?? first).name}` }).click();
  await page.getByRole("button", { name: "Lock", exact: true }).click();
  await page.getByText(/Someone changed this plan/).first().waitFor();
  await page.screenshot({ path: `${OUT}backend-conflict-1280.png` });
  const head = await (await fetch(`${API}/api/itineraries/${itinerary.itinerary_id}/head`)).json();
  assert.equal(head.version, 2, "the stale lock was not stored");
});

async function mockRain(day, windows) {
  const r = await fetch(`${API}/api/monitor/mock-weather`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ rain: day ? { [day]: windows } : {} }),
  });
  assert.equal(r.status, 200, "mock weather set (backend must run with WEATHER_MODE=mock)");
}

// 5. Monitor (P6): mocked rain -> Check now -> banner -> see changes -> accept -> v2 from the monitor.
await test("backend: rain proposal, see changes and accept", async (page) => {
  const itinerary = await openPlan(page);
  const id = itinerary.itinerary_id;
  await mockRain(itinerary.days[0].date, [["09:00", "12:00"]]);
  try {
    await page.getByRole("button", { name: "Check now" }).click();
    const banner = page.getByRole("region", { name: "Suggested change" });
    await banner.waitFor({ timeout: 30000 });
    await banner.getByText("Nothing changes unless you accept.").waitFor();
    await page.getByText(/rain likely 09:00-12:00/i).first().waitFor(); // conditions refreshed by Check now
    const [proposal] = await (await fetch(`${API}/api/proposals?itinerary_id=${id}&status=pending`)).json();
    assert.ok(proposal, "a pending proposal exists");
    console.log(`      ${proposal.reason}: ${proposal.explanation}`);

    await banner.getByRole("button", { name: "See changes" }).click();
    const preview = proposal.preview_itinerary.days[0].visits.map((v) => v.name);
    await page.waitForFunction(
      (names) => JSON.stringify([...document.querySelectorAll('section.day[data-day="1"] .card-name')].map((n) => n.textContent)) === JSON.stringify(names),
      preview,
    );
    await page.screenshot({ path: `${OUT}backend-proposal-1280.png` });
    await banner.getByRole("button", { name: "Hide changes" }).click();

    await banner.getByRole("button", { name: "Accept" }).click();
    await page.getByText(/^Applied the change for:/).waitFor();
    await page.getByText("Version: v2").waitFor();
    assert.deepEqual(await dayStops(page, 1), preview, "the accepted plan is the previewed one");
    const versions = await (await fetch(`${API}/api/itineraries/${id}/versions`)).json();
    assert.deepEqual(versions.map((v) => v.source), ["plan", "monitor"]);

    await page.getByRole("button", { name: "Check now" }).click();
    await page.getByText("Checked: nothing in the plan needs to change.").waitFor();
  } finally {
    await mockRain(null);
  }
});

// 6. Decline: the plan stays and the same proposal is not made again.
await test("backend: rain proposal, decline is not repeated", async (page) => {
  const itinerary = await openPlan(page);
  await mockRain(itinerary.days[0].date, [["09:00", "12:00"]]);
  try {
    await page.getByRole("button", { name: "Check now" }).click();
    const banner = page.getByRole("region", { name: "Suggested change" });
    await banner.getByRole("button", { name: "Decline" }).click();
    await page.getByText("Kept the plan as it is. This will not be suggested again.").waitFor();
    await page.getByText("Version: v1").waitFor();
    await page.getByRole("button", { name: "Check now" }).click();
    await page.getByText("Checked: nothing in the plan needs to change.").waitFor();
    assert.equal(await banner.count(), 0);
  } finally {
    await mockRain(null);
  }
});

// 6b. Agent: report a stop closed from the conditions panel -> agent proposal -> accept -> the stop is gone.
await test("backend: agent closure report, accept", async (page) => {
  const itinerary = await openPlan(page);
  const id = itinerary.itinerary_id;
  const stop = itinerary.days[0].visits[1];
  try {
    const form = page.getByRole("form", { name: "Report a closure" });
    await form.getByLabel("Report a closure").selectOption(stop.poi_id);
    await form.getByLabel("Reason").fill("Landslide on the road");
    await form.getByRole("button", { name: "Report closed" }).click();
    const banner = page.getByRole("region", { name: "Suggested change" });
    await banner.waitFor({ timeout: 30000 });
    await banner.getByText("Nothing changes unless you accept.").waitFor();
    const [proposal] = await (await fetch(`${API}/api/proposals?itinerary_id=${id}&status=pending`)).json();
    assert.equal(proposal.source, "monitor_closure");
    console.log(`      ${proposal.reason}: ${proposal.explanation}`);

    await banner.getByRole("button", { name: "Accept" }).click();
    await page.getByText("Version: v2").waitFor();
    assert.ok(!(await dayStops(page, 1)).includes(stop.name), "the closed stop is gone");
    const traces = await (await fetch(`${API}/api/traces?limit=2000`)).json();
    assert.ok(traces.some((s) => s.stage === "agent.validate"), "the agent run is traced");
  } finally {
    const closures = await (await fetch(`${API}/api/conditions/closures?region=munnar`)).json();
    for (const c of closures) await fetch(`${API}/api/conditions/closures/${c.id}`, { method: "DELETE" });
  }
});

// 6c. Groups (P7): create -> join from the invite link in a second browser -> merged plan with fits and satisfaction.
await test("backend: group trip, create, join in a second browser, merged plan", async (page) => {
  await page.goto(BASE);
  await page.getByRole("radio", { name: "With friends" }).click();
  const create = page.getByRole("form", { name: "Create a group trip" });
  await create.getByLabel("Your name").fill("Anna");
  await create.getByRole("button", { name: "Create trip" }).click();
  const code = (await page.getByLabel("Trip code").textContent()).trim();
  assert.match(code, /^[A-Z2-9]{6}$/);
  const link = await page.getByLabel("Invite link").inputValue();
  assert.ok(link.includes(`trip=${code}`), "the invite link carries the code");

  const other = await browser.newContext({ viewport: { width: 390, height: 1200 } });
  try {
    const ravi = await other.newPage();
    await ravi.goto(link);
    const join = ravi.getByRole("form", { name: "Join a group trip" });
    assert.equal(await join.getByLabel("Trip code").inputValue(), code, "the code is filled in from the link");
    await join.getByLabel("Your name").fill("Ravi");
    for (const off of ["Nature", "Viewpoint"]) await join.getByRole("button", { name: off, exact: true }).click();
    for (const on of ["Religious", "Heritage"]) await join.getByRole("button", { name: on, exact: true }).click();
    await join.getByRole("button", { name: "Star Religious" }).click();
    await join.getByRole("button", { name: "Join trip" }).click();
    await ravi.getByRole("region", { name: "Group" }).getByText("Anna").waitFor();
    await ravi.screenshot({ path: `${OUT}backend-group-join-390.png`, fullPage: true });

    // Anna sees Ravi within one poll, then plans for both.
    await page.getByRole("region", { name: "Group" }).getByText("Ravi").waitFor({ timeout: 15000 });
    const planned = page.waitForResponse((r) => r.url().endsWith(`/api/trips/${code}/plan`), { timeout: 90000 });
    await page.getByRole("button", { name: "Plan for the group" }).click();
    const response = await planned;
    assert.equal(response.status(), 200, "group plan succeeded");
    const body = await response.json();
    await page.locator(".trip").waitFor();
    assert.equal(body.group.party_size, 2);
    for (const s of body.group.member_satisfaction) {
      assert.ok(s.served || body.group.warnings.some((w) => w.includes(s.name)), `${s.name} has a match each day or a warning`);
    }
    await page.locator(".tag-fit").first().waitFor();
    assert.ok((await page.locator(".tag-fit").allTextContents()).some((t) => /Fits .*(Anna|Ravi)/.test(t)));
    await page.getByRole("region", { name: "Group" }).locator(".fit-row").first().waitFor();
    await page.screenshot({ path: `${OUT}backend-group-plan-1280.png` });

    // Tokens never come back in a GET.
    const text = await (await fetch(`${API}/api/trips/${code}`)).text();
    assert.ok(!text.includes("token"), "no token fields in GET /api/trips/{code}");

    // Ravi's browser is told a group plan exists.
    await ravi.getByRole("button", { name: "Plan again for the group" }).waitFor({ timeout: 15000 });
  } finally {
    await other.close();
  }
});

await test("backend: wrong trip code is a plain message", async (page) => {
  await page.goto(`${BASE}?trip=ZZZZZZ`);
  const join = page.getByRole("form", { name: "Join a group trip" });
  await join.getByLabel("Your name").fill("Mia");
  await join.getByRole("button", { name: "Join trip" }).click();
  await join.getByText("No trip has the code ZZZZZZ").waitFor();
});

// 7. Pipeline page, live: the plan's request and flow, providers, a new request streamed in, pause/resume.
await test("backend: pipeline shows live requests", async (page) => {
  await openPlan(page);
  await page.getByRole("button", { name: "Pipeline" }).click();
  await page.getByRole("status").filter({ hasText: /^Live/ }).waitFor({ timeout: 10000 });
  await page.getByRole("list", { name: "Providers in pipeline order" }).getByRole("button", { name: /^Place ranking: / }).waitFor();

  await page.getByLabel("Search").fill("/api/plan");
  await page.locator(".request", { hasText: "/api/plan" }).first().click();
  const flow = page.getByRole("list", { name: "Request flow" });
  await flow.getByRole("button", { name: /^Rank places/ }).click();
  await page.getByRole("region", { name: "Step details" }).getByRole("heading", { name: "Rank places" }).waitFor();
  await page.getByLabel("Search").fill("");

  // A request made elsewhere arrives over the WebSocket.
  await fetch(`${API}/api/pois?region=munnar&probe=live`);
  await page.locator(".request", { hasText: "/api/pois" }).first().waitFor({ timeout: 5000 });

  // Paused: new steps wait; Resume shows them.
  await page.getByRole("button", { name: "Pause" }).click();
  const probe = `missing-probe-${Date.now()}`;
  await fetch(`${API}/api/itineraries/${probe}`);
  await page.getByText(/new steps waiting/).waitFor({ timeout: 5000 });
  assert.equal(await page.locator(".request", { hasText: probe }).count(), 0);
  await page.getByRole("button", { name: "Resume" }).click();
  await page.locator(".request", { hasText: probe }).waitFor();
  await page.screenshot({ path: `${OUT}backend-pipeline-1280.png` });
});

// 4. Screenshots at three widths against real data, each checked for horizontal overflow.
for (const width of [390, 900, 1280]) {
  await test(`backend: screenshots at ${width} px, no horizontal overflow`, async (page) => {
    await startEditing(page);
    const o = await overflow(page);
    assert.ok(!o.scroll && o.offenders.length === 0, `overflow in edit mode: ${o.offenders.join(", ")}`);
    await page.screenshot({ path: `${OUT}backend-edit-${width}.png`, fullPage: true });
  }, { width, height: 900 });
}

await browser.close();
await server.close();
const failed = results.filter(([, r]) => r === "FAIL").length;
console.log(`\n${results.length - failed} passed, ${failed} failed. Screenshots: ${OUT}`);
process.exit(failed ? 1 : 0);
