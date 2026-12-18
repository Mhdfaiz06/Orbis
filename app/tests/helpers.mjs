import { tmpdir } from "node:os";
// Shared pieces of the app's browser tests (Playwright library + node, no second test runner).
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { deflateSync } from "node:zlib";

export const REPO = fileURLToPath(new URL("../../", import.meta.url));
export const APP = fileURLToPath(new URL("../", import.meta.url));
export const PHONE = { width: 390, height: 844 };
export const LAPTOP = { width: 1280, height: 800 };

/** A fixed "now" (IST morning, a few days before the mock trip) so dates and screenshots do not change from day to day. */
export const FIXED_NOW = new Date("2026-12-10T09:00:00+05:30");

/** A check runner: fresh context per check, any console error fails it. Returns { check, summary }. */
/** Open the app as a returning user: the splash already played this session and the welcome page was done
 * (orbis.splash.seen, orbis.onboarded; docs/webapp/2_DESIGN.md section 5). Intro tests use a fresh context instead. */
export async function returningUser(context) {
  await context.addInitScript(() => {
    try {
      sessionStorage.setItem("orbis.splash.seen", "1");
      localStorage.setItem("orbis.onboarded", "1");
    } catch {
      // storage blocked: the app skips the intro anyway
    }
  });
}

export function makeRunner(browser, { only = "", shots = null, contextOptions = {} } = {}) {
  let passed = 0;
  let failed = 0;

  async function check(name, fn, { viewport = PHONE, allowFailedLoads = false, setup = null } = {}) {
    if (only && !name.includes(only)) return;
    const context = await browser.newContext({ viewport, ...contextOptions });
    await returningUser(context);
    const page = await context.newPage();
    const errors = [];
    page.on("console", (m) => m.type() === "error" && errors.push(m.text() + (m.location()?.url ? ` (${m.location().url})` : "")));
    page.on("pageerror", (e) => errors.push(String(e)));
    try {
      if (setup) await setup(page, context);
      await fn(page, context);
      const real = allowFailedLoads ? errors.filter((e) => !e.startsWith("Failed to load resource")) : errors;
      assert.deepEqual(real, [], "no console errors");
      passed += 1;
      console.log(`PASS  ${name}`);
    } catch (e) {
      failed += 1;
      console.log(`FAIL  ${name}\n    ${String(e.message ?? e).split("\n").join("\n    ")}`);
      if (shots) await page.screenshot({ path: `${shots}fail-${name.replace(/\W+/g, "-")}.png` }).catch(() => {});
    } finally {
      await context.close();
    }
  }

  return { check, summary: () => ({ passed, failed }) };
}

export async function tab(page, id) {
  // spec 15 6.1: the dock hides while the sheet scrolls down and on an idle full-screen map; the grab pill brings it back
  if (await page.getByTestId("grab-pill").isVisible().catch(() => false)) await page.getByTestId("grab-pill").click();
  await page.getByTestId(`tab-${id}`).click();
  await page.locator(`.tab[aria-current="page"][data-testid="tab-${id}"]`).waitFor();
}

export async function noOverflow(page) {
  const { s, c } = await page.evaluate(() => ({ s: document.documentElement.scrollWidth, c: document.documentElement.clientWidth }));
  assert.ok(s <= c, `no horizontal scroll (${s} > ${c})`);
}

export const dayStops = (page, day) => page.getByTestId(`day-list-${day}`).getByTestId("stop-name").allTextContents();

export async function stopCount(page, day, n) {
  await page.waitForFunction(([d, count]) => document.querySelectorAll(`[data-testid="day-list-${d}"] [data-testid="stop-name"]`).length === count, [day, n]);
}

// A plain grey 256 px PNG for map tiles: tests never call OpenStreetMap, and screenshots stay the same.
function greyPng(size = 256, grey = 0xdd) {
  const crcTable = Array.from({ length: 256 }, (_, n) => {
    let c = n;
    for (let k = 0; k < 8; k += 1) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    return c >>> 0;
  });
  const crc = (buf) => {
    let c = 0xffffffff;
    for (const b of buf) c = crcTable[(c ^ b) & 0xff] ^ (c >>> 8);
    return (c ^ 0xffffffff) >>> 0;
  };
  const chunk = (type, data) => {
    const body = Buffer.concat([Buffer.from(type, "ascii"), data]);
    const out = Buffer.alloc(body.length + 8);
    out.writeUInt32BE(data.length, 0);
    body.copy(out, 4);
    out.writeUInt32BE(crc(body), body.length + 4);
    return out;
  };
  const header = Buffer.alloc(13);
  header.writeUInt32BE(size, 0);
  header.writeUInt32BE(size, 4);
  header[8] = 8; // bit depth
  header[9] = 0; // greyscale
  const rows = Buffer.alloc((size + 1) * size, grey);
  for (let y = 0; y < size; y += 1) rows[y * (size + 1)] = 0; // filter byte per row
  return Buffer.concat([Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]), chunk("IHDR", header), chunk("IDAT", deflateSync(rows)), chunk("IEND", Buffer.alloc(0))]);
}
const GREY_TILE = greyPng();

