// Browser tests for M4 UI integration: capability `place_search`, GET /api/places/search,
// POST /api/places/import (confirmation + provisional confidence + 503 message), and GET /api/places/{poi_key}/insights.
import assert from "node:assert/strict";
import { chromium } from "playwright";
import { createServer } from "vite";
import { APP, makeRunner, stubTiles, tab } from "./helpers.mjs";

const PORT = 5189;
const BASE = `http://localhost:${PORT}/`;

const FEATURES_ON = {
  mode: false,
  sim: false,
  live: false,
  reminders: false,
  push: false,
  checkup: false,
  nl_parse: false,
  results: false,
  split: false,
  traffic_google: false,
  groups: false,
  agent: false,
  events: false,
  learning: false,
  discover: true,
  place_search: true,
  places: true,
  navigation: false,
  alerts: false,
};

const SAMPLE_ITINERARY = {
  itinerary_id: "itn_m4_test",
  region: "munnar",
  version: 1,
  days: [
    {
      day: 1,
      date: "2026-12-19",
      visits: [
        {
          poi_id: "munnar_002",
          name: "KDHP Tea Museum",
          category: "museum",
          lat: 10.0889,
          lon: 77.0595,
          arrival: "09:30",
          departure: "10:45",
          stay_minutes: 75,
          travel_minutes: 0,
          travel_km: 0,
          waiting_minutes: 0,
          entry_cost: 150,
          entry_cost_known: true,
          indoor: true,
          outdoor: false,
          mandatory: false,
          locked: false,
          status: "open",
          recommendation_score: 0.8,
          reason: "Tea history",
        },
      ],
      totals: { cost: 150, distance_km: 0, travel_minutes: 0, unknown_cost_visits: 0 },
      route: null,
      breaks: [],
    },
  ],
  totals: { cost: 150, distance_km: 0, travel_minutes: 0, unknown_cost_visits: 0 },
  budget: 5000,
  score: 1.0,
  feasible: true,
  violations: [],
  warnings: [],
  routing: null,
  start: { poi_id: "start", lat: 10.0889, lon: 77.0595 },
};

const SAMPLE_PLACE = {
  place: {
    id: "munnar_002",
    name: "KDHP Tea Museum",
    lat: 10.0889,
    lon: 77.0595,
    names_alt: [],
    address: null,
    category: "museum",
    subcategory: null,
    phone: null,
    website: null,
    opening_hours: null,
    entry_fee: null,
    booking: null,
    rating: null,
    rating_count: null,
    price_level: null,
    status: "OPERATIONAL",
    maps_url: null,
    tags: [],
    safety: null,
    accessibility: null,
    monsoon_risk: null,
    source_ids: {},
    provenance: {},
    conflicts: [],
    match_log: [],
    requires_verification: false,
    verification_reasons: [],
    completeness: 0.4,
    fetched_at: "2026-12-10T08:00:00",
  },
  stale: false,
  enrichment: "done",
  cache: "hit",
  fetched_at: "2026-12-10T08:00:00",
  expires_at: null,
};

