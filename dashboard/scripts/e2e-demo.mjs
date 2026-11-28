// The 3-minute demo script (docs/v1/V1_PLAN.md section 10) as one Playwright run against a running backend
// (npm run test:e2e:demo). Start the backend first, with a monitor token and a look-ahead that covers tomorrow:
//   MONITOR_TOKEN=demo-token MONITOR_LOOKAHEAD_HOURS=48 RECOMMENDER_MODE=canned WEATHER_MODE=mock \
//     uvicorn backend.app.main:app --port 8000          (ROUTING_MODE defaults to osrm, served from .route_cache)
// Targets are picked from the plan the backend returns, not hard-coded. One screenshot per step goes to
// dashboard/screenshots/demo-<n>-*.png. Step 7 (groups) is skipped: P7 is not built.
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";
import { createServer } from "vite";

const API = process.env.VITE_API_URL ?? "http://localhost:8000";
const TOKEN = process.env.MONITOR_TOKEN ?? "demo-token";
const ROOT = fileURLToPath(new URL("..", import.meta.url));
const OUT = fileURLToPath(new URL("../screenshots/", import.meta.url));
mkdirSync(OUT, { recursive: true });

let health;
try {
  health = await (await fetch(`${API}/api/health`)).json();
} catch {
  console.log(`No backend at ${API}. Start it first (see the top of this file).`);
  process.exit(2);
}
console.log(`backend: ${health.recommender_mode} ranking, ${health.weather_mode} weather, ${health.itinerary_store} store`);

const server = await createServer({ root: ROOT, server: { port: 5173, strictPort: true }, logLevel: "error" });
await server.listen();
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1280, height: 1400 } });
const errors = [];
page.on("pageerror", (e) => errors.push(String(e)));
const timings = [];
let failed = false;

async function step(n, name, fn) {
  const started = Date.now();
  try {
    await fn();
    timings.push([n, name, Date.now() - started]);
    console.log(`PASS  ${n}. ${name} (${((Date.now() - started) / 1000).toFixed(1)} s)`);
    await page.screenshot({ path: `${OUT}demo-${n}-${name.replace(/\W+/g, "-").toLowerCase()}.png` });
  } catch (e) {
    failed = true;
    console.log(`FAIL  ${n}. ${name}\n      ${String(e.message ?? e).split("\n").join("\n      ")}`);
    await page.screenshot({ path: `${OUT}demo-fail-${n}.png` }).catch(() => {});
    throw e;
  }
}

const api = async (path, init) => {
  const r = await fetch(`${API}${path}`, init);
  return { status: r.status, body: r.status === 204 ? null : await r.json() };
};
const post = (body, headers = {}) => ({ method: "POST", headers: { "Content-Type": "application/json", ...headers }, body: JSON.stringify(body) });
const stops = (day) => page.locator(`section.day[data-day="${day}"] .card-name`).allTextContents();
const head = async (id) => (await api(`/api/itineraries/${id}/head`)).body.version;
const current = async (id) => (await api(`/api/itineraries/${id}`)).body;
const movable = (v) => !v.locked && v.status === "planned";

let itinerary;
let id;