export async function stubTiles(context) {
  await context.route("https://tile.openstreetmap.org/**", (route) => route.fulfill({ status: 200, contentType: "image/png", body: GREY_TILE, headers: { "Access-Control-Allow-Origin": "*" } }));
  // The map home's vector style (OpenFreeMap): a tiny raster style over the stubbed tiles, so tests use no network.
  await context.route("https://tiles.openfreemap.org/**", (route) =>
    route.fulfill({ status: 200, contentType: "application/json", headers: { "Access-Control-Allow-Origin": "*" }, body: JSON.stringify(TEST_STYLE) }),
  );
}

export const TEST_STYLE = {
  version: 8,
  sources: { osm: { type: "raster", tiles: ["https://tile.openstreetmap.org/{z}/{x}/{y}.png"], tileSize: 256, maxzoom: 19 } },
  layers: [{ id: "osm", type: "raster", source: "osm" }],
};

/** After planning: the sheet shows the trip's summary over the map; raise the Itinerary section to use its cards. */
/** Spec 15: plan through the wizard (six steps with their defaults: tomorrow, 2 days, nature, moderate), wait for the
 * preview, press Proceed; returns on the map home with the itinerary section. `base` ends with "/" or "?...". */
export async function planWithWizard(page, base, { region = "munnar", interests = [], pace = null, timeout = 120000 } = {}) {
  await page.goto(`${base}#/plan/where`);
  await page.getByTestId(`region-${region}`).click({ timeout: 30000 });
  for (let i = 0; i < 3; i++) await page.getByTestId("wizard-next").click(); // to Interests
  for (const key of interests) await page.getByTestId(`interest-${key}`).click();
  await page.getByTestId("wizard-next").click(); // to Pace
  if (pace) await page.getByTestId(`pace-${pace}`).click();
  for (let i = 0; i < 2; i++) await page.getByTestId("wizard-next").click(); // Extras, then See my plan
  await page.getByTestId("proceed").click({ timeout });
  await page.locator('.tab[aria-current="page"][data-testid="tab-itinerary"]').waitFor({ timeout });
}

export async function raiseItinerary(page, timeout = 60000) {
  await page.locator('.tab[aria-current="page"][data-testid="tab-itinerary"]').waitFor({ timeout });
  await page.locator('[data-testid="bottom-sheet"][data-snap="peek"]').waitFor({ timeout });
  await tab(page, "itinerary");
}

/** Start a uvicorn app from the repo on `port` and wait for GET `health`. Resolves to { base, stop } or { reason }. */
async function startUvicorn(appPath, port, env, health, what) {
  const venv = [`${REPO}.venv/Scripts/python.exe`, `${REPO}.venv/bin/python`].find((p) => existsSync(p));
  const python = process.env.PYTHON ?? venv ?? "python";
  let log = "";
  let exited = false;
  let child;
  try {
    child = spawn(python, ["-m", "uvicorn", appPath, "--host", "127.0.0.1", "--port", String(port)], { cwd: REPO, env: { ...process.env, ...env, ...NO_LIVE_PLACES }, stdio: ["ignore", "ignore", "pipe"] });
  } catch (e) {
    return { reason: String(e) };
  }
  child.on("error", (e) => {
    exited = true;
    log += String(e);
  });
  child.on("exit", () => (exited = true));
  child.stderr.on("data", (d) => (log += d));
  const base = `http://localhost:${port}`;
  for (let i = 0; i < 60 && !exited; i += 1) {
    try {
      if ((await fetch(`${base}${health}`)).ok) return { base, stop: () => child.kill(), log: () => log };
    } catch {
      // not up yet
    }
    await new Promise((r) => setTimeout(r, 500));
  }
  child.kill();
  return { reason: `${what} did not start:
${log.slice(-1500)}` };
}

/** The offline demo settings (memory store, mock weather, canned ranking). */
// Spec 11: a test backend never reaches Google Places, Wikidata or the place AI tagging, whatever .env holds
// (load_dotenv never overrides a variable that is already set), and its Places ledger is a throwaway file.
export const NO_LIVE_PLACES = {
  GOOGLE_PLACES_API_KEY: "",
  PLACES_LLM: "off",
  PLACES_WIKIDATA: "off",
  PLACES_LEDGER_PATH: `${tmpdir()}/orbis-e2e-ledger-${process.pid}.sqlite3`,
  PLACES_DB_PATH: `${tmpdir()}/orbis-e2e-places-${process.pid}.sqlite3`,
};
export const DEMO_ENV = { ITINERARY_STORE: "memory", WEATHER_MODE: "mock", RECOMMENDER_MODE: "canned", RECOMMENDER_FALLBACK: "canned", ALNS_ITERATIONS: "20", ...NO_LIVE_PLACES };

/** Start the backend with the offline demo settings on `port` (plus `extraEnv`). Resolves to { base, stop } or { reason }. */
export async function startBackend(port, extraEnv = {}) {
  return startUvicorn("backend.app.main:app", port, { ...DEMO_ENV, ...extraEnv }, "/health", "the backend");
}

/** Start the simulator service (simulator.server:app) on `port`. Resolves to { base, stop } or { reason }. */
export async function startSimulator(port, extraEnv = {}) {
  return startUvicorn("simulator.server:app", port, extraEnv, "/health", "the simulator");
}
