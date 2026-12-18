// 4.2 (docs/webapp/4_CLAUDE_CODE_PROMPT.md): a production-style build served by the backend on port 8000.
// Run after: (cd app && VITE_API_URL=http://localhost:8000 npm run build) and (cd dashboard && npm run build).
// Starts the backend (demo settings) on 8000 and the simulator on 8100, then checks: the app at /, the API at /api,
// the console at /console/, the service worker registers and controls the page, and the mode toggle switches to
// Simulation (simulator answering) and back to Live. Usage: node tests/prod-check.mjs
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { chromium } from "playwright";
import { APP, REPO, makeRunner, startBackend, startSimulator, stubTiles } from "./helpers.mjs";

const PORT = 8000;
const SIM_PORT = 8100;

if (!existsSync(`${APP}dist/index.html`) || !existsSync(`${REPO}dashboard/dist/index.html`)) {
  console.log("SKIP  build app/ (with VITE_API_URL=http://localhost:8000) and dashboard/ first");
  process.exit(0);
}
const bundle = readFileSync(`${APP}dist/index.html`, "utf8").match(/assets\/index-[^"]+\.js/)?.[0];
const baked = bundle && readFileSync(`${APP}dist/${bundle}`, "utf8").includes("http://localhost:8000");

const sim = await startSimulator(SIM_PORT, { SIM_CORS_ORIGINS: `http://localhost:${PORT}`, SIM_BACKEND_URL: `http://localhost:${PORT}` });
if (!sim.base) {
  console.log(`SKIP  ${sim.reason}`);
  process.exit(0);
}
const backend = await startBackend(PORT, { SIM_URL: sim.base, SIM_PUBLIC_URL: sim.base, MONITOR_AUTORUN: "false" });
if (!backend.base) {
  sim.stop();
  console.log(`SKIP  ${backend.reason}`);
  process.exit(0);
}

const browser = await chromium.launch();
const { check, summary } = makeRunner(browser);
try {
  await check("production build: app at /, API at /api, console at /console/, service worker, mode toggle", async (page, context) => {
    assert.ok(baked, "the build has VITE_API_URL=http://localhost:8000 baked in");
    await stubTiles(context);

    const health = await (await fetch(`${backend.base}/api/health`)).json();
    assert.equal(health.status, "ok", "API at /api");

    await page.goto(`${backend.base}/console/`);
    await page.locator("#root *").first().waitFor({ timeout: 15000 });
    assert.match(await page.title(), /Orbis/i, "console at /console/");

    await page.goto(`${backend.base}/`);
    await page.getByTestId("launch").waitFor(); // spec 15: the Launch page is the first screen
    const controlled = await page.evaluate(async () => {
      const reg = await navigator.serviceWorker.ready;
      return !!reg.active;
    });
    assert.ok(controlled, "service worker registered and active");

    await page.locator('[data-testid="mode-toggle"][data-mode="live"]').waitFor();
    await page.getByTestId("mode-toggle").getByTestId("mode-sim").click();
    await page.locator('[data-testid="mode-toggle"][data-mode="sim"]').waitFor({ timeout: 15000 });
    assert.equal(await page.getByTestId("mode-warning").count(), 0, "simulator answering: no warning");
    await page.getByTestId("mode-toggle").getByTestId("mode-live").click();
    await page.locator('[data-testid="mode-toggle"][data-mode="live"]').waitFor({ timeout: 15000 });
  });
} finally {
  await browser.close();
  backend.stop();
  sim.stop();
}
const { passed, failed } = summary();
console.log(`\n${passed} passed, ${failed} failed`);
if (failed > 0) process.exitCode = 1;