try {
  await step(1, "Create a 2-day Munnar plan", async () => {
    await page.goto(`http://localhost:5173/`);
    const planned = page.waitForResponse((r) => r.url().endsWith("/api/plan") && r.request().method() === "POST", { timeout: 90000 });
    await page.getByRole("button", { name: "Plan trip" }).click();
    const response = await planned;
    assert.equal(response.status(), 200);
    itinerary = (await response.json()).itinerary;
    id = itinerary.itinerary_id;
    await page.locator(".trip").waitFor();
    assert.equal(itinerary.days.length, 2);
    await page.getByText("Weather and conditions").waitFor();
    await page.locator(".leaflet-container").waitFor();
    const badges = await page.locator(".badge").count();
    assert.ok(badges > 0, "condition badges (hours, crowd, estimates) on the stops");
    await page.getByRole("button", { name: "Edit stops" }).click();
    await page.locator(".handle").first().waitFor();
  });

  await step(2, "Remove a stop, pick a replacement", async () => {
    const stop = itinerary.days[0].visits.find(movable);
    await page.getByRole("button", { name: `Actions for ${stop.name}` }).click();
    await page.getByRole("button", { name: "Remove", exact: true }).click();
    await page.getByRole("button", { name: "Not interested" }).click();
    await page.getByRole("heading", { name: `Instead of ${stop.name}, try` }).waitFor();
    const cards = page.locator(".suggestion");
    assert.ok((await cards.count()) >= 1, "replacement cards");
    const card = await cards.first().textContent();
    assert.match(card, /min/, "cards show the extra minutes");
    const pick = await cards.first().locator(".card-name").textContent();
    await cards.first().getByRole("button", { name: `Add ${pick}` }).click();
    await page.getByText(`Added ${pick} to day 1.`).waitFor();
    await page.locator(".diff-summary").waitFor();
    assert.ok((await page.locator(".leaflet-overlay-pane path[stroke='#7B8587']").count()) > 0, "old route dashed grey");
    itinerary = await current(id);
  });

  await step(3, "Drag to another day: show what breaks, offer a fix", async () => {
    // Find a move to the other day that the backend refuses, preferring one whose fix is removing another stop.
    let found = null;
    for (const from of itinerary.days) {
      const to = itinerary.days.find((d) => d.day !== from.day);
      for (const v of from.visits.filter(movable)) {
        for (let i = 0; i < to.visits.length; i++) {
          if (!movable(to.visits[i])) continue;
          const r = await api(`/api/itineraries/${id}/edit`, post({ base_version: itinerary.version, commit: false, op: "move_stop", day: from.day, poi_id: v.poi_id, to_day: to.day, to_index: i }));
          if (r.body.status !== "infeasible") continue;
          const withFix = r.body.violations.some((x) => x.fixes.includes("remove_stop") && x.poi_id && x.poi_id !== v.poi_id);
          if (!found || (withFix && !found.withFix)) found = { from, to, v, i, withFix, violation: r.body.violations[0] };
          if (withFix) break;
        }
        if (found?.withFix) break;
      }
      if (found?.withFix) break;
    }
    assert.ok(found, "an infeasible cross-day move exists");
    console.log(`      ${found.v.name} -> day ${found.to.day} position ${found.i + 1}: ${found.violation.message}`);

    await page.getByRole("tab", { name: "All days" }).click();
    const before = await stops(found.to.day);
    const handle = page.getByRole("button", { name: `Drag ${found.v.name} to move it` });
    const target = page.locator(`section.day[data-day="${found.to.day}"] li.stop[data-poi="${found.to.visits[found.i].poi_id}"] .card`);
    await target.scrollIntoViewIfNeeded();
    await handle.scrollIntoViewIfNeeded();
    const h = await handle.boundingBox();
    await page.mouse.move(h.x + h.width / 2, h.y + h.height / 2);
    await page.mouse.down();
    await page.mouse.move(h.x + h.width / 2, h.y + h.height / 2 + 12, { steps: 4 });
    const t = await target.boundingBox();
    await page.mouse.move(t.x + t.width / 2, t.y + t.height * 0.25, { steps: 25 });
    await page.locator(".drag-status.bad").waitFor({ timeout: 10000 });
    await page.screenshot({ path: `${OUT}demo-3a-drag-refused.png` });
    await page.mouse.up();
    await page.getByText(/^Not moved\./).waitFor();
    assert.deepEqual(await stops(found.to.day), before, "nothing moved");

    // The same move from the menu shows the reason and, when the scheduler has one, a fix button.
    await page.getByRole("button", { name: `Actions for ${found.v.name}` }).click();
    await page.getByRole("button", { name: "Move to day or position" }).click();
    await page.getByRole("combobox", { name: "Day" }).selectOption(String(found.to.day));
    await page.getByRole("combobox", { name: "Position" }).selectOption(String(found.i + 1));
    await page.getByRole("button", { name: "Move", exact: true }).click();
    await page.locator(".stop-menu .problem").waitFor();
    if (found.withFix) {
      await page.locator(".stop-menu .problem").getByRole("button", { name: /^Remove / }).first().waitFor();
      console.log("      fix offered: " + (await page.locator(".stop-menu .problem button").first().textContent()));
    } else {
      console.log("      no remove-another-stop fix for this move; the reason is shown");
    }
    await page.keyboard.press("Escape");
  });

  await step(4, "Add a place by search", async () => {
    itinerary = await current(id);
    const inTrip = new Set(itinerary.days.flatMap((d) => d.visits.map((v) => v.poi_id)));
    const pois = (await api("/api/pois?region=munnar")).body;
    let choice = null;
    for (const p of pois) {
      if (inTrip.has(p.poi_id)) continue;
      const r = await api(`/api/itineraries/${id}/edit`, post({ base_version: itinerary.version, commit: false, op: "insert_stop", day: 2, poi_id: p.poi_id, position: "best" }));
      if (r.body.status === "preview") { choice = p; break; }
    }
    assert.ok(choice, "some place fits day 2");
    await page.getByRole("button", { name: "Add place" }).click();
    await page.getByLabel("Search places").fill(choice.name.slice(0, 12));
    await page.locator(".search-results li", { hasText: choice.name }).first().getByRole("button", { name: "Add to day 2" }).click();
    await page.waitForFunction((name) => [...document.querySelectorAll('section.day[data-day="2"] .card-name')].some((n) => n.textContent === name), choice.name);
  });

  await step(5, "Lock, change a stay, undo, history", async () => {
    itinerary = await current(id);
    const [a, b] = itinerary.days[1].visits.filter(movable);
    const waitHead = async (above) => {
      for (let i = 0; i < 60; i++) {
        if ((await head(id)) > above) return;
        await new Promise((r) => setTimeout(r, 250));
      }
      throw new Error(`no new version after ${above}`);
    };

    const v0 = await head(id);
    await page.getByRole("button", { name: `Actions for ${a.name}` }).click();
    await page.getByRole("button", { name: "Lock", exact: true }).click();
    await page.getByLabel(`${a.name} is locked and cannot be dragged`).waitFor();
    await waitHead(v0);

    const v1 = await head(id);
    await page.getByRole("button", { name: `Actions for ${b.name}` }).click();
    await page.getByRole("button", { name: "Change stay" }).click();
    const stay = page.getByLabel("Stay (minutes)");
    const minutes = Number(await stay.inputValue());
    let fits = null;
    for (const m of [minutes + 15, minutes + 5, minutes - 10, minutes - 5]) {
      const r = await api(`/api/itineraries/${id}/edit`, post({ base_version: v1, commit: false, op: "set_duration", day: 2, poi_id: b.poi_id, minutes: m }));
      if (r.body.status === "preview") { fits = m; break; }
    }
    assert.ok(fits, `some stay change fits for ${b.name}`);
    await stay.fill(String(fits));
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await waitHead(v1);
    const v2 = await head(id);

    await page.getByRole("toolbar", { name: "Editing" }).getByRole("button", { name: "Undo" }).click();
    await waitHead(v2);
    const versions = (await api(`/api/itineraries/${id}/versions`)).body;
    assert.equal(versions.at(-1).source, "undo");
    const now = await current(id);
    const lockedNow = now.days[1].visits.find((v) => v.poi_id === a.poi_id);
    assert.ok(lockedNow?.locked, "undo took back the stay change, not the lock");

    await page.getByRole("button", { name: "History" }).click();
    await page.locator(".version", { hasText: "Planned" }).waitFor();
    assert.equal(await page.locator(".version").count(), versions.length, "every change is a version");
    await page.screenshot({ path: `${OUT}demo-5a-history.png` });
    await page.getByRole("region", { name: "History" }).getByRole("button", { name: "Close", exact: true }).click();
  });

  await step(6, "Conditions change: tick, banner, diff, accept", async () => {
    const tomorrow = itinerary.days[0].date;
    const rain = await api("/api/monitor/mock-weather", post({ rain: { [tomorrow]: [["14:00", "17:00"]] } }));
    assert.equal(rain.status, 200, "backend runs with WEATHER_MODE=mock");
    const before = await head(id);
    const tick = await api("/api/monitor/tick", post({ itinerary_ids: [id] }, { "X-Monitor-Token": TOKEN }));
    assert.equal(tick.status, 200, JSON.stringify(tick.body));
    assert.equal(tick.body.proposals_created.length, 1, `tick: ${JSON.stringify(tick.body)}`);
    assert.equal(await head(id), before, "the tick changed nothing by itself");

    const banner = page.getByRole("region", { name: "Suggested change" });
    await banner.waitFor({ timeout: 15000 }); // the dashboard polls proposals every 10 s
    await banner.getByText("Nothing changes unless you accept.").waitFor();
    console.log("      " + (await banner.locator(".proposal-reason").textContent()));
    await banner.getByRole("button", { name: "See changes" }).click();
    await page.screenshot({ path: `${OUT}demo-6a-proposal-diff.png` });
    await banner.getByRole("button", { name: "Accept" }).click();
    await page.getByText(/^Applied the change for:/).waitFor();
    const versions = (await api(`/api/itineraries/${id}/versions`)).body;
    assert.equal(versions.at(-1).source, "monitor");
    await api("/api/monitor/mock-weather", post({ rain: {} }));
  });

  await step(8, "Trace view: every step visible", async () => {
    await page.getByRole("button", { name: "Pipeline" }).or(page.getByRole("link", { name: "Pipeline" })).or(page.getByRole("tab", { name: "Pipeline" })).first().click();
    const stages = (await api("/api/traces?limit=2000")).body.map((s) => s.stage);
    for (const s of ["recommend.validate", "edit.apply", "edit.suggest", "store.save", "monitor.propose", "monitor.validate"]) {
      assert.ok(stages.includes(s), `trace has ${s}`);
    }
    await page.waitForTimeout(1500);
  });

  assert.deepEqual(errors, [], "no uncaught page errors");
} catch {
  failed = true;
} finally {
  await api("/api/monitor/mock-weather", post({ rain: {} })).catch(() => {});
  await browser.close();
  await server.close();
}

console.log(`\nDemo ${failed ? "FAILED" : "passed"}. Step times: ${timings.map(([n, , ms]) => `${n}: ${(ms / 1000).toFixed(1)} s`).join(", ")}`);
console.log(`Screenshots: ${OUT}`);
process.exit(failed ? 1 : 0);