function setupRoutes(page, { insightsBody, importHandler, searchHandler }) {
  return page.route("http://localhost:8000/**", (route) => {
    const url = new URL(route.request().url());
    const path = url.pathname;
    if (path === "/api/capabilities") return route.fulfill({ json: { version: 2, features: FEATURES_ON } });
    if (path === "/api/health") return route.fulfill({ json: { status: "ok", itinerary_store: "memory" } });
    if (path === "/api/proposals") return route.fulfill({ json: [] });
    // design-system endpoints the screens read: places budget (Refresh details) and the stop conditions report
    if (path === "/api/places/budget")
      return route.fulfill({ json: { month: "2026-12", days_left: 16, paused: false, reason: null, tiers: [] } });
    if (path === "/api/itineraries/itn_m4_test/conditions")
      return route.fulfill({ json: { generated_at: "2026-12-16T09:00:00", sources: {}, notes: [], days: [], stops: [] } });
    // the weather chip and per-stop weather (design-system branch): one clear day
    if (path === "/api/weather")
      return route.fulfill({ json: { provider: "open-meteo", condition: "clear", hourly: Array.from({ length: 24 }, (_, h) => ({ at: `2026-12-16T${String(h).padStart(2, "0")}:00:00`, condition: "clear", precipitation_mm: 0, temp_c: 20 })) } });
    if (path === "/api/itineraries/itn_m4_test") return route.fulfill({ json: SAMPLE_ITINERARY });
    if (path === "/api/discover") {
      return route.fulfill({
        json: [
          {
            poi: { poi_id: "munnar_012", name: "Eravikulam National Park", category: "nature", lat: 10.1912, lon: 77.0587 },
            poi_id: "munnar_012",
            name: "Eravikulam National Park",
            category: "nature",
            reasons: ["Popular peak viewpoint"],
            badges: [{ kind: "season", text: "Good in Dec", level: "ok" }],
            source: "internet",
            in_trip: false,
            hidden_gem: false,
            day: 1,
          },
        ],
      });
    }
    if (path === "/api/places/search") return searchHandler(route, url);
    if (path === "/api/places/import") return importHandler(route);
    if (path === "/api/places/munnar_002/insights") return route.fulfill({ json: insightsBody });
    if (path === "/api/places/munnar_002") return route.fulfill({ json: SAMPLE_PLACE });
    return route.fulfill({ status: 404, json: { error: { code: "not_found", message: "Not found", details: {} } } });
  });
}

async function seedSavedTrip(context) {
  await context.addInitScript(() => {
    localStorage.setItem(
      "orbis.trips.v1",
      JSON.stringify([{ itinerary_id: "itn_m4_test", title: "Munnar · Dec 19", created_at: "2026-12-10T08:00:00Z", kind: "solo" }]),
    );
    localStorage.setItem("orbis.trips.last", "itn_m4_test");
  });
}

const server = await createServer({ root: APP, server: { port: PORT, strictPort: true }, logLevel: "error" });
await server.listen();
let browser;
try {
  browser = await chromium.launch();
} catch {
  browser = await chromium.launch({ channel: "chrome" });
}
const { check, summary } = makeRunner(browser);

