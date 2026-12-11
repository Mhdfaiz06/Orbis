// 5.3 Trip: next stop with Navigate, live position (when the server tracks it), conditions, suggested changes
// (Apply / Decline), "I’m running late", check-up, notifications and the simulator drawer. Every part is gated by
// capabilities, so an old backend shows only the v1 parts (next stop by the clock, conditions, proposals, delay).
import { ChangesApplied } from "./ChangesApplied";
import { Facts } from "../../ui/Facts";
import { useHome } from "../../home/HomeContext";
import { useCallback, useEffect, useRef, useState } from "react";
import { PlannerError } from "@shared/api";
import { changeLine } from "@shared/editor/diff";
import { duration, longDate, rupees } from "@shared/format";
import { ApiError, navigateUrl } from "@shared/runtimeApi";
import { virtualNow } from "@shared/simulatorApi";
import type { AppNotification, CheckupItem, ConditionsReport, FeatureName, Itinerary, LiveState, Proposal } from "@shared/types";
import { geolocationSupported, watchLocation } from "../../pwa/geolocation";
import { useWakeLock, wakeLockSupported } from "../../pwa/wakeLock";
import { whereAmI } from "../../pwa/whereAmI";
import { runtime } from "../../services";
import EmptyState from "../../shell/EmptyState";
import { hrefFor } from "../../shell/routes";
import { usePoll } from "../../shell/usePoll";
import { useModeContext } from "../../state/ModeContext";
import { useTrip } from "../../state/TripContext";
import { ErrorLine, Spinner } from "../../ui/Feedback";
import { Skeleton } from "../../ui/Brand";
import { Sheet } from "../../ui/Sheet";
import SimulatorDrawer from "./SimulatorDrawer";
import {
  LIVE_POLL_MS,
  NOTIFICATION_POLL_MS,
  PROPOSAL_POLL_MS,
  STATUS_TEXT,
  behindText,
  deviceClock,
  findVisit,
  modeGaps,
  nextStopByClock,
  replanOffer,
  proposalLabel,
  splitClock,
} from "./tripLogic";

/** A server that lacks a v2 address or field is logged once per page load, and the card that needs it stays hidden
 * for the rest of the page load (keys below are also read by Checkup and Notifications). */
const warned = new Set<string>();
function warnOnce(key: string, text: string) {
  if (warned.has(key)) return;
  warned.add(key);
  console.warn(text);
}

/** 404 from an address the capabilities said exists: the server has the feature only in part. */
const missingAddress = (e: unknown) => e instanceof ApiError && e.status === 404;

const message = (e: unknown, fallback: string) => (e instanceof PlannerError || e instanceof ApiError ? e.message : fallback);

export default function TripScreen({ features }: { features: Record<FeatureName, boolean> }) {
  const trip = useTrip();
  const itinerary = trip.editor.itinerary;

  if (trip.status === "loading") return <Skeleton label="Opening your trip…" cards={3} lines={0} />;
  if (!itinerary || trip.status !== "ready") {
    return (
      <>
        <h1 className="screen-title">Trip</h1>
        <EmptyState art="trip" title="No trip yet." body="Plan one to get started. Your next stop and live updates show here." action={{ label: "Plan a trip", href: hrefFor("plan") }} />
      </>
    );
  }
  return <TripView itinerary={itinerary} features={features} />;
}

