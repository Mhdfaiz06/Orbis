import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { httpBackend, listPois, planTrip, PlannerError, type EditBackend } from "@shared/api";
import { ConditionsStrip, ProposalBanner } from "./components/Conditions";
import { AddPlace, DiffBar, HistoryDrawer, ToastView } from "./components/EditPanels";
import { MapView, type Ghost } from "./components/MapView";
import { PlanForm } from "./components/PlanForm";
import { SuggestionDrawer } from "./components/SuggestionDrawer";
import { Timeline } from "./components/Timeline";
import { useEditor, type Editor } from "@shared/editor/useEditor";
import { dayVisitMinutes, duration, routingLabel, rupees } from "@shared/format";
import { MOCK_PLAN, MOCK_POIS, MockBackend, mockRequested } from "@shared/mock";
import { groupApi, savedMembership } from "@shared/groups";
import { FitsContext, GroupStart, MembersPanel, fitsByName, type Membership, type TripView } from "./groups/GroupPanel";
import { PipelineView } from "./pipeline/PipelineView";
import { PlacesReview } from "./places/PlacesReview";
import type { ConditionsReport, Itinerary, PlanRequest, PlanResponse, PoiSummary, Proposal, Suggestion } from "@shared/types";

/** Pending proposals can also come from the scheduled monitor (n8n), so they are polled. */
const PROPOSAL_POLL_MS = 10_000;

/** Put the conditions route's per-stop answers on the visits, so the stop cards show them. */
function withConditions(itinerary: Itinerary, report: ConditionsReport | null): Itinerary {
  if (!report) return itinerary;
  const byStop = new Map(report.stops.map((s) => [`${s.day}:${s.poi_id}`, s]));
  return {
    ...itinerary,
    days: itinerary.days.map((d) => ({
      ...d,
      visits: d.visits.map((v) => {
        const found = byStop.get(`${d.day}:${v.poi_id}`);
        if (!found) return v;
        const { poi_id: _id, day: _day, ...conditions } = found;
        return { ...v, conditions: { ...v.conditions, ...conditions } };
      }),
    })),
  };
}

const newestFirst = (ps: Proposal[]) => [...ps].sort((a, b) => (b.created_at ?? "").localeCompare(a.created_at ?? ""));

// Shown while the planner works; the backend gives no progress, so these are
// time-based hints, not measured steps.
const STAGES: [number, string][] = [
  [0, "Finding places"],
  [5, "Ranking places"],
  [14, "Building route"],
  [26, "Still working. Live ranking can take up to a minute."],
];

