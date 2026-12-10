// 2.6 (docs/webapp/4_CLAUDE_CODE_PROMPT.md): the real Simulation flow, end to end, with no mocks.
// Starts the simulator (simulator.server:app, port 8112) and the backend in demo settings (port 8013, RUNTIME_MODE=live,
// SIM_URL pointing at the simulator, monitor loop on every 5 s), on the production build the backend serves at /.
//   1. plan a Munnar trip in the app
//   2. switch to Simulation with the top-bar toggle
//   3. in the in-app simulator: pause the clock, jump to day 1 09:00, add rain over the first stop's time on day 1 (tomorrow)
//   4. wait for a suggested change on the Trip tab (the monitor loop finds it by itself), accept it
//   5. check on the server that the itinerary changed (a new head version made by the monitor)
//   6. E6: move the clock through the simulator's own API (what its panel does): the app's clock follows
//   7. E5: stop the simulator, switch Live -> Simulation: a clear warning, no crash; switch back to Live
// Skips (exit 0, with the reason) when app/dist is missing or a service cannot start. Needs `npm run build` first.
import assert from "node:assert/strict";
import { existsSync } from "node:fs";
import { chromium } from "playwright";
import { APP, makeRunner, startBackend, startSimulator, stubTiles, tab, raiseItinerary } from "./helpers.mjs";

const PORT = 8013;
const SIM_PORT = 8112;
const PROPOSAL_WAIT_MS = 90_000;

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
  MONITOR_TOKEN: "flow-sim-token",
});
if (!backend.base) {
  sim.stop();
  console.log(`SKIP  ${backend.reason}`);
  process.exit(0);
}

const browser = await chromium.launch();
const { check, summary } = makeRunner(browser);
const api = async (path, init) => (await fetch(`${backend.base}${path}`, init)).json();