function TripView({ itinerary, features }: { itinerary: Itinerary; features: Record<FeatureName, boolean> }) {
  const { editor, backend } = useTrip();
  const id = itinerary.itinerary_id;
  const modeCtx = useModeContext();
  const mode = features.mode ? modeCtx.state : null;
  const [live, setLive] = useState<LiveState | null>(null);
  const [liveError, setLiveError] = useState<string | null>(null);
  const [tick, setTick] = useState(0); // bumped by the simulator so every part refreshes at once
  const [, setSecond] = useState(0);

  useEffect(() => {
    if (!mode) return;
    const gaps = modeGaps(mode);
    if (gaps.length) {
      const fallback = gaps.includes("clock") ? "; using the device clock" : "";
      warnOnce(`mode:${gaps.join(",")}`, `GET /api/mode lacks ${gaps.join(", ")} (API_V2 section 3)${fallback}.`);
    }
  }, [mode]);

  // The simulated clock runs between reads of the simulator: redraw it every second while it is running.
  const running = !!modeCtx.simClock && !modeCtx.simClock.clock.paused;
  useEffect(() => {
    if (!running) return;
    const timer = window.setInterval(() => setSecond((n) => n + 1), 1000);
    return () => window.clearInterval(timer);
  }, [running]);

  usePoll(
    async () => {
      try {
        setLive(await runtime.getLive(id));
        setLiveError(null);
      } catch (e) {
        setLiveError(message(e, "Live position is not available."));
      }
    },
    LIVE_POLL_MS,
    features.live,
    `${id}:${tick}:${itinerary.version}`,
  );

  const home = useHome();
  const simulating = features.mode && mode?.mode === "sim" && !!modeCtx.simulator;
  const sim = mode?.mode === "sim" ? modeCtx.simClock : null;
  const simNow = sim ? virtualNow(sim.clock, sim.syncedAt, Date.now()) : null;
  const clock = simNow ? splitClock(simNow) : mode ? splitClock(mode.clock) : deviceClock();

  return (
    <div className="trip-screen" data-testid="trip-screen">
      {/* in the map home the dock says Navigate and the sheet's header names the day */}
      <h1 className={home ? "sr-only" : "screen-title"}>Trip</h1>
      {mode?.mode === "sim" && (
        <div className="sim-strip" data-testid="sim-time">
        <Facts
          items={[
            <>Simulated time: <strong className="tabular">{simTimeText(simNow ?? mode.clock)}</strong></>,
            sim && <span className="tabular">{sim.clock.paused ? "paused" : `${sim.clock.speed}x`}</span>,
            <span className="sim-strip-source">Position: Simulated traveller</span>,
          ]}
        />
        </div>
      )}
      <NextStopCard itinerary={itinerary} live={features.live ? live : null} clock={clock} liveError={liveError} />
      <ReplanFromHere itinerary={itinerary} clock={clock} minutesBehind={features.live ? live?.minutes_behind ?? 0 : 0} />
      {features.live && mode?.gps !== "simulator" && <ShareLocation itineraryId={id} onState={setLive} />}
      <ProposalsSection itinerary={itinerary} refreshKey={tick} />
      {backend.reportDelay && (
        <RunningLate
          itinerary={itinerary}
          day={live?.day ?? nextStopByClock(itinerary, clock.date, clock.time).day}
          time={clock.time}
          onReported={() => setTick((t) => t + 1)}
        />
      )}
      {features.checkup && <Checkup itineraryId={id} refreshKey={`${tick}:${itinerary.version}`} />}
      {features.reminders && <Notifications itineraryId={id} refreshKey={tick} />}
      <ConditionsCard itinerary={itinerary} refreshKey={`${tick}:${itinerary.version}`} />
      {simulating && modeCtx.simulator && (
        <SimulatorDrawer itinerary={itinerary} simulator={modeCtx.simulator} onClock={modeCtx.setSimClock} onStep={() => setTick((t) => t + 1)} />
      )}
      {editor.busy && <span className="sr-only">Working…</span>}
    </div>
  );
}

/** "Replan from here" (hard rule 0): rebuild the rest of today from now and the traveller's position; done stops stay
 * done. Offered on every trip day with planned stops left, and made the main action when the traveller is late or a
 * planned stop's slot has passed. Applied only on a tap (consent), with Undo. */
function ReplanFromHere({ itinerary, clock, minutesBehind }: { itinerary: Itinerary; clock: { date: string; time: string }; minutesBehind: number }) {
  const { editor } = useTrip();
  const { mode, simulator } = useModeContext();
  const [busy, setBusy] = useState(false);
  const offer = replanOffer(itinerary, clock.date, clock.time, minutesBehind);
  if (!offer) return null;

  async function replan() {
    if (!offer) return;
    setBusy(true);
    try {
      const here = await whereAmI(mode, simulator, itinerary.itinerary_id);
      const result = await editor.commit({ op: "replan_from_here", day: offer.day, ...(here ? { start: here } : {}) });
      if (result.ok) editor.say(`Rest of day ${offer.day} rebuilt from ${clock.time}.`, "info", true);
      else if (result.violations) editor.say(result.message, "error");
    } finally {
      setBusy(false);
    }
  }

  const why =
    offer.overdue.length > 0
      ? `${offer.overdue.length === 1 ? offer.overdue[0].name + "'s" : `${offer.overdue.length} stops'`} planned time has passed.`
      : minutesBehind > 0
        ? `You are ${behindText(minutesBehind).toLowerCase()}.`
        : "Rebuild the rest of today from where you are now.";
  return (
    <section className={`card replan-here${offer.late ? " is-late" : ""}`} data-testid="replan-here">
      <p className="small">{why}</p>
      <button
        type="button"
        className={`button button-block ${offer.late ? "button-primary" : "button-sage"}`}
        onClick={() => void replan()}
        disabled={busy || editor.busy}
        data-testid="replan-here-button"
      >
        {busy ? <Spinner label="Replanning" /> : "Replan from here"}
      </button>
    </section>
  );
}