type View = "plan" | "pipeline" | "places";
type DayTab = number | "all";
type Drawer = "none" | "history" | "add";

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
  // The form is shown (before a plan, or via "Trip settings").
  const [editing, setEditing] = useState(true);
  const [backend, setBackend] = useState<EditBackend | null>(null);
  const [editMode, setEditMode] = useState(false);
  const [drawer, setDrawer] = useState<Drawer>("none");
  const [preview, setPreview] = useState<Itinerary | null>(null);
  const [ghost, setGhost] = useState<Ghost | null>(null);
  const [places, setPlaces] = useState<PoiSummary[] | undefined>(undefined);
  const [report, setReport] = useState<ConditionsReport | null>(null);
  const [reportProblem, setReportProblem] = useState<string | null>(null);
  const [proposals, setProposals] = useState<Proposal[]>([]);
  const [seeing, setSeeing] = useState<string | null>(null);
  const [checking, setChecking] = useState(false);
  const [raining, setRaining] = useState(false);
  const [weatherTick, setWeatherTick] = useState(0);
  // Group trips (F4): ?trip=CODE opens the join form, or the trip when this browser is already a member.
  const [joinCode] = useState(() => {
    try {
      return (new URLSearchParams(window.location.search).get("trip") ?? "").trim().toUpperCase();
    } catch {
      return "";
    }
  });
  const [planMode, setPlanMode] = useState<"solo" | "group">(joinCode ? "group" : "solo");
  const [membership, setMembership] = useState<Membership | null>(() => (joinCode ? savedMembership(joinCode) : null));
  const [tripView, setTripView] = useState<TripView | null>(null);
  const [groupBusy, setGroupBusy] = useState(false);
  const [groupTick, setGroupTick] = useState(0);
  const timer = useRef<number | undefined>(undefined);
  const panel = useRef<HTMLElement>(null);
  const editor = useEditor(backend, plan?.itinerary ?? null);
  const head = editor.itinerary ?? plan?.itinerary ?? null;
  const itinerary = useMemo(() => (head ? withConditions(head, report) : null), [head, report]);
  const proposal = proposals[0] ?? null;
  const seen = proposal && seeing === proposal.id ? proposal : null;
  // A version from the history, or a proposal's plan, replaces the head on screen (read-only).
  const shown = preview ?? seen?.preview_itinerary ?? itinerary;
  const itineraryId = head?.itinerary_id;
  const headVersion = head?.version;

  // Conditions for the head version (section 2.5).
  useEffect(() => {
    if (!backend || !itineraryId) return;
    let live = true;
    backend
      .conditions(itineraryId)
      .then((r) => {
        if (!live) return;
        setReport(r);
        setReportProblem(null);
      })
      .catch(() => {
        if (!live) return;
        setReport(null);
        setReportProblem("Weather and conditions are not available for this plan right now.");
      });
    return () => {
      live = false;
    };
  }, [backend, itineraryId, headVersion, weatherTick]);

  // Pending proposals: on every new version and every 10 s (a cheap local read; the banner must not lag a tick).
  useEffect(() => {
    if (!backend || !itineraryId) return;
    let live = true;
    let poll: number | undefined;
    const load = () =>
      backend
        .proposals(itineraryId)
        .then((ps) => live && setProposals(newestFirst(ps)))
        .catch((e: unknown) => {
          // The backend no longer has this plan (e.g. it restarted with the in-memory store): stop asking, say so once.
          if (live && e instanceof PlannerError && e.kind === "data") {
            window.clearInterval(poll);
            editor.say("This plan is no longer on the server (the backend restarted). Plan the trip again.", "error");
          }
        });
    load();
    poll = window.setInterval(load, PROPOSAL_POLL_MS);
    return () => {
      live = false;
      window.clearInterval(poll);
    };
  }, [backend, itineraryId, headVersion]);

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

  // The group trip: members, satisfaction of the head plan, who it fits. Polled every 10 s (F4: no websockets).
  useEffect(() => {
    if (!membership || mock) return;
    let live = true;
    const load = () =>
      groupApi
        .view(membership.code)
        .then((v) => live && setTripView(v))
        .catch((e: unknown) => {
          if (live && e instanceof PlannerError && e.kind === "data") {
            setMembership(null);
            setTripView(null);
            setError(new PlannerError(`Trip ${membership.code} is not on the server any more (the backend restarted?). Create it again.`, "data"));
          }
        });
    load();
    const poll = window.setInterval(load, PROPOSAL_POLL_MS);
    return () => {
      live = false;
      window.clearInterval(poll);
    };
  }, [membership, mock, groupTick, headVersion]);

  // A new plan or switching between form and result starts at the top
  // (the panel scrolls on laptops, the page on phones).
  useEffect(() => {
    panel.current?.scrollTo({ top: 0 });
    window.scrollTo({ top: 0 });
  }, [plan, editing]);

  // Other verified places for the map in edit mode (loaded once per plan).
  useEffect(() => {
    if (!editMode || !backend || !itinerary || places) return;
    backend
      .regionPois(itinerary.region)
      .then(setPlaces)
      .catch(() => setPlaces([]));
  }, [editMode, backend, itinerary, places]);

  const showGhost = useCallback((s: Suggestion | null) => {
    setGhost(s ? { lat: s.lat, lon: s.lon, name: s.name, day: s.slot.day } : null);
  }, []);

  function showExample() {
    setMock(true);
    setPois(MOCK_POIS);
    setUnreachable(false);
    setError(null);
    showPlan(MOCK_PLAN, null, true);
  }

  function showPlan(response: PlanResponse, used: PlanRequest | null, offline = mock) {
    // A fresh itinerary object, so the editor resets even when the same example is shown again.
    const offlineBackend = offline ? new MockBackend(response.itinerary) : null;
    const fresh = { ...response, itinerary: offlineBackend ? offlineBackend.current() : { ...response.itinerary } };
    setPlan(fresh);
    setRequest(used);
    setBackend(offlineBackend ?? httpBackend);
    setTab(response.itinerary.days.length > 1 ? "all" : 1);
    setFocused(null);
    setEditing(false);
    setEditMode(false);
    setDrawer("none");
    setPreview(null);
    setPlaces(undefined);
    setReport(null);
    setReportProblem(null);
    setProposals([]);
    setSeeing(null);
    setRaining(false);
  }

  async function checkNow() {
    if (!backend || !itineraryId) return;
    setChecking(true);
    try {
      const found = await backend.check(itineraryId);
      if (found) setProposals((ps) => [found, ...ps.filter((p) => p.id !== found.id)]);
      else editor.say("Checked: nothing in the plan needs to change.");
    } catch (e) {
      editor.say(e instanceof PlannerError ? e.message : "The check did not finish.", "error");
    } finally {
      setChecking(false);
      setWeatherTick((t) => t + 1); // the check may have seen new weather: refresh the conditions panel too
    }
  }

  /** The agent: report a stop closed; its proposal joins the banner like the monitor's. */
  async function reportClosure(poiId: string, reason: string) {
    const agent = backend && "reportClosure" in backend ? backend.reportClosure : undefined;
    if (!agent || !itineraryId) return;
    setChecking(true);
    try {
      const result = await agent(itineraryId, poiId, reason);
      const found = result.proposal;
      if (found) setProposals((ps) => [found, ...ps.filter((p) => p.id !== found.id)]);
      else editor.say(result.reason ?? "The agent found nothing to change.", result.status === "rejected" ? "error" : undefined);
    } catch (e) {
      editor.say(e instanceof PlannerError ? e.message : "The agent did not answer.", "error");
    } finally {
      setChecking(false);
      setWeatherTick((t) => t + 1); // the closure shows in the conditions panel
    }
  }

  async function toggleRain() {
    if (!(backend instanceof MockBackend)) return;
    const next = !raining;
    backend.simulateWeather(next ? "rain" : "usual");
    setRaining(next);
    setWeatherTick((t) => t + 1);
    if (next) await checkNow();
  }

  async function acceptProposal(p: Proposal) {
    setSeeing(null);
    const result = await editor.acceptProposal(p.id);
    if (result.ok) {
      setProposals((ps) => ps.filter((x) => x.id !== p.id));
      editor.say(`Applied the change for: ${p.reason}.`);
    }
  }

  async function declineProposal(p: Proposal, quiet = false) {
    if (!backend) return;
    setSeeing(null);
    setProposals((ps) => ps.filter((x) => x.id !== p.id));
    try {
      await backend.declineProposal(p.id);
      if (!quiet) editor.say("Kept the plan as it is. This will not be suggested again.");
    } catch {
      editor.say("Could not save the decline. It may be suggested again.", "error");
    }
  }

  async function submit(next: PlanRequest) {
    if (mock) {
      showPlan(MOCK_PLAN, null, true);
      return;
    }

    setBusy(true);
    setError(null);
    setElapsed(0);
    const started = Date.now();
    timer.current = window.setInterval(() => setElapsed(Math.floor((Date.now() - started) / 1000)), 500);

    try {
      showPlan(await planTrip(next), next, false);
    } catch (e) {
      const failure = e instanceof PlannerError ? e : new PlannerError("Something went wrong in the page.", "server", String(e));
      setError(failure);
      setUnreachable(failure.kind === "network");
    } finally {
      window.clearInterval(timer.current);
      setBusy(false);
    }
  }

  async function planGroup() {
    if (!membership) return;
    setGroupBusy(true);
    setError(null);
    try {
      const response = await groupApi.plan(membership);
      const merged = response.group.merged_preferences;
      showPlan(response, {
        region: response.itinerary.region,
        include_lunch: true,
        preferences: { ...(merged as unknown as PlanRequest["preferences"]) },
      }, false);
      setGroupTick((t) => t + 1);
    } catch (e) {
      setError(e instanceof PlannerError ? e : new PlannerError("Something went wrong in the page.", "server", String(e)));
    } finally {
      setGroupBusy(false);
    }
  }

  async function loadGroupHead(id: string) {
    try {
      const it = await httpBackend.itinerary(id);
      if (plan) showPlan({ ...plan, itinerary: it }, request, false);
    } catch {
      editor.say("Could not load the group's plan.", "error");
    }
  }

  async function previewVersion(version: number | null) {
    if (version === null || !backend || !itinerary) {
      setPreview(null);
      return;
    }
    try {
      setPreview(await backend.itinerary(itinerary.itinerary_id, version));
    } catch {
      editor.say("Could not load that version.", "error");
    }
  }

  async function addFromMap(poi: PoiSummary, day: number) {
    const result = await editor.commit({ op: "insert_stop", day, poi_id: poi.poi_id, position: "best" });
    if (result.ok) editor.say(`Added ${poi.name} to day ${day}.`);
    else editor.say(`${poi.name} was not added. ${result.message}`, "error");
  }

  const days = useMemo(() => {
    if (!shown) return [];
    return tab === "all" ? shown.days : shown.days.filter((d) => d.day === tab);
  }, [shown, tab]);

  // Clicking a marker of another day switches to that day's tab.
  function focusFromMap(poiId: string) {
    if (shown && tab !== "all") {
      const owner = shown.days.find((d) => d.visits.some((v) => v.poi_id === poiId));
      if (owner && owner.day !== tab) setTab(owner.day);
    }
    setFocused(poiId);
  }

  const stage = [...STAGES].reverse().find(([at]) => elapsed >= at)?.[1] ?? STAGES[0][1];
  const dayStart = request?.preferences.daily_start_time ?? "09:00";
  const dayEnd = request?.preferences.daily_end_time ?? "18:00";
  const live = !preview && !seen;
  const groupTrip = Boolean(membership && itinerary?.trip_code && itinerary.trip_code === membership.code);
  const newGroupPlan = groupTrip && tripView?.head_itinerary_id && tripView.head_itinerary_id !== itinerary?.itinerary_id;
  const groupChanged = groupTrip && !newGroupPlan && tripView?.head_version != null && head != null && tripView.head_version > head.version;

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
          <button type="button" className={view === "places" ? "nav on" : "nav"} aria-current={view === "places"} onClick={() => setView("places")}>
            Places
          </button>
        </nav>
        {mock && <span className="mode">Example data</span>}
      </header>

      {view === "places" ? (
        <PlacesReview example={mock} />
      ) : view === "pipeline" ? (
        <PipelineView example={mock} />
      ) : (
        <FitsContext.Provider value={groupTrip ? fitsByName(tripView) : null}>
        <main className={plan && !editing ? "workspace has-plan" : "workspace"}>
          <section ref={panel} className="panel" aria-label="Trip">
            {mock && (
              <p className="banner">
                Showing the saved example plan from <code>docs/examples</code>. The backend is not used; edits are simulated in the page.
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

            {editing || !plan || !shown || !itinerary ? (
              <>
                <div className="panel-head">
                  <h1>{planMode === "group" ? "Plan with friends" : "Plan a trip"}</h1>
                  {plan && (
                    <button type="button" className="secondary" onClick={() => setEditing(false)}>
                      Back to plan
                    </button>
                  )}
                </div>
                {!mock && (
                  <div className="segmented plan-mode" role="radiogroup" aria-label="Who is going">
                    <button type="button" role="radio" aria-checked={planMode === "solo"} className={planMode === "solo" ? "toggle on" : "toggle"} onClick={() => setPlanMode("solo")}>
                      Just me
                    </button>
                    <button type="button" role="radio" aria-checked={planMode === "group"} className={planMode === "group" ? "toggle on" : "toggle"} onClick={() => setPlanMode("group")}>
                      With friends
                    </button>
                  </div>
                )}
                {planMode === "solo" || mock ? (
                  <PlanForm pois={pois} busy={busy} onSubmit={submit} />
                ) : membership ? (
                  <MembersPanel
                    membership={membership}
                    view={tripView}
                    pois={pois}
                    planning={groupBusy}
                    onPlan={planGroup}
                    onSaved={() => setGroupTick((t) => t + 1)}
                    onLeave={() => {
                      setMembership(null);
                      setTripView(null);
                    }}
                  />
                ) : (
                  <GroupStart pois={pois} joinCode={joinCode} onMember={setMembership} />
                )}
                {groupBusy && (
                  <p className="loading" role="status" aria-live="polite">
                    <span className="dot" aria-hidden="true" />
                    Merging everyone's preferences and planning
                  </p>
                )}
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
                  <h1>{shown.days.length}-day trip, Munnar</h1>
                  <button type="button" className="secondary" onClick={() => setEditing(true)}>
                    Trip settings
                  </button>
                </div>

                {groupTrip && membership && (
                  <>
                    {newGroupPlan && tripView?.head_itinerary_id && (
                      <div className="banner warn" role="status">
                        <p>Someone in the group made a new plan.</p>
                        <button type="button" className="secondary" onClick={() => loadGroupHead(tripView.head_itinerary_id as string)}>
                          Load it
                        </button>
                      </div>
                    )}
                    {groupChanged && !editor.conflict && (
                      <div className="banner warn" role="status">
                        <p>Someone in the group changed the plan (now v{tripView?.head_version}).</p>
                        <button type="button" className="secondary" onClick={() => editor.refresh()}>
                          Refresh
                        </button>
                      </div>
                    )}
                    <MembersPanel membership={membership} view={tripView} pois={pois} planning={groupBusy} onPlan={planGroup} onSaved={() => setGroupTick((t) => t + 1)} />
                  </>
                )}

                {editor.conflict && (
                  <div className="banner warn" role="alert">
                    <p>Someone changed this plan. Refresh to load the latest version.</p>
                    <button type="button" className="secondary" onClick={() => editor.refresh()}>
                      Refresh
                    </button>
                  </div>
                )}

                {proposal && !preview && (
                  <ProposalBanner
                    proposal={proposal}
                    itinerary={itinerary}
                    seeing={seen !== null}
                    busy={editor.busy || checking}
                    onSee={() => {
                      setSeeing(seen ? null : proposal.id);
                      setDrawer("none");
                    }}
                    onAccept={() => acceptProposal(proposal)}
                    onDecline={() => declineProposal(proposal)}
                    onCheckAgain={async () => {
                      setProposals((ps) => ps.filter((x) => x.id !== proposal.id));
                      await checkNow();
                    }}
                  />
                )}

                <EditBar
                  editMode={editMode}
                  drawer={drawer}
                  editor={editor}
                  canUndo={itinerary.parent_version != null}
                  onToggle={() => {
                    setEditMode(!editMode);
                    setDrawer("none");
                    setPreview(null);
                  }}
                  onDrawer={(next) => {
                    setDrawer(drawer === next ? "none" : next);
                    setPreview(null);
                  }}
                />

                {preview && (
                  <div className="banner" role="status">
                    Viewing v{preview.version}. This is read-only.{" "}
                    <button type="button" className="link" onClick={() => setPreview(null)}>
                      Back to current
                    </button>
                  </div>
                )}

                {editMode && drawer === "history" && backend && (
                  <HistoryDrawer
                    backend={backend}
                    itinerary={itinerary}
                    editor={editor}
                    previewing={preview?.version ?? null}
                    onPreview={previewVersion}
                    onClose={() => {
                      setDrawer("none");
                      setPreview(null);
                    }}
                    simulate={
                      backend instanceof MockBackend
                        ? () => {
                            backend.simulateRemoteEdit();
                            editor.checkConflict();
                          }
                        : undefined
                    }
                  />
                )}
                {editMode && drawer === "add" && backend && (
                  <AddPlace backend={backend} itinerary={itinerary} editor={editor} onClose={() => setDrawer("none")} />
                )}
                {live && editor.diff && <DiffBar diff={editor.diff} itinerary={itinerary} editor={editor} />}
                {live && editMode && editor.drawer && <SuggestionDrawer drawer={editor.drawer} editor={editor} onGhost={showGhost} />}

                <div className="tabs" role="tablist" aria-label="Days">
                  {shown.days.map((d) => (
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
                  {shown.days.length > 1 && (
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
                <ConditionsStrip
                  report={report}
                  days={days}
                  problem={reportProblem}
                  checking={checking}
                  onCheck={checkNow}
                  simulate={backend instanceof MockBackend ? { raining, toggle: toggleRain } : undefined}
                  closure={
                    backend && "reportClosure" in backend && live
                      ? {
                          stops: days.flatMap((d) => d.visits.map((v) => ({ poi_id: v.poi_id, name: v.name }))),
                          onReport: reportClosure,
                        }
                      : undefined
                  }
                />
                <Timeline
                  itinerary={shown}
                  days={days}
                  dayStart={dayStart}
                  dayEnd={dayEnd}
                  focused={focused}
                  onFocus={setFocused}
                  editMode={editMode && live}
                  editor={editMode && live ? editor : null}
                  recommended={plan.recommended}
                />
                <TripSummary plan={plan} itinerary={shown} />
              </>
            )}
          </section>
          <section className="map-pane" aria-label="Map">
            {plan && shown ? (
              <MapView
                itinerary={shown}
                days={days}
                focused={focused}
                onFocus={focusFromMap}
                previous={preview || seen ? itinerary : (editor.diff?.before ?? null)}
                ghost={editMode && live ? ghost : null}
                places={editMode && live ? places : undefined}
                onAddToDay={addFromMap}
              />
            ) : (
              <div className="map-empty">
                <p>The route appears here after you plan a trip.</p>
              </div>
            )}
          </section>
        </main>
        </FitsContext.Provider>
      )}
      {editor.toast && <ToastView key={editor.toast.id} toast={editor.toast} onUndo={() => editor.undo()} onClose={editor.dismissToast} />}
    </div>
  );
}

function EditBar({
  editMode,
  drawer,
  editor,
  canUndo,
  onToggle,
  onDrawer,
}: {
  editMode: boolean;
  drawer: Drawer;
  editor: Editor;
  canUndo: boolean;
  onToggle: () => void;
  onDrawer: (d: Exclude<Drawer, "none">) => void;
}) {
  return (
    <div className="edit-bar" role="toolbar" aria-label="Editing">
      <button type="button" className={editMode ? "toggle on" : "toggle"} aria-pressed={editMode} onClick={onToggle}>
        Edit stops
      </button>
      {editMode && (
        <>
          <button type="button" className="secondary" disabled={editor.busy || !canUndo} onClick={() => editor.undo()}>
            Undo
          </button>
          <button type="button" className="secondary" disabled={editor.busy || !editor.canRedo} onClick={() => editor.redo()}>
            Redo
          </button>
          <button type="button" className={drawer === "history" ? "secondary on" : "secondary"} aria-expanded={drawer === "history"} onClick={() => onDrawer("history")}>
            History
          </button>
          <button type="button" className={drawer === "add" ? "secondary on" : "secondary"} aria-expanded={drawer === "add"} onClick={() => onDrawer("add")}>
            Add place
          </button>
          {editor.busy && (
            <span className="small muted" role="status">
              Saving
            </span>
          )}
        </>
      )}
    </div>
  );
}

function TripSummary({ plan, itinerary: it }: { plan: PlanResponse; itinerary: Itinerary }) {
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
        <span>Version: v{it.version}</span>
        <span>Routing: {routingLabel(it.routing?.source)}</span>
        <span>Ranking: {rankingLabel(plan.recommender_mode)}</span>
        <span>Cached ranking: {plan.cache_hit ? "yes" : "no"}</span>
      </p>
    </footer>
  );
}
