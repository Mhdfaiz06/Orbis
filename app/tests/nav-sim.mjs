// Navigation through a whole day in Simulation, end to end with no mocks (the real backend and simulator): the
// drive must reach EVERY planned stop in order and say "Trip finished" only after the last one, under each
// "At each stop" mode, and keep going after the plan changes mid-drive (a stop removed in the route overview, a
// closure the monitor proposes to route around). Regression for "one stop reached -> the trip has ended".
// Starts the simulator (port 8114) and the backend in demo settings (port 8015, monitor every 5 s) on the production
// build the backend serves at /. Needs `npm run build` first. Run: node tests/nav-sim.mjs [name filter]
import assert from "node:assert/strict";
import { existsSync } from "node:fs";
import { chromium } from "playwright";
import { APP, makeRunner, startBackend, startSimulator, stubTiles, raiseItinerary } from "./helpers.mjs";

const PORT = 8015;
const SIM_PORT = 8114;
const DRIVE_MS = 240_000;

if (!existsSync(`${APP}dist/index.html`)) {
  console.log("SKIP  app/dist is missing: run npm run build first");
  process.exit(0);
}
const sim = await startSimulator(SIM_PORT, { SIM_CORS_ORIGINS: `http://localhost:${PORT},http://127.0.0.1:${PORT}`, SIM_BACKEND_URL: `http://localhost:${PORT}` });
if (!sim.base) {
  console.log(`SKIP  ${sim.reason}`);
  process.exit(0);
}
const backend = await startBackend(PORT, {
  RUNTIME_MODE: "live",
  SIM_URL: sim.base,
  SIM_PUBLIC_URL: sim.base,
  SIM_TIMEOUT_S: "2",
  MONITOR_AUTORUN: "true",
  MONITOR_INTERVAL_S: "5",
  MONITOR_LOOKAHEAD_HOURS: "48",
  MONITOR_TOKEN: "nav-sim-token",
});
if (!backend.base) {
  sim.stop();
  console.log(`SKIP  ${backend.reason}`);
  process.exit(0);
}