function NextStopCard({ itinerary, live, clock, liveError }: { itinerary: Itinerary; live: LiveState | null; clock: { date: string; time: string }; liveError: string | null }) {
  const byClock = nextStopByClock(itinerary, clock.date, clock.time);
  const fromLive = live ? findVisit(itinerary, live.next_poi_id ?? live.current_poi_id) : null;
  const target = fromLive ?? (byClock.visit ? { day: byClock.day, visit: byClock.visit } : null);
  const atStop = live?.status === "at_stop" && live.current_poi_id === target?.visit.poi_id;

  return (
    <section className="card next-stop on-navy" data-testid="next-stop">
      <p className="small muted next-label">
        {live ? STATUS_TEXT[live.status] : byClock.note ?? "Next stop"}
        {live && <span className={`badge ${live.minutes_behind > 0 ? "badge-warn" : "badge-ok"} behind`} data-testid="minutes-behind">{behindText(live.minutes_behind)}</span>}
      </p>
      {target ? (
        <>
          <p className="next-name" data-testid="next-stop-name">
            {atStop ? "You are at " : ""}
            {target.visit.name}
          </p>
          <Facts
            className="small"
            items={[
              `Day ${target.day}`,
              <>Planned <span className="mono">{target.visit.arrival}</span></>,
              live?.eta_next && !atStop && <>Arriving about <span className="mono" data-testid="eta-next">{live.eta_next}</span></>,
            ]}
          />
          <a className="button button-sage button-block navigate" href={navigateUrl(target.visit.lat, target.visit.lon)} target="_blank" rel="noopener noreferrer" data-testid="navigate">
            Navigate in Google Maps
          </a>
        </>
      ) : (
        <p className="next-name">{byClock.note}</p>
      )}
      <ErrorLine text={liveError} />
    </section>
  );
}

function ShareLocation({ itineraryId, onState }: { itineraryId: string; onState: (state: LiveState) => void }) {
  const [on, setOn] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [sent, setSent] = useState(0);
  useWakeLock(on); // keep the screen on while tracking on this screen (released when it closes)

  useEffect(() => {
    if (!on) return;
    return watchLocation(
      async (fix) => {
        try {
          onState(await runtime.postPosition(itineraryId, fix));
          setSent((n) => n + 1);
          setProblem(null);
        } catch (e) {
          setProblem(message(e, "Your position could not be sent."));
        }
      },
      (text) => {
        setProblem(text);
        setOn(false);
      },
    );
  }, [on, itineraryId, onState]);

  if (!geolocationSupported()) return <p className="card small muted">This browser cannot share its location.</p>;

  return (
    <section className="card" data-testid="share-location">
      <label className="switch">
        <span>
          Share my location
          <span className="small muted block">Only while this screen is open. Used to tell how late you are.</span>
        </span>
        <input type="checkbox" checked={on} onChange={(e) => setOn(e.target.checked)} data-testid="share-toggle" />
      </label>
      {on && (
        <p className="small muted">
          {sent === 0 ? "Finding your position…" : `Position sent ${sent} ${sent === 1 ? "time" : "times"}.`}
          {wakeLockSupported() ? " The screen stays on while sharing." : ""}
        </p>
      )}
      <ErrorLine text={problem} />
    </section>
  );
}