try {
  await check("capability place_search, search UI, confirmation dialog, and provisional import", async (page, context) => {
    await stubTiles(context);
    await seedSavedTrip(context);
    let importCalls = 0;
    await setupRoutes(page, {
      insightsBody: { source: "web", season: [{ month: 12, demand_index: 0.95 }] },
      searchHandler: (route, url) => {
        const q = url.searchParams.get("q") || "";
        if (q.toLowerCase() === "nothing") return route.fulfill({ json: { results: [], source: "google" } });
        return route.fulfill({
          json: {
            results: [
              {
                google_place_id: "ChIJ_tea_garden",
                name: "Kolukkumalai Tea Estate",
                lat: 10.079,
                lon: 77.216,
                rating: 4.7,
                rating_count: 3400,
                types: ["tourist_attraction"],
              },
            ],
            source: "google",
          },
        });
      },
      importHandler: (route) => {
        importCalls += 1;
        return route.fulfill({
          json: {
            poi: {
              poi_key: "gp:ChIJ_tea_garden",
              region: "munnar",
              name: "Kolukkumalai Tea Estate",
              category: "nature",
              latitude: 10.079,
              longitude: 77.216,
              google_place_id: "ChIJ_tea_garden",
              confidence: "provisional",
            },
            confidence: "provisional",
            defaulted: ["opening_hours", "entry_cost"],
          },
        });
      },
    });

    await page.goto(`${BASE}#/map`); // spec 15: "#/" is the Launch page; the map home is #/map
    await tab(page, "more");
    await page.locator('[data-testid="feature-place_search"][data-on="true"]').waitFor();

    await tab(page, "itinerary");
    await page.getByTestId("itinerary").waitFor();
    await page.getByTestId("discover-open").click();
    await page.getByTestId("discover-sheet").waitFor();

    await page.getByTestId("discover-search").fill("nothing");
    await page.getByTestId("place-search-submit").click();
    await page.getByTestId("place-search-empty").waitFor();

    await page.getByTestId("discover-search").fill("Kolukkumalai");
    await page.getByTestId("place-search-submit").click();
    await page.getByTestId("place-search-item").filter({ hasText: "Kolukkumalai Tea Estate" }).waitFor();

    await page.getByTestId("place-import-btn").click();
    await page.getByTestId("import-confirm").waitFor();
    assert.equal(importCalls, 0, "import must wait for explicit user confirmation");

    await page.getByTestId("import-confirm-yes").click();
    await page.getByTestId("import-result").waitFor();
    assert.equal(importCalls, 1, "import called once after confirmation");
    assert.equal(await page.getByTestId("import-confidence").textContent(), "provisional");
    assert.match(await page.getByTestId("import-defaulted").textContent(), /opening_hours, entry_cost/);
  });

  await check("import HTTP 503 shows exact unavailable message without crashing", async (page, context) => {
    await stubTiles(context);
    await seedSavedTrip(context);
    await setupRoutes(page, {
      insightsBody: {},
      searchHandler: (route) =>
        route.fulfill({
          json: {
            results: [
              {
                google_place_id: "ChIJ_unavail",
                name: "Top Station Viewpoint",
                lat: 10.125,
                lon: 77.245,
                rating: null,
                rating_count: null,
                types: ["viewpoint"],
              },
            ],
            source: "local",
          },
        }),
      importHandler: (route) =>
        route.fulfill({
          status: 503,
          json: { error: { code: "unavailable", message: "Place import is not set up on this server.", details: {} } },
        }),
    });

    await page.goto(`${BASE}#/map`); // spec 15: "#/" is the Launch page; the map home is #/map
    await tab(page, "itinerary");
    await page.getByTestId("itinerary").waitFor();
    await page.getByTestId("discover-open").click();
    await page.getByTestId("discover-search").fill("Top Station");
    await page.getByTestId("place-search-submit").click();
    await page.getByTestId("place-import-btn").click();
    await page.getByTestId("import-confirm-yes").click();
    await page.getByTestId("import-error").filter({ hasText: "Place import is not set up on this server." }).waitFor();
  }, { allowFailedLoads: true });

  await check("place card renders full insights and omits missing fields without zero-fill", async (page, context) => {
    await stubTiles(context);
    await seedSavedTrip(context);
    let partial = false;
    await setupRoutes(page, {
      insightsBody: {},
      searchHandler: (route) => route.fulfill({ json: { results: [], source: "local" } }),
      importHandler: (route) => route.fulfill({ status: 503, json: { error: { code: "unavailable", message: "Place import is not set up on this server.", details: {} } } }),
    });
    await page.route("http://localhost:8000/api/places/munnar_002/insights", (route) => {
      if (!partial) {
        return route.fulfill({
          json: {
            rating: 4.6,
            rating_count: 1800,
            source: "google",
            season: [{ month: 12, demand_index: 0.95 }],
            hazard: [{ month: 12, level: "low" }],
            trend: "rising",
            learned_visits: 14,
            peak_hours: [{ weekday: 6, hour: 10, level: "high" }],
          },
        });
      }
      return route.fulfill({
        json: {
          source: "web",
          season: [{ month: 12, demand_index: 0.95 }],
          hazard: [{ month: 12, level: "low" }],
        },
      });
    });

    await page.goto(`${BASE}#/map`); // spec 15: "#/" is the Launch page; the map home is #/map
    await tab(page, "itinerary");
    await page.getByTestId("itinerary").waitFor();
    await page.getByTestId("day-list-1").getByTestId("stop-actions").first().click();
    await page.getByTestId("place-insights").waitFor();
    assert.match(await page.getByTestId("insights-season").textContent(), /95% seasonal demand \(estimated\)/);
    assert.match(await page.getByTestId("insights-hazard").textContent(), /Low rain hazard, typical for Dec/);
    assert.match(await page.getByTestId("insights-trend").textContent(), /rising/);
    assert.match(await page.getByTestId("insights-visits").textContent(), /14 Orbis visits/);
    assert.match(await page.getByTestId("insights-peaks").textContent(), /Sat 10:00 \(high\)/);

    partial = true;
    await page.reload();
    await tab(page, "itinerary");
    await page.getByTestId("itinerary").waitFor();
    await page.getByTestId("day-list-1").getByTestId("stop-actions").first().click();
    await page.getByTestId("place-insights").waitFor();
    assert.equal(await page.getByTestId("insights-visits").count(), 0, "missing learned_visits omitted, not 0");
    assert.equal(await page.getByTestId("insights-trend").count(), 0, "missing trend omitted");
    assert.equal(await page.getByTestId("insights-peaks").count(), 0, "missing peak_hours omitted");
  });

  await check("discover cards render structured badges, hidden gem tag, and error state", async (page, context) => {
    await stubTiles(context);
    await seedSavedTrip(context);
    let failDiscover = false;
    await setupRoutes(page, {
      insightsBody: {},
      searchHandler: (route) => route.fulfill({ json: { results: [], source: "local" } }),
      importHandler: (route) => route.fulfill({ status: 503, json: { error: { code: "unavailable", message: "Place import is not set up on this server.", details: {} } } }),
    });
    await page.route("http://localhost:8000/api/discover**", (route) => {
      if (failDiscover) {
        return route.fulfill({
          status: 500,
          json: { error: { code: "internal", message: "Discover temporarily unavailable.", details: {} } },
        });
      }
      return route.fulfill({
        json: [
          {
            poi: { poi_id: "munnar_012", name: "Eravikulam National Park", category: "wildlife", lat: 10.1912, lon: 77.0587 },
            poi_id: "munnar_012",
            name: "Eravikulam National Park",
            category: "wildlife",
            score: 0.84,
            reasons: ["Good conditions in December", "4.6 on Google from 12,400 reviews"],
            badges: [
              { kind: "season", text: "Good in December", level: "ok" },
              { kind: "hazard", text: "Rain risk in July", level: "warn" },
            ],
            source: "trending",
            in_trip: false,
            hidden_gem: false,
            day: 1,
          },
          {
            poi: { poi_id: "munnar_021", name: "Top Station", category: "viewpoint", lat: 10.125, lon: 77.245 },
            poi_id: "munnar_021",
            name: "Top Station",
            category: "viewpoint",
            score: 0.78,
            reasons: ["4.8 on Google from 900 reviews"],
            badges: [{ kind: "season", text: "Good in December", level: "ok" }],
            source: "internet",
            in_trip: false,
            hidden_gem: true,
            day: 1,
          },
        ],
      });
    });

    await page.goto(`${BASE}#/map`); // spec 15: "#/" is the Launch page; the map home is #/map
    await tab(page, "itinerary");
    await page.getByTestId("itinerary").waitFor();
    await page.getByTestId("discover-open").click();
    await page.getByTestId("discover-sheet").waitFor();

    assert.equal(await page.getByTestId("discover-item").count(), 2);
    assert.equal(await page.getByTestId("hidden-gem").count(), 1);
    await page.getByTestId("discover-sheet").locator(".badge-ok").first().waitFor();
    await page.getByTestId("discover-sheet").locator(".badge-warn").first().waitFor();

    failDiscover = true;
    await page.reload();
    await tab(page, "itinerary");
    await page.getByTestId("itinerary").waitFor();
    await page.getByTestId("discover-error").filter({ hasText: "Discover temporarily unavailable." }).waitFor();
  }, { allowFailedLoads: true });
} finally {
  await browser.close();
  await server.close();
}

const { passed, failed } = summary();
console.log(`\n${passed} passed, ${failed} failed`);
process.exit(failed > 0 ? 1 : 0);
