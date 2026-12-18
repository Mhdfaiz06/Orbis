// PWA checks (npm run test:e2e:pwa, app/tests/pwa.mjs) against the production build served by the real backend at /.
// Needs `npm run build` first. Starts uvicorn itself on port 8010 with the offline settings (memory store, mock
// weather, canned recommender, ALNS_ITERATIONS=20) and stops it by process id at the end.
// Checks: the app loads from the backend, the service worker controls the page, Chrome reports the app installable,
// no /api answer is in any cache, an offline reload shows the shell and the offline message, and a push message
// {title, body, tag} becomes a notification.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { existsSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";
import { returningUser } from "./helpers.mjs";

const REPO = fileURLToPath(new URL("../../", import.meta.url));
const PORT = 8010;
const BASE = `http://localhost:${PORT}`;
const PHONE = { width: 390, height: 844 };

if (!existsSync(`${REPO}app/dist/sw.js`)) {
  console.log("FAIL  app/dist/sw.js is missing: run npm run build first");
  process.exit(1);
}

const env = {
  ...process.env,
  ITINERARY_STORE: "memory",
  WEATHER_MODE: "mock",
  RECOMMENDER_MODE: "canned",
  RECOMMENDER_FALLBACK: "canned",
  ALNS_ITERATIONS: "20",
  // spec 11: never a live Google Places / Wikidata / AI tagging call from a test backend
  GOOGLE_PLACES_API_KEY: "",
  PLACES_LLM: "off",
  PLACES_WIKIDATA: "off",
  PLACES_LEDGER_PATH: `${process.env.TEMP ?? "/tmp"}/orbis-pwa-ledger-${process.pid}.sqlite3`,
  PLACES_DB_PATH: `${process.env.TEMP ?? "/tmp"}/orbis-pwa-places-${process.pid}.sqlite3`,
};
// PYTHON overrides; otherwise the repo's .venv (Windows or Unix layout), else python on the PATH.
const venv = [`${REPO}.venv/Scripts/python.exe`, `${REPO}.venv/bin/python`].find((p) => existsSync(p));
const python = process.env.PYTHON ?? venv ?? "python";
const server = spawn(python, ["-m", "uvicorn", "backend.app.main:app", "--host", "127.0.0.1", "--port", String(PORT)], { cwd: REPO, env, stdio: ["ignore", "ignore", "pipe"] });
let serverLog = "";
server.stderr.on("data", (d) => (serverLog += d));

async function waitForServer() {
  for (let i = 0; i < 60; i += 1) {
    try {
      if ((await fetch(`${BASE}/health`)).ok) return;
    } catch {
      // not up yet
    }
    await new Promise((r) => setTimeout(r, 500));
  }
  throw new Error(`backend did not start:\n${serverLog.slice(-2000)}`);
}

let passed = 0;
let failed = 0;
let browser;
let profile;

async function step(name, fn) {
  try {
    await fn();
    passed += 1;
    console.log(`PASS  ${name}`);
  } catch (e) {
    failed += 1;
    console.log(`FAIL  ${name}\n    ${String(e.message ?? e).split("\n").join("\n    ")}`);
  }
}

/** Every URL in every Cache Storage cache of the page's origin. */
async function cachedUrls(page) {
  return page.evaluate(async () => {
    const out = [];
    for (const name of await caches.keys()) {
      const cache = await caches.open(name);
      for (const request of await cache.keys()) out.push(`${name} ${new URL(request.url).pathname}`);
    }
    return out;
  });
}