function ProposalsSection({ itinerary, refreshKey }: { itinerary: Itinerary; refreshKey: number }) {
  const { editor, backend } = useTrip();
  const [proposals, setProposals] = useState<Proposal[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [declining, setDeclining] = useState<Proposal | null>(null);
  const [checking, setChecking] = useState(false);
  const [applied, setApplied] = useState<{ before: Itinerary; title: string } | null>(null);

  const load = useCallback(async () => {
    try {
      setProposals(await backend.proposals(itinerary.itinerary_id));
      setError(null);
    } catch (e) {
      setError(message(e, "Suggested changes could not be loaded."));
    }
  }, [backend, itinerary.itinerary_id]);

  usePoll(load, PROPOSAL_POLL_MS, true, `${refreshKey}:${itinerary.version}`);

  async function apply(p: Proposal) {
    const before = itinerary;
    const result = await editor.acceptProposal(p.id);
    if (result.ok) {
      editor.say(`Applied: ${p.reason}.`, "info", true);
      setProposals((list) => list.filter((x) => x.id !== p.id));
      setApplied({ before, title: p.reason });
    }
    void load();
  }

  async function checkNow() {
    setChecking(true);
    try {
      const found = await backend.check(itinerary.itinerary_id);
      if (found) setProposals((list) => [found, ...list.filter((p) => p.id !== found.id)]);
      else editor.say("Checked: nothing in the plan needs to change.");
    } catch (e) {
      editor.say(message(e, "The check did not finish."), "error");
    } finally {
      setChecking(false);
    }
  }

  return (
    <section className="proposals" data-testid="proposals">
      {applied && editor.itinerary && editor.itinerary.version !== applied.before.version && (
        <ChangesApplied
          title={applied.title}
          before={applied.before}
          after={editor.itinerary}
          busy={editor.busy}
          onUndo={() => void editor.undo().then(() => setApplied(null))}
          onClose={() => setApplied(null)}
        />
      )}
      <div className="section-head">
        <h2 className="card-title">Suggested changes</h2>
        <button type="button" className="button button-small" onClick={() => void checkNow()} disabled={checking} data-testid="check-now">
          {checking ? "Checking…" : "Check now"}
        </button>
      </div>
      <ErrorLine text={error} />
      {proposals.length === 0 && <p className="card small muted" data-testid="no-proposals">Nothing to change right now.</p>}
      {proposals.map((p) => (
        <article key={p.id} className={`card proposal severity-${p.severity}`} data-testid="proposal">
          <p className="proposal-label">
            <span className="badge badge-warn">{proposalLabel(p.source)}</span>
          </p>
          <p className="proposal-reason" data-testid="proposal-reason">
            {p.reason}
          </p>
          <p className="small">{p.explanation}</p>
          {p.changes.length > 0 && (
            <ul className="small changes">
              {p.changes.slice(0, 6).map((c) => (
                <li key={`${c.action}-${c.poi_id}-${c.day}`}>{changeLine(c)}</li>
              ))}
              {p.changes.length > 6 && <li>and {p.changes.length - 6} more</li>}
            </ul>
          )}
          <p className="small muted">
            {p.delta.visits === 0 ? "Same number of stops" : `${p.delta.visits > 0 ? "+" : ""}${p.delta.visits} stops`} · {p.delta.travel_minutes >= 0 ? "+" : "−"}
            {duration(Math.abs(p.delta.travel_minutes))} driving · {p.delta.cost >= 0 ? "+" : "−"}
            {rupees(Math.abs(p.delta.cost))}
          </p>
          <div className="row-actions">
            <button type="button" className="button button-primary" disabled={editor.busy} onClick={() => void apply(p)} data-testid="proposal-apply">
              Apply
            </button>
            <button type="button" className="button" onClick={() => setDeclining(p)} data-testid="proposal-decline">
              Decline
            </button>
          </div>
        </article>
      ))}
      {declining && (
        <DeclineSheet
          proposal={declining}
          onClose={() => setDeclining(null)}
          onDeclined={() => {
            setProposals((list) => list.filter((x) => x.id !== declining.id));
            setDeclining(null);
            editor.say("Declined. The plan stays as it is.");
          }}
        />
      )}
    </section>
  );
}

function DeclineSheet({ proposal, onClose, onDeclined }: { proposal: Proposal; onClose: () => void; onDeclined: () => void }) {
  const { backend } = useTrip();
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function decline() {
    setBusy(true);
    try {
      await backend.declineProposal(proposal.id, note.trim());
      onDeclined();
    } catch (e) {
      setError(message(e, "Could not decline. Try again."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Sheet
      title="Decline this change?"
      onClose={onClose}
      testId="decline-sheet"
      actions={
        <>
          <button type="button" className="button" onClick={onClose}>
            Keep it
          </button>
          <button type="button" className="button button-primary" onClick={() => void decline()} disabled={busy} data-testid="decline-confirm">
            Decline
          </button>
        </>
      }
    >
      <p className="sheet-text small">{proposal.reason}. The plan stays as it is, and this change is not suggested again.</p>
      <label className="field">
        <span>Why? (optional)</span>
        <textarea value={note} maxLength={300} onChange={(e) => setNote(e.target.value)} placeholder="We will take umbrellas" />
      </label>
      <ErrorLine text={error} />
    </Sheet>
  );
}

const LATE_MINUTES = [15, 30, 45, 60, 90, 120];

function RunningLate({ itinerary, day, time, onReported }: { itinerary: Itinerary; day: number; time: string; onReported: () => void }) {
  const { backend, editor } = useTrip();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function report(minutes: number) {
    if (!backend.reportDelay) return;
    setBusy(true);
    setError(null);
    try {
      const result = await backend.reportDelay(itinerary.itinerary_id, { day, minutes, from_time: time });
      setOpen(false);
      editor.say(result.status === "proposal" ? "A change is suggested below." : "Everything still fits. No change needed.");
      onReported();
    } catch (e) {
      setError(message(e, "The delay could not be sent."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <button type="button" className="button button-block late-button" onClick={() => setOpen(true)} data-testid="running-late">
        I’m running late
      </button>
      {open && (
        <Sheet title="How late are you?" onClose={() => setOpen(false)} testId="late-sheet">
          <p className="small muted sheet-sub">
            Day {day}, from {time}. Orbis checks whether the rest of the day still fits.
          </p>
          <div className="chips">
            {LATE_MINUTES.map((m) => (
              <button key={m} type="button" className="chip" disabled={busy} onClick={() => void report(m)} data-testid={`late-${m}`}>
                {duration(m)}
              </button>
            ))}
          </div>
          {busy && <Spinner label="Checking…" />}
          <ErrorLine text={error} />
        </Sheet>
      )}
    </>
  );
}

function Checkup({ itineraryId, refreshKey }: { itineraryId: string; refreshKey: string }) {
  const [items, setItems] = useState<CheckupItem[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [gone, setGone] = useState(() => warned.has("checkup-404") || warned.has("checkup-shape"));

  useEffect(() => {
    if (gone) return;
    let alive = true;
    runtime
      .getCheckup(itineraryId)
      .then((list) => {
        if (!alive) return;
        if (!Array.isArray(list)) {
          warnOnce("checkup-shape", "GET /checkup did not answer a list (API_V2 section 6); check-up hidden.");
          setGone(true);
          return;
        }
        setItems(list);
        setError(null);
      })
      .catch((e: unknown) => {
        if (!alive) return;
        if (missingAddress(e)) {
          warnOnce("checkup-404", "GET /checkup answered 404 (API_V2 section 6); check-up hidden.");
          setGone(true);
        } else setError(message(e, "The check-up is not available."));
      });
    return () => {
      alive = false;
    };
  }, [itineraryId, refreshKey, gone]);

  if (gone) return null;

  return (
    <section className="card" data-testid="checkup">
      <h2 className="card-title">Check-up</h2>
      <ErrorLine text={error} />
      {items === null && !error && <Skeleton label="Checking the plan…" lines={2} />}
      {items && items.length === 0 && <p className="small muted">All good.</p>}
      {items && items.length > 0 && (
        <ul className="plain-list">
          {items.map((i) => (
            <li key={i.id} className="small">
              <span className={`badge ${i.severity === "warn" ? "badge-warn" : ""}`}>{i.severity === "warn" ? "Check" : "Note"}</span> {i.text}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function Notifications({ itineraryId, refreshKey }: { itineraryId: string; refreshKey: number }) {
  const [list, setList] = useState<AppNotification[]>([]);
  const [toast, setToast] = useState<AppNotification | null>(null);
  const since = useRef(0);
  const first = useRef(true);
  const toastTimer = useRef<number | undefined>(undefined);
  const [gone, setGone] = useState(() => warned.has("notifications-404") || warned.has("notifications-shape"));

  useEffect(() => {
    since.current = 0;
    first.current = true;
    setList([]);
  }, [itineraryId]);

  usePoll(
    async () => {
      let fresh: AppNotification[];
      try {
        fresh = await runtime.getNotifications(itineraryId, since.current);
      } catch (e) {
        if (!missingAddress(e)) throw e;
        warnOnce("notifications-404", "GET /api/notifications answered 404 (API_V2 section 6); notifications hidden.");
        setGone(true);
        return;
      }
      if (!Array.isArray(fresh)) {
        warnOnce("notifications-shape", "GET /api/notifications did not answer a list (API_V2 section 6); notifications hidden.");
        setGone(true);
        return;
      }
      if (fresh.length === 0) return;
      since.current = Math.max(since.current, ...fresh.map((n) => n.id));
      setList((old) => [...fresh.slice().reverse(), ...old].slice(0, 20));
      if (!first.current) {
        window.clearTimeout(toastTimer.current);
        setToast(fresh[fresh.length - 1]);
        toastTimer.current = window.setTimeout(() => setToast(null), 6000);
      }
      first.current = false;
    },
    NOTIFICATION_POLL_MS,
    !gone,
    `${itineraryId}:${refreshKey}`,
  );

  useEffect(() => () => window.clearTimeout(toastTimer.current), []);

  if (gone) return null;

  return (
    <section className="card" data-testid="notifications">
      <h2 className="card-title">Notifications</h2>
      {list.length === 0 && <p className="small muted">Nothing yet. Reminders appear here.</p>}
      <ul className="plain-list">
        {list.map((n) => (
          <li key={n.id} className={`notification severity-${n.severity}`} data-testid="notification">
            <p className="notification-title">{n.title}</p>
            <p className="small">{n.body}</p>
            <p className="small muted mono">
              {n.at.slice(11, 16)}
              {n.sim ? " · simulation" : ""}
            </p>
          </li>
        ))}
      </ul>
      {toast && (
        <div className={`notification-toast severity-${toast.severity}`} role="status" data-testid="notification-toast">
          <strong>{toast.title}</strong>
          <span>{toast.body}</span>
        </div>
      )}
    </section>
  );
}

const STOP_STATUS: Record<string, string> = { closes_soon: "closes soon", closed: "is closed", seasonal_closure: "is closed for the season" };

function ConditionsCard({ itinerary, refreshKey }: { itinerary: Itinerary; refreshKey: string }) {
  const itineraryId = itinerary.itinerary_id;
  const { backend } = useTrip();
  const [report, setReport] = useState<ConditionsReport | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    backend
      .conditions(itineraryId)
      .then((r) => alive && (setReport(r), setError(null)))
      .catch((e: unknown) => alive && setError(message(e, "Weather and opening hours are not available.")));
    return () => {
      alive = false;
    };
  }, [backend, itineraryId, refreshKey]);

  const problems = report?.stops.filter((s) => s.status !== "open") ?? [];

  return (
    <section className="card" data-testid="conditions">
      <h2 className="card-title">Weather and opening hours</h2>
      <ErrorLine text={error} />
      {!report && !error && <Skeleton label="Loading weather and opening hours…" lines={3} />}
      {report && (
        <ul className="plain-list small">
          {report.days.map((d) => (
            <li key={d.day}>
              Day {d.day} · {longDate(d.date)}: {d.summary}
              {d.source === "mock" && <span className="badge"> example data</span>}
              {d.source === "climatology" && <span className="badge"> typical for the month</span>}
            </li>
          ))}
          {problems.map((s) => (
            <li key={`${s.day}-${s.poi_id}`} className="warn-text">
              Day {s.day}: {findVisit(itinerary, s.poi_id)?.visit.name ?? "A stop"} {STOP_STATUS[s.status] ?? s.status}
              {s.status === "closes_soon" && s.closes ? ` (at ${s.closes})` : ""}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

/** "Sat 19 Dec, 11:30" from a local "YYYY-MM-DDTHH:MM..." time; "unknown" when the simulator gave none. */
function simTimeText(value: string | null | undefined): string {
  if (!value || !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/.test(value)) return "unknown (simulator not answering)";
  const [y, m, d] = value.slice(0, 10).split("-").map(Number);
  const day = new Date(Date.UTC(y, m - 1, d)).toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" });
  return `${day.replace(/,/g, "")}, ${value.slice(11, 16)}`;
}
