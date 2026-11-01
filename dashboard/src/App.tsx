import { useEffect, useMemo, useRef, useState } from "react";

import { listPois, planTrip, PlannerError } from "./api";
import { MapView } from "./components/MapView";
import { PlanForm } from "./components/PlanForm";
import { Timeline } from "./components/Timeline";
import { dayVisitMinutes, duration, routingLabel, rupees } from "./format";
import { MOCK_PLAN, MOCK_POIS, mockRequested } from "./mock";
import type { PlanRequest, PlanResponse, PoiSummary } from "./types";

// Shown while the planner works; the backend gives no progress, so these are
// time-based hints, not measured steps.
const STAGES: [number, string][] = [
  [0, "Finding places"],
  [5, "Ranking places"],
  [14, "Building route"],
  [26, "Still working. Live ranking can take up to a minute."],
];

type View = "plan" | "pipeline";
type DayTab = number | "all";

function rankingLabel(mode: PlanResponse["recommender_mode"]): string {
  return mode === "live" ? "Live" : mode === "canned_fallback" ? "Canned fallback" : "Canned";
}

export default function App() {
  const [view, setView] = useState<View>("plan");
  const [mock, setMock] = useState(mockRequested());
  const [pois, setPois] = useState<PoiSummary[]>(mock ? MOCK_POIS : []);
  const [unreachable, setUnreachable] = useState(false);
  const [busy, setBusy] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  const [error, setError] = useState<PlannerError | null>(null);
  const [plan, setPlan] = useState<PlanResponse | null>(null);
  const [request, setRequest] = useState<PlanRequest | null>(null);
  const [tab, setTab] = useState<DayTab>("all");
  const [focused, setFocused] = useState<string | null>(null);
  const [editing, setEditing] = useState(true);
  const timer = useRef<number | undefined>(undefined);
  const panel = useRef<HTMLElement>(null);

  useEffect(() => {
    if (mock) return;

    listPois("munnar")
      .then((rows) => {
        setPois(rows);
        setUnreachable(false);
      })
      .catch((e: unknown) => {
        if (e instanceof PlannerError && e.kind === "network") setUnreachable(true);
      });
  }, [mock]);

  useEffect(() => () => window.clearInterval(timer.current), []);

  // A new plan or switching between form and result starts at the top
  // (the panel scrolls on laptops, the page on phones).
  useEffect(() => {
    panel.current?.scrollTo({ top: 0 });
    window.scrollTo({ top: 0 });
  }, [plan, editing]);

  function showExample() {
    setMock(true);
    setPois(MOCK_POIS);
    setUnreachable(false);
    setError(null);
    showPlan(MOCK_PLAN, null);
  }

  function showPlan(response: PlanResponse, used: PlanRequest | null) {
    setPlan(response);
    setRequest(used);
    setTab(response.itinerary.days.length > 1 ? "all" : 1);
    setFocused(null);
    setEditing(false);
  }

  async function submit(next: PlanRequest) {
    if (mock) {
      showPlan(MOCK_PLAN, null);
      return;
    }

    setBusy(true);
    setError(null);
    setElapsed(0);
    const started = Date.now();
    timer.current = window.setInterval(() => setElapsed(Math.floor((Date.now() - started) / 1000)), 500);

    try {
      showPlan(await planTrip(next), next);
    } catch (e) {
      const failure = e instanceof PlannerError ? e : new PlannerError("Something went wrong in the page.", "server", String(e));
      setError(failure);
      setUnreachable(failure.kind === "network");
    } finally {
      window.clearInterval(timer.current);
      setBusy(false);
    }
  }

  const days = useMemo(() => {
    if (!plan) return [];
    return tab === "all" ? plan.itinerary.days : plan.itinerary.days.filter((d) => d.day === tab);
  }, [plan, tab]);

  // Clicking a marker of another day switches to that day's tab.
  function focusFromMap(poiId: string) {
    if (plan && tab !== "all") {
      const owner = plan.itinerary.days.find((d) => d.visits.some((v) => v.poi_id === poiId));
      if (owner && owner.day !== tab) setTab(owner.day);
    }
    setFocused(poiId);
  }

  const stage = [...STAGES].reverse().find(([at]) => elapsed >= at)?.[1] ?? STAGES[0][1];
  const dayStart = request?.preferences.daily_start_time ?? "09:00";
  const dayEnd = request?.preferences.daily_end_time ?? "18:00";

  return (
    <div className="app">
      <header className="topbar">
        <span className="brand">Orbis</span>
        <nav aria-label="Sections">
          <button type="button" className={view === "plan" ? "nav on" : "nav"} aria-current={view === "plan"} onClick={() => setView("plan")}>
            Plan a trip
          </button>
          <button type="button" className={view === "pipeline" ? "nav on" : "nav"} aria-current={view === "pipeline"} onClick={() => setView("pipeline")}>
            Pipeline
          </button>
        </nav>
        {mock && <span className="mode">Example data</span>}
      </header>

      {view === "pipeline" ? (
        <main className="empty-view">
          <p>The pipeline view is not built yet.</p>
        </main>
      ) : (
        <main className={plan && !editing ? "workspace has-plan" : "workspace"}>
          <section ref={panel} className="panel" aria-label="Trip">
            {mock && (
              <p className="banner">
                Showing the saved example plan from <code>docs/examples</code>. The backend is not used.
              </p>
            )}
            {unreachable && !mock && (
              <div className="banner warn" role="status">
                <p>Could not reach the planner. Check that the backend is running.</p>
                <button type="button" className="secondary" onClick={showExample}>
                  Show example plan
                </button>
              </div>
            )}

            {editing || !plan ? (
              <>
                <div className="panel-head">
                  <h1>Plan a trip</h1>
                  {plan && (
                    <button type="button" className="secondary" onClick={() => setEditing(false)}>
                      Back to plan
                    </button>
                  )}
                </div>
                <PlanForm pois={pois} busy={busy} onSubmit={submit} />
                {busy && (
                  <p className="loading" role="status" aria-live="polite">
                    <span className="dot" aria-hidden="true" />
                    {stage} <span className="num muted">{elapsed} s</span>
                  </p>
                )}
                {error && (
                  <div className="error" role="alert">
                    <p>{error.message}</p>
                    {error.detail && <p className="detail">{error.detail}</p>}
                    {error.kind === "network" && (
                      <button type="button" className="secondary" onClick={showExample}>
                        Show example plan
                      </button>
                    )}
                  </div>
                )}
              </>
            ) : (
              <>
                <div className="panel-head">
                  <h1>
                    {plan.itinerary.days.length}-day trip, Munnar
                  </h1>
                  <button type="button" className="secondary" onClick={() => setEditing(true)}>
                    Edit trip
                  </button>
                </div>
                <div className="tabs" role="tablist" aria-label="Days">
                  {plan.itinerary.days.map((d) => (
                    <button
                      key={d.day}
                      type="button"
                      role="tab"
                      aria-selected={tab === d.day}
                      className={tab === d.day ? "tab on" : "tab"}
                      onClick={() => {
                        setTab(d.day);
                        setFocused(null);
                      }}
                    >
                      Day {d.day}
                    </button>
                  ))}
                  {plan.itinerary.days.length > 1 && (
                    <button
                      type="button"
                      role="tab"
                      aria-selected={tab === "all"}
                      className={tab === "all" ? "tab on" : "tab"}
                      onClick={() => {
                        setTab("all");
                        setFocused(null);
                      }}
                    >
                      All days
                    </button>
                  )}
                </div>
                <Timeline days={days} dayStart={dayStart} dayEnd={dayEnd} focused={focused} onFocus={setFocused} />
                <TripSummary plan={plan} />
              </>
            )}
          </section>
          <section className="map-pane" aria-label="Map">
            {plan ? (
              <MapView itinerary={plan.itinerary} days={days} focused={focused} onFocus={focusFromMap} />
            ) : (
              <div className="map-empty">
                <p>The route appears here after you plan a trip.</p>
              </div>
            )}
          </section>
        </main>
      )}
    </div>
  );
}

