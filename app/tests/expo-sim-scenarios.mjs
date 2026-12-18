// Spec 18 E6: the simulator scenarios (rain at noon, landslide closure, traffic jam, lingerer delay) on a plan made
// with a spec 16 profile (what the wizard sends) and, for comparison, on a plan without one. Starts its own simulator
// (8117) and backend (8017, Simulation mode, monitor loop off; "Check now" per scenario). Node + fetch, no browser.
import assert from "node:assert/strict";
import { startBackend, startSimulator } from "./helpers.mjs";

const PORT = 8017;
const SIM_PORT = 8117;
const SCENARIOS = ["rain_at_noon", "landslide_closure", "traffic_jam", "lingerer_delay", "rain_over_the_plan"];

const sim = await startSimulator(SIM_PORT, { SIM_BACKEND_URL: `http://localhost:${PORT}` });
if (!sim.base) {
  console.log(`SKIP  ${sim.reason}`);
  process.exit(0);
}
const backend = await startBackend(PORT, { RUNTIME_MODE: "sim", SIM_URL: sim.base, SIM_PUBLIC_URL: sim.base, SIM_TIMEOUT_S: "3", MONITOR_AUTORUN: "false", MONITOR_TOKEN: "expo-sim-token" });
if (!backend.base) {
  sim.stop();
  console.log(`SKIP  ${backend.reason}`);
  process.exit(0);
}

const json = (body) => ({ method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body ?? {}) });
const api = async (path, init) => {
  const r = await fetch(`${backend.base}${path}`, init);
  const text = await r.text();
  if (!r.ok) throw new Error(`${path}: ${r.status} ${text.slice(0, 300)}`);
  return text ? JSON.parse(text) : null;
};
const simApi = async (path, init) => (await fetch(`${sim.base}${path}`, init)).json();

function body(date, withProfile) {
  const prefs = {
    destination: "Munnar", start_date: date, number_of_days: 1, budget: 15000, currency: "INR", daily_start_time: "09:00", daily_end_time: "18:00",
    travel_mode: "driving", interests: ["nature", "viewpoint"], preferred_categories: [], must_visit: ["Top Station"], group_size: 4,
    accessibility_required: false, weather_condition: "clear",
  };
  if (!withProfile) return { region: "munnar", include_lunch: true, preferences: prefs };
  return {
    region: "munnar", include_lunch: true, preferences: prefs,
    profile: {
      members: { adults: 2, elders: 1, children: 1, infants: 0 }, group_type: "family", districts: ["idukki"],
      day_windows: [{ date, windows: [{ start: "09:00", end: "18:00" }] }],
      interests: [{ key: "nature", weight: 60 }, { key: "viewpoints", weight: 40 }], pace: "moderate", crowd_policy: "quiet_times", needs: { step_free: false },
    },
  };
}

const results = [];
let failed = 0;
try {
  for (const withProfile of process.env.OLD_FIRST === "0" ? [true, false] : [false, true]) {
    for (const name of SCENARIOS) {
      await simApi("/sim/control/reset", json({})); // weather, traffic, closures, travellers and events from the last run
      // the sim day starts at 07:00 so the plan has the whole day (hard rule 0 uses the simulator clock here)
      const clock = await simApi("/sim/clock");
      const day = String(clock.now ?? clock.clock?.now ?? "").slice(0, 10);
      await simApi("/sim/control/clock", json({ now: `${day}T07:00:00`, paused: true }));
      const plan = await api("/api/plan", json(body(day, withProfile)));
      const it = plan.itinerary;
      const stops = it.days[0].visits.map((v) => v.name);
      if (name === "rain_over_the_plan") {
        // rain over the plan's own stops (as flow-sim does): from the first stop's hour, four hours
        const h = Number(it.days[0].visits[0].arrival.slice(0, 2));
        await simApi("/sim/control/weather", json({ date: day, from: `${String(h).padStart(2, "0")}:00`, to: `${String(Math.min(23, h + 4)).padStart(2, "0")}:00`, condition: "rain" }));
      } else {
        await simApi(`/sim/control/scenario/${name}`, json({ itinerary_id: it.itinerary_id }));
      }
      await simApi("/sim/control/clock", json({ paused: true }));
      // let the scenario's clock and the traveller run a little, then ask the monitor
      await new Promise((r) => setTimeout(r, 1500));
      let proposal = null;
      let error = null;
      try {
        proposal = (await api(`/api/itineraries/${it.itinerary_id}/check`, json({}))).proposal ?? null;
      } catch (e) {
        error = String(e.message ?? e);
      }
      const t = (hhmm) => Number(hhmm.slice(0, 2)) * 60 + Number(hhmm.slice(3, 5));
      const wetStops = it.days[0].visits.filter((v) => v.outdoor && t(v.arrival) < 15 * 60 && t(v.departure) > 12 * 60).length;
      const row = { profile: withProfile, scenario: name, stops: stops.length, wet_stops: wetStops, has_reasons: it.days[0].visits.every((v) => (v.reasons ?? []).length > 0), proposal: proposal ? proposal.summary ?? proposal.title ?? "yes" : null, error };
      results.push(row);
      console.log(`${proposal ? "PROPOSAL" : error ? "ERROR   " : "none    "} ${withProfile ? "profile" : "old    "} ${name}: ${row.proposal ?? error ?? "no proposal"} (${stops.length} stops)`);
    }
  }
  // E6: the monitor treats a profile plan like any other plan. Rain at noon proposes exactly when an outdoor stop
  // meets the 12:00-15:00 rain; each other scenario does the same on both kinds of plan; nothing errors; every stop
  // of a profile plan has its reasons.
  for (const name of SCENARIOS) {
    const old = results.find((r) => !r.profile && r.scenario === name);
    const neu = results.find((r) => r.profile && r.scenario === name);
    try {
      assert.ok(!neu.error && !old.error, `${name}: ${neu.error ?? old.error}`);
      assert.ok(neu.has_reasons, `${name}: the profile plan explains every stop`);
      if (name === "rain_over_the_plan") {
        assert.ok(neu.proposal && old.proposal, `${name}: rain over the stops proposes on both plans (profile: ${!!neu.proposal}, old: ${!!old.proposal})`);
      } else if (name === "rain_at_noon") {
        // one wet stop can be "not worth it" under the monitor's net-benefit threshold (monitor/decision.py), for any
        // plan; with no wet stop there is nothing to propose
        for (const r of [old, neu]) if (r.wet_stops === 0) assert.ok(!r.proposal, `${name}: a proposal with no stop in the rain`);
        for (const r of [old, neu]) if (r.wet_stops >= 2) assert.ok(r.proposal, `${name}: ${r.wet_stops} stops in the rain and no proposal`);
      } else {
        assert.equal(!!neu.proposal, !!old.proposal, `${name}: proposes on one kind of plan only`);
      }
      console.log(`PASS  ${name}`);
    } catch (e) {
      failed += 1;
      console.log(`FAIL  ${e.message}`);
    }
  }
} finally {
  backend.stop();
  sim.stop();
}
console.log(JSON.stringify(results));
process.exit(failed ? 1 : 0);
