// 7.3 Screenshots of every key state into docs/screens/<state>-390.png and -1280.png (npm run screens).
// Starts its own Vite dev server; ?mock=1 for everything except the error state (stubbed /api answers). The clock is
// fixed (helpers FIXED_NOW), map tiles are plain grey and animations are off, so reruns give the same pictures.
import { mkdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";
import { createServer } from "vite";
import { APP, FIXED_NOW, LAPTOP, PHONE, returningUser, stubTiles, tab, raiseItinerary } from "./helpers.mjs";

const OUT = process.env.ORBIS_SCREENS_OUT ?? fileURLToPath(new URL("../../docs/screens/", import.meta.url));
const PORT = 5187;
const ORIGIN = `http://localhost:${PORT}/`;
const MOCK = `${ORIGIN}?mock=1`;
const ONLY = process.argv[2] ?? "";
const SENTENCE = "3 days in Munnar from 19 December, we love tea and waterfalls, budget 20000, no long drives";
// Every capability off (servers stubbed in the error and mode-warning pictures turn on what they need).
const OFF = Object.fromEntries(["mode", "sim", "live", "reminders", "push", "checkup", "nl_parse", "results", "split", "traffic_google", "groups", "agent", "events", "learning", "discover", "place_search"].map((f) => [f, false]));

mkdirSync(OUT, { recursive: true });
const server = await createServer({ root: APP, server: { port: PORT, strictPort: true }, logLevel: "error" });
await server.listen();
const browser = await chromium.launch();
const written = [];
const problems = [];

async function capture(name, steps, { url = MOCK, routes = null, fresh = false } = {}) {
  if (ONLY && !name.includes(ONLY)) return;
  for (const [label, viewport] of [["390", PHONE], ["1280", LAPTOP]]) {
    const context = await browser.newContext({ viewport });
    if (!fresh) await returningUser(context); // fresh: a first visit ever (splash, welcome)
    const page = await context.newPage();
    try {
      await stubTiles(context);
      if (routes) await context.route("http://localhost:8000/**", routes);
      await page.clock.setFixedTime(FIXED_NOW);
      await page.goto(url);
      if (!fresh) await page.getByTestId("tab-plan").waitFor();
      await steps(page, context);
      await page.waitForTimeout(300); // layout settles (map tiles, fonts)
      const path = `${OUT}${name}-${label}.png`;
      await page.screenshot({ path, animations: "disabled", caret: "hide" });
      written.push(`${name}-${label}.png`);
    } catch (e) {
      problems.push(`${name}-${label}: ${String(e.message ?? e).split("\n")[0]}`);
    } finally {
      await context.close();
    }
  }
}

/** Plan the example trip from the sentence, as a traveller would. */
async function planned(page) {
  await page.getByTestId("nl-text").fill(SENTENCE);
  await page.getByTestId("nl-fill").click();
  await page.getByTestId("nl-result").waitFor();
  await page.getByTestId("field-group-size").fill("2");
  await page.getByTestId("plan-submit").click();
  await page.getByTestId("planning").waitFor({ state: "detached", timeout: 15000 });
  await raiseItinerary(page);
  await page.getByTestId("itinerary").waitFor();
}

async function startScenario(page, name) {
  await tab(page, "trip");
  await page.getByTestId("sim-handle").click();
  await page.getByTestId(`sim-start-${name}`).click();
  await page.getByTestId("sim-log").filter({ hasText: `scenario ${name} started` }).waitFor({ timeout: 10000 });
}

await capture("plan-form", async () => {});

await capture("plan-nl-filled", async (page) => {
  await page.getByTestId("nl-text").fill(SENTENCE);
  await page.getByTestId("nl-fill").click();
  await page.getByTestId("nl-result").waitFor();
  await page.getByTestId("nl-box").scrollIntoViewIfNeeded();
});

await capture("planning", async (page) => {
  await page.getByTestId("plan-submit").click();
  await page.getByTestId("planning").waitFor();
});

await capture("itinerary", async (page) => {
  await planned(page);
  await page.getByTestId("trip-map").waitFor();
});

await capture("remove-with-replacements", async (page) => {
  await planned(page);
  await page.getByTestId("day-list-1").getByTestId("stop-actions").first().click();
  await page.getByTestId("action-remove").click();
  await page.getByTestId("add-suggestion").first().waitFor();
});

await capture("stop-menu", async (page) => {
  await planned(page);
  await page.getByTestId("day-list-1").getByTestId("stop-actions").first().click();
  await page.getByTestId("stop-sheet").waitFor();
});

await capture("history", async (page) => {
  await planned(page);
  await page.getByTestId("day-list-1").getByTestId("stop-actions").first().click();
  await page.getByTestId("action-remove").click();
  await page.getByTestId("leave-removed").click();
  await page.getByTestId("suggestions-sheet").waitFor({ state: "detached" });
  await page.getByTestId("snackbar").getByRole("button", { name: "Dismiss" }).click();
  await page.getByTestId("open-history").click();
  await page.getByTestId("version-1").locator(".version-button").click();
  await page.getByTestId("version-preview").waitFor();
});

await capture("read-only-past-trip", async (page) => {
  await planned(page);
  await page.clock.setFixedTime(new Date("2027-01-20T09:00:00+05:30"));
  await page.reload();
  await tab(page, "itinerary");
  await page.getByTestId("read-only").waitFor();
});

await capture("trip", async (page) => {
  await planned(page);
  await tab(page, "trip");
  await page.getByTestId("navigate").waitFor();
});

await capture("proposal", async (page) => {
  await planned(page);
  await startScenario(page, "rain_at_noon");
  await page.getByTestId("proposal").first().waitFor({ timeout: 15000 });
  await page.getByTestId("proposal").first().scrollIntoViewIfNeeded();
});

await capture("simulator", async (page) => {
  await planned(page);
  await startScenario(page, "rain_at_noon");
  await page.getByTestId("simulator").scrollIntoViewIfNeeded();
});

await capture("simulator-open", async (page) => {
  await planned(page);
  await tab(page, "trip");
  await page.getByTestId("sim-handle").click();
  await page.getByTestId("sim-clock-now").waitFor();
  await page.getByTestId("sim-tile-rain").click();
  await page.getByTestId("simulator").scrollIntoViewIfNeeded();
});

await capture("mode-live", async (page) => {
  await planned(page);
  await page.getByTestId("mode-toggle").getByTestId("mode-live").click();
  await page.getByTestId("mode-toast").waitFor();
  await tab(page, "more");
  await page.getByTestId("mode").scrollIntoViewIfNeeded();
});

await capture("mode-sim", async (page) => {
  await planned(page);
  await tab(page, "trip");
  await page.getByTestId("sim-time").waitFor();
});

await capture("discover", async (page) => {
  await planned(page);
  await page.getByTestId("discover-open").click();
  await page.getByTestId("discover-sheet").waitFor();
});

await capture("insights", async (page) => {
  await tab(page, "more");
  await page.getByTestId("insights").scrollIntoViewIfNeeded();
  await page.getByTestId("learning").waitFor();
});

await capture("running-late", async (page) => {
  await planned(page);
  await tab(page, "trip");
  await page.getByTestId("running-late").click();
  await page.getByTestId("late-30").waitFor();
});

await capture("group-start", async (page) => {
  await tab(page, "group");
});

await capture("group-members", async (page) => {
  await tab(page, "group");
  await page.getByTestId("group-mode-join").click();
  const code = (await page.getByTestId("demo-code").locator(".mono").textContent()).trim();
  await page.getByTestId("group-code").fill(code);
  await page.getByTestId("group-name").fill("Meera");
  await page.getByTestId("group-submit").click();
  await page.getByTestId("member").nth(1).waitFor();
});

await capture("more", async (page) => {
  await planned(page);
  await tab(page, "more");
  await page.getByTestId("health").waitFor();
});

await capture("more-permissions", async (page) => {
  await tab(page, "more");
  await page.getByTestId("push-note").waitFor();
  await page.getByTestId("permissions").scrollIntoViewIfNeeded();
});

await capture("empty-itinerary", async (page) => {
  await tab(page, "itinerary");
  await page.getByTestId("empty-state").waitFor();
});

await capture("empty-trip", async (page) => {
  await tab(page, "trip");
  await page.getByTestId("empty-state").waitFor();
});

await capture("offline", async (page, context) => {
  await context.setOffline(true);
  await page.getByTestId("offline-banner").waitFor();
});

// First visit ever: the splash (at its end state; animations are disabled for the picture), the welcome page, the
// three "How it works" cards.
await capture("splash", async (page) => {
  await page.getByTestId("splash").waitFor();
}, { url: ORIGIN, fresh: true, routes: (route) => route.abort() });

await capture("welcome", async (page) => {
  await page.getByTestId("welcome").waitFor();
  await page.getByTestId("splash").waitFor({ state: "detached", timeout: 3000 });
}, { url: ORIGIN, fresh: true, routes: (route) => route.abort() });

await capture("onboarding", async (page) => {
  await page.getByTestId("splash").waitFor({ state: "detached", timeout: 3000 });
  await page.getByTestId("welcome-how").click();
  await page.getByTestId("onboarding-next").click();
  await page.getByTestId("onboarding-card-2").waitFor();
}, { url: ORIGIN, fresh: true, routes: (route) => route.abort() });

// The simulator is down: switched to Simulation anyway, with the warning under the top bar.
{
  const LIVE = { mode: "live", modes: ["live", "sim"], clock: "2026-12-10T09:00:00", weather: "mock", traffic: "osrm", ai: "offline", ai_wanted: "offline", gps: "device", sim_url: "http://localhost:8100", sim_public_url: "http://localhost:8100", sim_reachable: null };
  let current = LIVE;
  await capture("mode-warning", async (page) => {
    current = LIVE;
    await page.getByTestId("mode-toggle").getByTestId("mode-sim").click();
    await page.getByTestId("mode-warning").waitFor();
  }, {
    url: ORIGIN,
    routes: (route) => {
      const request = route.request();
      const path = new URL(request.url()).pathname;
      if (path === "/api/capabilities") return route.fulfill({ json: { version: 2, features: { ...OFF, mode: true } } });
      if (path === "/api/mode") {
        if (request.method() === "POST") current = { ...LIVE, mode: "sim", clock: null, traffic: "sim", gps: "simulator", sim_reachable: false, warning: "The simulator is not reachable." };
        return route.fulfill({ json: current });
      }
      if (path === "/api/health") return route.fulfill({ json: { status: "ok" } });
      return route.abort();
    },
  });
}

// A server that answers the plan with 503: the error line under the form.
await capture(
  "error",
  async (page) => {
    await page.getByTestId("plan-submit").click();
    await page.getByTestId("plan-error").waitFor({ timeout: 10000 });
    await page.getByTestId("plan-error").scrollIntoViewIfNeeded();
  },
  {
    url: ORIGIN,
    routes: (route) => {
      const path = new URL(route.request().url()).pathname;
      if (path === "/api/capabilities") return route.fulfill({ json: { version: 2, features: OFF } });
      if (path === "/api/health") return route.fulfill({ json: { status: "ok" } });
      if (path === "/api/plan")
        return route.fulfill({ status: 503, json: { error: { code: "unavailable", message: "The planner is not available right now. Try again in a minute.", details: {} } } });
      return route.fulfill({ status: 404, json: { error: { code: "not_found", message: "Not found.", details: {} } } });
    },
  },
);

await browser.close();
await server.close();
console.log(`${written.length} screenshots written to ${OUT}`);
for (const p of problems) console.log(`FAIL  ${p}`);
if (problems.length) process.exitCode = 1;