const browser = await chromium.launch();
const { check, summary } = makeRunner(browser, { only: process.argv[2] ?? "" });
const api = async (path, init) => (await fetch(`${backend.base}${path}`, init)).json();
const simPost = (path, body) => fetch(`${sim.base}${path}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

/** Plan tomorrow from 09:00 (a full day of stops), switch to Simulation, put the clock at the first stop's arrival. */
async function setup(page, context, stopMode) {
  await stubTiles(context);
  await page.addInitScript((m) => localStorage.setItem("orbis.sim.stopMode", m), stopMode);
  await simPost("/sim/control/reset", {});
  await page.goto(`${backend.base}/`);
  const min = await page.getByTestId("field-start-date").getAttribute("min");
  const tomorrow = new Date(Date.parse(`${min}T00:00:00Z`) + 86400000).toISOString().slice(0, 10);
  await page.getByTestId("field-start-date").fill(tomorrow);
  await page.getByTestId("plan-submit").click();
  await page.getByTestId("planning").waitFor({ state: "detached", timeout: 120000 });
  await raiseItinerary(page);
  const [entry] = await page.evaluate(() => JSON.parse(localStorage.getItem("orbis.trips.v1") ?? "[]"));
  const id = entry.itinerary_id;
  const day = (await api(`/api/itineraries/${id}`)).days[0];
  assert.ok(day.visits.length >= 3, `day 1 has ${day.visits.length} stops: need 3 or more for this check`);
  await page.locator('[data-testid="mode-toggle"]').waitFor();
  if ((await page.getByTestId("mode-toggle").getAttribute("data-mode")) !== "sim") {
    await page.getByTestId("mode-toggle").getByTestId("mode-sim").click();
    await page.locator('[data-testid="mode-toggle"][data-mode="sim"]').waitFor();
  }
  const r = await simPost("/sim/control/clock", { now: `${day.date}T${day.visits[0].arrival}:00`, paused: false, speed: 1 });
  assert.equal(r.status, 200, "clock set");
  await page.getByTestId("start-trip").waitFor({ timeout: 20000 });
  return { id, day };
}

/**
 * Drive until the trip finishes (or time runs out), recording each stop the app says it arrived at. `onArrive(name,
 * index)` runs once per arrival (e.g. change the plan); in Ask-me mode Next is tapped. Returns the arrival names and
 * whether "finished" came early (an arrival card with data-last while the simulator still had stops ahead).
 */
async function driveDay(page, { ask, speed = 60, onArrive = async () => {} }) {
  await page.getByTestId("start-trip").click();
  await page.getByTestId("nav-banner").waitFor();
  await page.getByTestId("nav-speed-60").click();
  if (speed !== 60) await simPost("/sim/control/clock", { speed });
  const arrived = [];
  const until = Date.now() + DRIVE_MS;
  let last = null;
  while (Date.now() < until) {
    const s = await page.evaluate(() => {
      const card = document.querySelector('[data-testid="arrival-card"]');
      const banner = document.querySelector('[data-testid="nav-banner"]')?.textContent ?? "";
      return {
        card: card ? { last: card.getAttribute("data-last") === "true", text: card.textContent ?? "" } : null,
        allDone: banner.includes("All of today"),
      };
    });
    if (s.card) {
      const name = s.card.last ? s.card.text.replace(/^Trip finished\s*Arrived at /, "").split(" · ")[0].trim() : s.card.text.replace(/^Arrived at /, "").split(/Visit|Leaves|Leaving|Time to leave/)[0].trim();
      if (name !== last) {
        arrived.push(name);
        last = name;
        await onArrive(name, arrived.length - 1);
      }
      if (s.card.last) {
        const car = await (await fetch(`${sim.base}/sim/vehicle`)).json();
        return { arrived, finished: true, car };
      }
      if (ask) await page.getByTestId("arrival-next").click({ timeout: 2000 }).catch(() => {});
    } else if (s.allDone) {
      const car = await (await fetch(`${sim.base}/sim/vehicle`)).json();
      return { arrived, finished: true, car };
    }
    await page.waitForTimeout(150);
  }
  return { arrived, finished: false, car: null };
}

const names = (day, without = []) => day.visits.filter((v) => !without.includes(v.poi_id)).map((v) => v.name);
const carState = (car) => car?.vehicle?.state ?? car?.state ?? JSON.stringify(car).slice(0, 120);

try {
  for (const [mode, ask] of [["ask", true], ["plan", false], ["quick", false]]) {
    await check(`whole day, At each stop = ${mode}: every stop reached in order, "finished" only after the last`, async (page, context) => {
      const { id, day } = await setup(page, context, mode);
      const run = await driveDay(page, { ask, speed: mode === "plan" ? 300 : 60 });
      console.log(`      ${mode}: arrived ${run.arrived.length}/${day.visits.length}: ${run.arrived.join(" > ")}`);
      assert.ok(run.finished, "the drive finished in time");
      assert.deepEqual(run.arrived, names(day), "every planned stop, in order, before the end");
      assert.notEqual(carState(run.car), "driving", "the car is not still driving when the app says finished");
      // every reached stop is recorded on the server (a replan or the monitor must not treat it as still ahead)
      let statuses = [];
      for (let i = 0; i < 20; i++) {
        statuses = (await api(`/api/itineraries/${id}`)).days[0].visits.map((v) => v.status ?? "planned");
        if (statuses.every((x) => x === "completed")) break;
        await page.waitForTimeout(500);
      }
      assert.deepEqual(statuses, day.visits.map(() => "completed"), "the server marks every visited stop completed");
      // ...and each arrival feeds the learning engine (a stop_visited event per stop, flagged simulated)
      const learning = await api("/api/learning/summary");
      console.log(`      learning: ${JSON.stringify(learning)}`);
      assert.ok(learning.events >= day.visits.length, `the learning engine saw the ${day.visits.length} visits`);
    }, { allowFailedLoads: true });
  }

  await check("plan changed mid-drive (route overview: remove a stop, Reroute): the drive goes on to the rest", async (page, context) => {
    const { day } = await setup(page, context, "quick");
    const removed = day.visits[2];
    let done = false;
    const run = await driveDay(page, {
      ask: false,
      onArrive: async (_name, i) => {
        if (i !== 0 || done) return;
        done = true;
        await (await page.getByTestId("arrival-overview").isVisible() ? page.getByTestId("arrival-overview") : page.getByTestId("nav-overview")).click();
        await page.getByTestId("route-edit").click();
        const row = page.getByTestId("route-stop").filter({ hasText: removed.name });
        await row.getByTestId("route-remove").click();
        await page.getByTestId("route-reroute").click();
        await page.getByTestId("route-overview").waitFor({ state: "detached", timeout: 20000 });
      },
    });
    console.log(`      arrived: ${run.arrived.join(" > ")} (removed ${removed.name})`);
    assert.ok(run.finished, "the drive finished in time");
    assert.deepEqual(run.arrived, names(day, [removed.poi_id]), "the rest of the stops, without the removed one");
  }, { allowFailedLoads: true });

  await check("order changed mid-drive (route overview: two later stops swapped, Reroute): the car drives the new order", async (page, context) => {
    const { day } = await setup(page, context, "quick");
    let done = false;
    let swapped = null; // index i: stops i and i+1 swapped
    const tried = [];
    const run = await driveDay(page, {
      ask: false,
      onArrive: async (_name, i) => {
        if (i !== 0 || done) return;
        done = true;
        await simPost("/sim/control/clock", { paused: true });
        await (await page.getByTestId("arrival-overview").isVisible() ? page.getByTestId("arrival-overview") : page.getByTestId("nav-overview")).click();
        await page.getByTestId("route-edit").click();
        // the first pair of later stops whose swap still fits the day (opening hours decide; the app explains a no)
        for (let k = 2; k + 1 < day.visits.length && swapped === null; k++) {
          const later = day.visits[k + 1];
          await page.getByRole("button", { name: `Move ${later.name} earlier` }).click();
          await page.getByTestId("route-reroute").click();
          const ok = await page.getByTestId("route-overview").waitFor({ state: "detached", timeout: 8000 }).then(() => true, () => false);
          if (ok) swapped = k;
          else {
            tried.push(await page.locator(".route-problem").textContent().catch(() => "?"));
            await page.getByRole("button", { name: `Move ${later.name} later` }).click();
          }
        }
        await simPost("/sim/control/clock", { paused: false });
      },
    });
    if (swapped === null) {
      console.log(`      SKIP the swap: no pair of later stops fits today (${tried.join(" | ")})`);
      return;
    }
    const expected = day.visits.map((v) => v.name);
    [expected[swapped], expected[swapped + 1]] = [expected[swapped + 1], expected[swapped]];
    console.log(`      arrived: ${run.arrived.join(" > ")} (swapped ${day.visits[swapped].name} and ${day.visits[swapped + 1].name})`);
    assert.ok(run.finished, "the drive finished in time");
    assert.deepEqual(run.arrived, expected, "the new order");
  }, { allowFailedLoads: true });

  await check("closure ahead mid-drive: accept the monitor's change, the drive goes on to the rest", async (page, context) => {
    const { id, day } = await setup(page, context, "quick");
    const closed = day.visits[day.visits.length - 2];
    let added = false;
    let accepted = false;
    const run = await driveDay(page, {
      ask: false,
      onArrive: async (_name, i) => {
        if (i !== 0 || added) return;
        added = true;
        await simPost("/sim/control/clock", { paused: true });
        const r = await simPost("/sim/control/closure", { poi_id: closed.poi_id, from: `${day.date}T00:00`, to: `${day.date}T23:59`, reason: "test closure" });
        assert.equal(r.status, 200, "closure added");
        const card = page.getByTestId("reroute-card");
        await card.waitFor({ timeout: 90000 });
        await page.getByTestId("reroute-accept").click();
        await card.waitFor({ state: "detached", timeout: 20000 });
        accepted = true;
        await simPost("/sim/control/clock", { paused: false });
      },
    });
    const now = (await api(`/api/itineraries/${id}`)).days[0];
    console.log(`      arrived: ${run.arrived.join(" > ")} (closed ${closed.name}; plan now ${now.visits.map((v) => v.name).join(" > ")})`);
    assert.ok(accepted, "the change was offered and accepted");
    assert.ok(run.finished, "the drive finished in time");
    assert.ok(!run.arrived.includes(closed.name), "the closed stop is not visited");
    assert.deepEqual(run.arrived, [day.visits[0].name, ...now.visits.slice(1).map((v) => v.name).filter((n) => n !== day.visits[0].name)], "every stop of the changed plan after the first");
  }, { allowFailedLoads: true });
} finally {
  await browser.close();
  backend.stop();
  sim.stop();
}

const { passed, failed } = summary();
console.log(`\n${passed} passed, ${failed} failed`);
if (failed > 0) process.exitCode = 1;