try {
  await waitForServer();
  // Full Chromium in headless mode (the slimmer headless shell always denies notifications) with a real, throw-away
  // profile: a normal Playwright context counts as incognito, where Chrome never offers to install.
  profile = mkdtempSync(join(tmpdir(), "orbis-pwa-"));
  const context = await chromium.launchPersistentContext(profile, { channel: "chromium", viewport: PHONE });
  browser = context;
  await returningUser(context);
  const page = context.pages()[0] ?? (await context.newPage());
  const errors = [];
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  page.on("pageerror", (e) => errors.push(String(e)));

  await step("backend serves the production app at /, no console errors", async () => {
    const response = await page.goto(`${BASE}/`); // spec 15: the Launch page
    assert.equal(response?.status(), 200);
    await page.getByTestId("launch").waitFor();
    assert.deepEqual(errors, []);
  });

  await step("sw.js is served uncached with the precache list filled in", async () => {
    const response = await fetch(`${BASE}/sw.js`);
    assert.equal(response.status, 200);
    assert.equal(response.headers.get("cache-control"), "no-cache");
    const body = await response.text();
    assert.ok(!body.includes("__ORBIS_PRECACHE__") && !body.includes("__ORBIS_SW_VERSION__"), "placeholders replaced");
  });

  await step("service worker registers and controls the page", async () => {
    await page.waitForFunction(async () => (await navigator.serviceWorker.ready).active?.state === "activated", null, { timeout: 15000 });
    await page.waitForFunction(() => navigator.serviceWorker.controller !== null, null, { timeout: 15000 });
  });

  await step("Chrome reports the app installable (manifest, icons, service worker)", async () => {
    const cdp = await context.newCDPSession(page);
    const { installabilityErrors } = await cdp.send("Page.getInstallabilityErrors");
    assert.deepEqual(installabilityErrors, []);
    const { url, errors: manifestErrors } = await cdp.send("Page.getAppManifest");
    assert.ok(url.endsWith("/manifest.webmanifest"), url);
    assert.deepEqual(manifestErrors, []);
  });

  await step("shell is precached; no /api, /console or /health answer is in any cache", async () => {
    await page.reload(); // a controlled load: every /api call now passes the service worker
    await page.getByTestId("launch").waitFor();
    await page.evaluate(() => (window.location.hash = "#/more")); // the map home's More section
    await page.getByTestId("permissions").waitFor();
    const apiStatus = await page.evaluate(async () => (await fetch("/api/capabilities")).status);
    assert.equal(apiStatus, 200, "capabilities reached the network");
    const urls = await cachedUrls(page);
    assert.ok(urls.some((u) => u.endsWith(" /")), "index.html precached as /");
    assert.ok(urls.some((u) => /\/assets\/index-.+\.js$/.test(u)), "app bundle precached");
    const leaked = urls.filter((u) => / \/(api|console|health|ws)\b/.test(u));
    assert.deepEqual(leaked, [], "no network-only answers cached");
    assert.deepEqual(errors, []);
  });

  await step("offline reload shows the shell and the offline message", async () => {
    await context.setOffline(true);
    await page.reload();
    await page.getByTestId("tab-plan").waitFor({ timeout: 10000 });
    await page.getByTestId("offline-banner").waitFor();
    const banner = await page.getByTestId("offline-banner").textContent();
    assert.match(banner ?? "", /offline/i);
    for (const tab of ["itinerary", "trip", "more"]) {
      await page.getByTestId(`tab-${tab}`).click();
      await page.locator(`.tab[aria-current="page"][data-testid="tab-${tab}"]`).waitFor(); // a section of the map home
    }
    const urls = await cachedUrls(page);
    assert.deepEqual(urls.filter((u) => / \/api\//.test(u)), [], "still no /api in the cache");
    // Offline, the browser logs the failed /api calls; nothing else may be an error.
    const real = errors.filter((e) => !e.startsWith("Failed to load resource"));
    assert.deepEqual(real, []);
    await context.setOffline(false);
  });

  await step("/console/ is not taken over by the app's service worker", async () => {
    const result = await page.evaluate(async () => {
      const response = await fetch("/console/");
      return { status: response.status, text: await response.text() };
    });
    if (result.status === 404) return; // dashboard not built: nothing to check
    assert.equal(result.status, 200);
    assert.ok(!result.text.includes('src="/assets/index-'), "the console page, not the app's index.html");
  });

  await step("a push message {title, body, tag} shows a notification", async () => {
    await context.grantPermissions(["notifications"], { origin: BASE });
    const cdp = await context.newCDPSession(page);
    const registrationId = new Promise((resolve) =>
      cdp.on("ServiceWorker.workerRegistrationUpdated", ({ registrations }) => {
        const own = registrations.find((r) => r.scopeURL === `${BASE}/` && !r.isDeleted);
        if (own) resolve(own.registrationId);
      }),
    );
    await cdp.send("ServiceWorker.enable");
    const id = await Promise.race([registrationId, new Promise((_, reject) => setTimeout(() => reject(new Error("no registration id")), 5000))]);
    await cdp.send("ServiceWorker.deliverPushMessage", {
      origin: BASE,
      registrationId: id,
      data: JSON.stringify({ title: "Time to leave for Eravikulam", body: "About 35 minutes by road.", tag: "leave_now" }),
    });
    // Poll with evaluate: waitForFunction treats the promise of an async predicate as already truthy.
    let shown = null;
    for (let i = 0; i < 25 && !shown; i += 1) {
      shown = await page.evaluate(async () => {
        const list = await (await navigator.serviceWorker.ready).getNotifications({ tag: "leave_now" });
        return list.length ? { title: list[0].title, body: list[0].body } : null;
      });
      if (!shown) await page.waitForTimeout(200);
    }
    assert.deepEqual(shown, { title: "Time to leave for Eravikulam", body: "About 35 minutes by road." });
  });

} catch (e) {
  failed += 1;
  console.log(`FAIL  setup\n    ${String(e.message ?? e)}`);
} finally {
  await browser?.close();
  server.kill();
  if (profile) rmSync(profile, { recursive: true, force: true });
}

console.log(`\n${passed} passed, ${failed} failed`);
process.exit(failed ? 1 : 0);
