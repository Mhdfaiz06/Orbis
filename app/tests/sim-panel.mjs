// Simulator panel (spec 8): the vehicle card. Runs the real simulator; the map library is served from node_modules
// and the map tiles are stubbed or blocked, so no network is used. Checks: the panel script runs with no errors, the
// fallback shows when the map library or the tiles do not load, and "Set start here" parks the vehicle there.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { chromium } from "playwright";
import { LAPTOP, TEST_STYLE, makeRunner, startSimulator } from "./helpers.mjs";

const PORT = 8391;
const sim = await startSimulator(PORT, { SIM_BACKEND_URL: "http://127.0.0.1:9" });
if (sim.reason) {
  console.log(`SKIP  simulator did not start: ${sim.reason}`);
  process.exit(0);
}
const BASE = sim.base;
const LIB = readFileSync(new URL("../node_modules/maplibre-gl/dist/maplibre-gl.js", import.meta.url));
const CSS = readFileSync(new URL("../node_modules/maplibre-gl/dist/maplibre-gl.css", import.meta.url));
const GREY = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+ip1sAAAAASUVORK5CYII=", "base64");

const browser = await chromium.launch();
const { check, summary } = makeRunner(browser);

async function routes(context, { library, tiles }) {
  await context.route("https://cdn.jsdelivr.net/**", (route) => {
    if (!library) return route.abort();
    const css = route.request().url().endsWith(".css");
    return route.fulfill({ status: 200, contentType: css ? "text/css" : "application/javascript", body: css ? CSS : LIB });
  });
  await context.route("https://tiles.openfreemap.org/**", (route) =>
    tiles ? route.fulfill({ status: 200, contentType: "application/json", headers: { "Access-Control-Allow-Origin": "*" }, body: JSON.stringify(TEST_STYLE) }) : route.abort(),
  );
  await context.route("https://tile.openstreetmap.org/**", (route) => route.fulfill({ status: 200, contentType: "image/png", body: GREY, headers: { "Access-Control-Allow-Origin": "*" } }));
}

await fetch(`${BASE}/sim/control/reset`, { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });

await check("panel: the map loads; Set start here parks the car where the inputs say", async (page, context) => {
  await routes(context, { library: true, tiles: true });
  await page.goto(`${BASE}/`);
  await page.locator("#vmap canvas").waitFor({ timeout: 15000 });
  assert.equal(await page.locator("#v-fallback").isHidden(), true, "no fallback when the map works");
  await page.locator("#v-lat").fill("10.05");
  await page.locator("#v-lon").fill("77.10");
  await page.locator("#v-set").click();
  await page.locator("#v-status").filter({ hasText: "parked" }).waitFor({ timeout: 5000 });
  const v = await (await fetch(`${BASE}/sim/vehicle`)).json();
  assert.equal(v.state, "parked");
  assert.deepEqual([v.position.lat, v.position.lon], [10.05, 77.1]);
  await page.locator(".car").waitFor({ timeout: 5000 });
}, { viewport: LAPTOP });

await check("panel: an event spawned at the marker is listed, drawn, not stacked, and deleted", async (page, context) => {
  await routes(context, { library: true, tiles: true });
  await page.goto(`${BASE}/`);
  await page.locator("#vmap canvas").waitFor({ timeout: 15000 });
  await page.locator("#e-where").selectOption("point");
  await page.locator('#e-kinds [data-kind="heavy_rain"]').click();
  await page.locator("#e-list li").filter({ hasText: "Heavy rain" }).waitFor({ timeout: 5000 });
  await page.locator('#e-kinds [data-kind="heavy_rain"]').click(); // the same again: replaces, no second row
  await page.waitForTimeout(2500);
  assert.equal(await page.locator("#e-list li").count(), 1, "no stacking");
  assert.equal(await page.evaluate(() => !!vmap.getLayer("vevents-fill")), true, "the circle is on the map");
  await page.locator("#e-list [data-del]").click();
  await page.locator("#e-list").filter({ hasText: "no events" }).waitFor({ timeout: 5000 });
}, { viewport: LAPTOP });

await check("panel: without the map library the fallback says so and the inputs still work", async (page, context) => {
  await routes(context, { library: false, tiles: false });
  await page.goto(`${BASE}/`);
  await page.locator("#v-fallback").filter({ hasText: "Map unavailable" }).waitFor({ timeout: 5000 });
  await page.locator("#v-lat").fill("10.02");
  await page.locator("#v-lon").fill("77.05");
  await page.locator("#v-set").click();
  await page.locator("#v-status").filter({ hasText: "10.02000, 77.05000" }).waitFor({ timeout: 5000 });
}, { allowFailedLoads: true, viewport: LAPTOP });

await check("panel: when the map tiles fail the fallback shows", async (page, context) => {
  await routes(context, { library: true, tiles: false });
  await page.goto(`${BASE}/`);
  await page.locator("#v-fallback").filter({ hasText: "tiles did not load" }).waitFor({ timeout: 15000 });
}, { allowFailedLoads: true, viewport: LAPTOP });

await browser.close();
sim.stop();
const { passed, failed } = summary();
console.log(`\n${passed} passed, ${failed} failed`);
if (failed > 0) process.exitCode = 1;