function TripSummary({ plan }: { plan: PlanResponse }) {
  const it = plan.itinerary;
  const visits = it.days.reduce((n, d) => n + d.visits.length, 0);
  const visitMinutes = it.days.reduce((n, d) => n + dayVisitMinutes(d), 0);

  return (
    <footer className="trip">
      <dl className="trip-totals">
        <div>
          <dt>Places</dt>
          <dd className="num">{visits}</dd>
        </div>
        <div>
          <dt>Visit time</dt>
          <dd className="num">{duration(visitMinutes)}</dd>
        </div>
        <div>
          <dt>Travel time</dt>
          <dd className="num">{duration(it.totals.travel_minutes)}</dd>
        </div>
        <div>
          <dt>Known cost</dt>
          <dd className="num">
            {rupees(it.totals.cost)} of {rupees(it.budget)}
          </dd>
        </div>
      </dl>
      {it.totals.unknown_cost_visits > 0 && (
        <p className="muted small">
          Entry fees are not known for {it.totals.unknown_cost_visits} of {visits} places, so the cost covers known fees only.
        </p>
      )}
      <p className={it.feasible ? "status ok" : "status bad"}>
        {it.feasible ? "All checks passed: opening hours, day times, budget." : "Some checks failed."}
      </p>
      {!it.feasible && (
        <ul className="violations">
          {it.violations.map((v) => (
            <li key={v}>{v}</li>
          ))}
        </ul>
      )}
      {it.warnings.length > 0 && (
        <ul className="warnings">
          {it.warnings.map((w) => (
            <li key={w}>{w}</li>
          ))}
        </ul>
      )}
      <p className="labels">
        <span>Routing: {routingLabel(it.routing?.source)}</span>
        <span>Ranking: {rankingLabel(plan.recommender_mode)}</span>
        <span>Cached ranking: {plan.cache_hit ? "yes" : "no"}</span>
      </p>
    </footer>
  );
}