try {
  await check("simulation (real backend + simulator): plan -> Simulation -> rain at the first stop -> proposal -> accept -> plan changed", async (page, context) => {
    await stubTiles(context);
    await page.goto(`${backend.base}/`);
    // Plan tomorrow from 09:00, so the rain at 11:00-14:00 below meets the day whatever the time is now (the form's
    // default is "today, Now", which late in the day leaves nothing for the rain to change).
    const min = await page.getByTestId("field-start-date").getAttribute("min");
    const tomorrow = new Date(Date.parse(`${min}T00:00:00Z`) + 86400000).toISOString().slice(0, 10);
    await page.getByTestId("field-start-date").fill(tomorrow);
    await page.getByTestId("plan-submit").click();
    await page.getByTestId("planning").waitFor({ state: "detached", timeout: 120000 });
    await raiseItinerary(page);
    await page.getByTestId("itinerary").waitFor();
    const [entry] = await page.evaluate(() => JSON.parse(localStorage.getItem("orbis.trips.v1") ?? "[]"));
    const id = entry.itinerary_id;
    const before = await api(`/api/itineraries/${id}/head`);

    // 2. Live -> Simulation from the top bar
    await page.locator('[data-testid="mode-toggle"][data-mode="live"]').waitFor();
    await page.getByTestId("mode-toggle").getByTestId("mode-sim").click();
    await page.locator('[data-testid="mode-toggle"][data-mode="sim"]').waitFor();
    await page.getByTestId("mode-toast").filter({ hasText: "Simulation mode." }).waitFor();
    assert.equal(await page.getByTestId("mode-warning").count(), 0, "the simulator answers: no warning");
    assert.equal((await api("/api/capabilities")).features.sim, true, "capabilities: sim on (simulator answering)");

    // 3. the in-app simulator: pause, day 1 09:00, rain 11:00-14:00
    await tab(page, "trip");
    await page.getByTestId("sim-time").waitFor();
    await page.getByTestId("sim-handle").click();
    await page.getByTestId("sim-clock-now").waitFor();
    if ((await page.getByTestId("sim-pause").textContent()) === "Pause") await page.getByTestId("sim-pause").click();
    await page.getByTestId("sim-pause").filter({ hasText: "Resume" }).waitFor();
    const day1 = (await api(`/api/itineraries/${id}`)).days[0].date;
    await page.getByTestId("sim-jump-input").fill(`${day1}T09:00`);
    await page.getByTestId("sim-jump").click();
    await page.getByTestId("sim-clock-now").filter({ hasText: "09:00" }).waitFor();
    await page.getByTestId("sim-tile-rain").click();
    await page.getByTestId("sim-rain-form").locator("select").first().selectOption(day1);
    // rain over the first stop's time (the plan's first stop depends on the weekday's opening hours)
    const firstArrival = (await api(`/api/itineraries/${id}`)).days[0].visits[0].arrival;
    const fromH = Number(firstArrival.slice(0, 2));
    const rainFrom = `${String(fromH).padStart(2, "0")}:00`;
    const rainTo = `${String(Math.min(23, fromH + 3)).padStart(2, "0")}:00`;
    await page.getByTestId("sim-rain-form").locator('input[type="time"]').nth(0).fill(rainFrom);
    await page.getByTestId("sim-rain-form").locator('input[type="time"]').nth(1).fill(rainTo);
    await page.getByTestId("sim-rain-add").click();
    await page.getByTestId("sim-log").filter({ hasText: "rain on" }).waitFor();
    const world = await (await fetch(`${sim.base}/sim/state`)).json();
    assert.deepEqual(world.weather, [{ date: day1, from: rainFrom, to: rainTo, condition: "rain" }], "the simulator has the rain");

    // 4. the monitor loop proposes by itself; accept
    const started = Date.now();
    await page.getByTestId("proposal").first().waitFor({ timeout: PROPOSAL_WAIT_MS });
    const waited = Math.round((Date.now() - started) / 1000);
    assert.match(await page.getByTestId("proposal").first().textContent(), /rain/i, "a rain proposal");
    await page.getByTestId("proposal-apply").first().click();
    await page.getByTestId("snackbar").filter({ hasText: "Applied" }).waitFor({ timeout: 30000 });

    // 5. the server's plan changed
    const after = await api(`/api/itineraries/${id}/head`);
    assert.ok(after.version > before.version, `new version (${before.version} -> ${after.version})`);
    const versions = await api(`/api/itineraries/${id}/versions`);
    const newest = versions.find((v) => v.version === after.version);
    assert.equal(newest.source, "monitor", "the new version comes from the accepted monitor proposal");
    console.log(`      proposal appeared ${waited} s after the rain was added; version ${before.version} -> ${after.version} (${newest.summary})`);

    // 6. E6: the simulator's own API (its panel) moves the clock; the app follows
    const r = await fetch(`${sim.base}/sim/control/clock`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ now: `${day1}T15:45:00`, paused: true }) });
    assert.equal(r.status, 200, "panel-style clock change");
    await page.getByTestId("sim-clock-now").filter({ hasText: "15:45" }).waitFor({ timeout: 10000 });
    await page.getByTestId("sim-time").filter({ hasText: "15:45" }).waitFor({ timeout: 10000 });
  });

  await check("simulation: with the simulator stopped, switching to Simulation warns clearly and nothing breaks (E5)", async (page, context) => {
    await stubTiles(context);
    await page.goto(`${backend.base}/`);
    await page.locator('[data-testid="mode-toggle"]').waitFor();
    if ((await page.getByTestId("mode-toggle").getAttribute("data-mode")) === "sim") {
      await page.getByTestId("mode-toggle").getByTestId("mode-live").click();
      await page.locator('[data-testid="mode-toggle"][data-mode="live"]').waitFor();
    }
    sim.stop();
    await new Promise((r) => setTimeout(r, 1000));
    await page.getByTestId("mode-toggle").getByTestId("mode-sim").click();
    await page.locator('[data-testid="mode-toggle"][data-mode="sim"]').waitFor({ timeout: 15000 });
    await page.getByTestId("mode-warning").filter({ hasText: "The simulator is not reachable at" }).waitFor();
    await page.getByTestId("mode-back-live").click();
    await page.locator('[data-testid="mode-toggle"][data-mode="live"]').waitFor({ timeout: 15000 });
    await page.getByTestId("mode-warning").waitFor({ state: "detached" });
  }, { allowFailedLoads: true }); // the stopped simulator's address fails to load in the browser; script errors still fail
} finally {
  await browser.close();
  backend.stop();
  sim.stop();
}

const { passed, failed } = summary();
console.log(`\n${passed} passed, ${failed} failed`);
if (failed > 0) process.exitCode = 1;
