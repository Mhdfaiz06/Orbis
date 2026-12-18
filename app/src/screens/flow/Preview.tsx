// Spec 15 step 7: the editable preview, before any map. Day tabs, a vertical timeline per day, a Why chip per stop
// (the first of its reasons; the rest in a small sheet), and edits through the same edit operations as the trip
// screens (set_arrival, set_stay, move_stop, remove_stop with Undo, set_lock, insert_stop). Proceed adds the trip to
// My trips and opens the map; leaving any other way keeps only the draft.
import { useEffect, useRef, useState } from "react";
import { PlannerError } from "@shared/api";
import { useEditor } from "@shared/editor/useEditor";
import { mixSentence } from "@shared/interests";
import type { Itinerary, PoiSummary, Violation, Visit } from "@shared/types";
import { fromMin, toMin } from "../../logic/dayWindows";
import { currentBackend } from "../../services";
import { CategoryIcon } from "../../ui/CategoryIcon";
import { MixBar, Snack, TopBar, useFocusHeading } from "./widgets";
import { Creating } from "./shared";

interface Props {
  itinerary: Itinerary | null;
  loading: boolean;
  error: string | null;
  summary: string[];
  onBack: () => void;
  onClose: () => void;
  onProceed: (itinerary: Itinerary) => void;
  onRetry: () => void;
}

type Sheet = { kind: "why"; visit: Visit } | { kind: "time"; day: number; visit: Visit } | { kind: "add"; day: number } | null;

export default function Preview(p: Props) {
  const editor = useEditor(p.itinerary ? currentBackend() : null, p.itinerary);
  const it = editor.itinerary;
  const [day, setDay] = useState(1);
  const [sheet, setSheet] = useState<Sheet>(null);
  const [problem, setProblem] = useState<{ text: string; fix?: { label: string; run: () => void } } | null>(null);
  const [changed, setChanged] = useState<Record<string, string>>({});
  const before = useRef<Itinerary | null>(null);
  const heading = useFocusHeading("preview");

  // after an edit, the stops whose times moved are highlighted for 2 s with what changed
  useEffect(() => {
    const prev = before.current;
    before.current = it;
    if (!prev || !it || prev.version === it.version) return;
    const old = new Map(prev.days.flatMap((d) => d.visits.map((v) => [v.poi_id, v] as const)));
    const out: Record<string, string> = {};
    for (const d of it.days)
      for (const v of d.visits) {
        const o = old.get(v.poi_id);
        if (!o) out[v.poi_id] = "Added";
        else if (o.arrival !== v.arrival) {
          const m = toMin(v.arrival) - toMin(o.arrival);
          out[v.poi_id] = `${Math.abs(m)} min ${m > 0 ? "later" : "earlier"}`;
        }
      }
    setChanged(out);
    const t = window.setTimeout(() => setChanged({}), 2000);
    return () => window.clearTimeout(t);
  }, [it]);

  if (p.loading || (!it && !p.error)) return <Creating />;
  if (!it) {
    return (
      <div className="flow preview" data-testid="preview">
        <TopBar title="Your plan" onBack={p.onBack} backLabel="Back to your choices" onClose={p.onClose} closeLabel="Close and keep the draft" />
        <main className="flow-body">
          <h1 className="flow-title">The plan could not be made</h1>
          <p>{p.error}</p>
          <p className="small muted">Your choices are kept. You can change them or try again.</p>
          <button type="button" className="button" onClick={p.onRetry} data-testid="preview-retry">
            Try again
          </button>
        </main>
      </div>
    );
  }

  const current = it.days.find((d) => d.day === day) ?? it.days[0];
  const visits = it.days.flatMap((d) => d.visits);
  const hours = Math.round((visits.reduce((s, v) => s + v.stay_minutes + v.travel_minutes, 0) / 60) * 10) / 10;

  async function run(op: Parameters<typeof editor.commit>[0], done: string) {
    setProblem(null);
    const r = await editor.commit(op);
    if (r.ok) {
      editor.say(done, "info", true);
      return true;
    }
    const v: Violation | undefined = r.violations?.[0];
    if (v?.suggested_arrival && op.poi_id && op.day) {
      const at = v.suggested_arrival;
      setProblem({ text: v.message, fix: { label: `Use ${at}`, run: () => void run({ op: "set_arrival", day: op.day, poi_id: op.poi_id, arrival: at }, `Starts at ${at}.`) } });
    } else setProblem({ text: r.message });
    return false;
  }

  return (
    <div className="flow preview" data-testid="preview">
      <TopBar title="Your plan" onBack={p.onBack} backLabel="Back to your choices" onClose={p.onClose} closeLabel="Close and keep the draft" />
      <main className="flow-body preview-body">
        <h1 className="flow-title" tabIndex={-1} ref={heading}>
          Your plan, day by day
        </h1>
        <p className="small muted">{p.summary.filter(Boolean).join(" · ")}</p>
        <dl className="summary-strip" data-testid="summary-strip">
          <div>
            <dt>Stops</dt>
            <dd className="tabular">{visits.length}</dd>
          </div>
          <div>
            <dt>Hours</dt>
            <dd className="tabular">{hours}</dd>
          </div>
          <div>
            <dt>km</dt>
            <dd className="tabular">{Math.round(it.totals.distance_km)}</dd>
          </div>
          <div>
            <dt>Entry</dt>
            <dd className="tabular">₹{Math.round(it.totals.cost).toLocaleString("en-IN")}</dd>
          </div>
        </dl>
        {it.mix && it.mix.length > 0 && (
          <div className="preview-mix">
            <MixBar parts={it.mix} future={false} />
            <p className="sr-only">{mixSentence(it.mix, false)}</p>
          </div>
        )}
        {it.warnings.length > 0 && (
          <ul className="preview-warnings small" data-testid="preview-warnings">
            {it.warnings.slice(0, 3).map((w) => (
              <li key={w}>{w}</li>
            ))}
          </ul>
        )}
        <div className="day-tabs" role="tablist" aria-label="Days">
          {it.days.map((d) => (
            <button key={d.day} type="button" role="tab" aria-selected={d.day === current.day} className="chip" onClick={() => setDay(d.day)} data-testid={`preview-day-${d.day}`}>
              Day {d.day}
              <span className="chip-note">{d.date.slice(8, 10)}/{d.date.slice(5, 7)}</span>
            </button>
          ))}
        </div>
        {problem && (
          <div className="banner banner-warn" role="alert" data-testid="preview-problem">
            <span>{problem.text}</span>
            {problem.fix && (
              <button type="button" className="button button-quiet" onClick={problem.fix.run} data-testid="preview-fix">
                {problem.fix.label}
              </button>
            )}
          </div>
        )}
        <ol className="timeline" data-testid="timeline">
          {current.visits.length === 0 && <li className="small muted">Nothing fits on this day with these choices. Add a place or widen the hours.</li>}
          {current.visits.map((v, i) => (
            <li key={v.poi_id} className={`timeline-item${changed[v.poi_id] ? " is-changed" : ""}`} data-testid={`stop-${v.poi_id}`}>
              {v.travel_minutes > 0 && (
                <p className="timeline-leg small muted tabular">
                  {v.travel_minutes} min · {v.travel_km.toFixed(1)} km
                </p>
              )}
              <div className="timeline-row">
                <button type="button" className="timeline-time tabular" onClick={() => setSheet({ kind: "time", day: current.day, visit: v })} aria-label={`Change the time of ${v.name}, now ${v.arrival} to ${v.departure}`} data-testid={`time-${v.poi_id}`}>
                  {v.arrival}
                </button>
                <div className="pv-card">
                  <p className="pv-name">
                    <CategoryIcon category={v.category} size={18} /> {v.name}
                    {v.locked && <span className="chip-note"> · locked</span>}
                  </p>
                  <p className="small muted tabular">
                    {v.arrival}–{v.departure} · {v.stay_minutes} min{v.entry_cost > 0 ? ` · ₹${v.entry_cost}` : v.entry_cost_known ? " · free" : ""}
                  </p>
                  {changed[v.poi_id] && (
                    <p className="small changed-note" role="status">
                      {changed[v.poi_id]}
                    </p>
                  )}
                  {v.reasons && v.reasons.length > 0 && (
                    <button type="button" className="why-chip" onClick={() => setSheet({ kind: "why", visit: v })} data-testid={`why-${v.poi_id}`}>
                      Why: {v.reasons[0].text}
                    </button>
                  )}
                  <div className="stop-actions">
                    <button type="button" className="icon-button" disabled={i === 0 || editor.busy} aria-label={`Move ${v.name} up`} onClick={() => void run({ op: "move_stop", day: current.day, poi_id: v.poi_id, to_day: current.day, to_index: i - 1 }, `Moved ${v.name} up.`)} data-testid={`up-${v.poi_id}`}>
                      ↑
                    </button>
                    <button type="button" className="icon-button" disabled={i === current.visits.length - 1 || editor.busy} aria-label={`Move ${v.name} down`} onClick={() => void run({ op: "move_stop", day: current.day, poi_id: v.poi_id, to_day: current.day, to_index: i + 1 }, `Moved ${v.name} down.`)} data-testid={`down-${v.poi_id}`}>
                      ↓
                    </button>
                    <button type="button" className="icon-button" aria-pressed={v.locked} aria-label={v.locked ? `Unlock ${v.name}` : `Lock ${v.name}`} onClick={() => void run({ op: "set_lock", day: current.day, poi_id: v.poi_id, locked: !v.locked }, v.locked ? "Unlocked." : "Locked: it keeps its time.")} data-testid={`lock-${v.poi_id}`}>
                      <LockIcon open={!v.locked} />
                    </button>
                    <button type="button" className="link-button danger-text" disabled={editor.busy} onClick={() => void run({ op: "remove_stop", day: current.day, poi_id: v.poi_id }, `Removed ${v.name}.`)} data-testid={`remove-${v.poi_id}`}>
                      Remove
                    </button>
                  </div>
                </div>
              </div>
            </li>
          ))}
        </ol>
        <button type="button" className="button button-quiet" onClick={() => setSheet({ kind: "add", day: current.day })} data-testid="add-place">
          Add a place
        </button>
      </main>
      <div className="flow-actions">
        <div className="flow-actions-row">
          <button type="button" className="button button-quiet" onClick={p.onBack} data-testid="back-to-inputs">
            Back to inputs
          </button>
          <button type="button" className="button button-primary flow-primary" disabled={editor.busy} onClick={() => p.onProceed(it)} data-testid="proceed">
            Proceed
          </button>
        </div>
      </div>

      {sheet?.kind === "why" && (
        <BottomPanel title={`Why ${sheet.visit.name}`} onClose={() => setSheet(null)}>
          <ul className="why-list" data-testid="why-list">
            {(sheet.visit.reasons ?? []).map((r) => (
              <li key={r.kind + r.text}>{r.text}</li>
            ))}
          </ul>
          <p className="small muted">Every reason comes from the data the plan used, never from a guess.</p>
        </BottomPanel>
      )}
      {sheet?.kind === "time" && (
        <TimeSheet
          visit={sheet.visit}
          busy={editor.busy}
          onClose={() => setSheet(null)}
          onArrival={(at) => void run({ op: "set_arrival", day: sheet.day, poi_id: sheet.visit.poi_id, arrival: at }, `${sheet.visit.name} starts at ${at}.`).then((ok) => ok && setSheet(null))}
          onStay={(m) => void run({ op: "set_stay", day: sheet.day, poi_id: sheet.visit.poi_id, minutes: m }, `${sheet.visit.name}: ${m} min.`).then((ok) => ok && setSheet(null))}
        />
      )}
      {sheet?.kind === "add" && (
        <AddSheet
          region={it.region}
          onClose={() => setSheet(null)}
          onPick={(poi) => void run({ op: "insert_stop", day: sheet.day, poi_id: poi.poi_id, position: "best" }, `Added ${poi.name}.`).then((ok) => ok && setSheet(null))}
        />
      )}
      {editor.toast && (
        <Snack
          text={editor.toast.text}
          action={editor.toast.undo ? "Undo" : undefined}
          onAction={() => {
            editor.dismissToast();
            void editor.undo();
          }}
          onDone={editor.dismissToast}
        />
      )}
    </div>
  );
}

function LockIcon({ open }: { open: boolean }) {
  return (
    <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
      <rect x="5" y="11" width="14" height="10" rx="2" />
      <path d={open ? "M8 11V7a4 4 0 0 1 7.5-2" : "M8 11V7a4 4 0 0 1 8 0v4"} />
    </svg>
  );
}

function BottomPanel({ title, onClose, children }: { title: string; onClose: () => void; children: React.ReactNode }) {
  const ref = useRef<HTMLHeadingElement>(null);
  useEffect(() => ref.current?.focus(), []);
  useEffect(() => {
    const esc = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [onClose]);
  return (
    <div className="panel-scrim" onClick={onClose}>
      <section className="bottom-panel" role="dialog" aria-modal="true" aria-label={title} onClick={(e) => e.stopPropagation()}>
        <div className="bottom-panel-head">
          <h2 className="flow-h2" tabIndex={-1} ref={ref}>
            {title}
          </h2>
          <button type="button" className="icon-button" aria-label="Close" onClick={onClose}>
            ✕
          </button>
        </div>
        {children}
      </section>
    </div>
  );
}

function TimeSheet({ visit, busy, onClose, onArrival, onStay }: { visit: Visit; busy: boolean; onClose: () => void; onArrival: (at: string) => void; onStay: (m: number) => void }) {
  const [at, setAt] = useState(visit.arrival);
  const [stay, setStay] = useState(visit.stay_minutes);
  const shift = (m: number) => setAt(fromMin(Math.max(5 * 60, Math.min(23 * 60, toMin(at) + m))));
  return (
    <BottomPanel title={visit.name} onClose={onClose}>
      <div className="field">
        <label className="field-label" htmlFor="arrive-at">
          Arrive at
        </label>
        <div className="step-row">
          {[-15, -5].map((m) => (
            <button key={m} type="button" className="step-button" onClick={() => shift(m)} aria-label={`${-m} minutes earlier`}>
              {m}
            </button>
          ))}
          <input id="arrive-at" className="input input-time tabular" type="time" step={300} value={at} onChange={(e) => setAt(e.target.value)} data-testid="arrive-at" />
          {[5, 15].map((m) => (
            <button key={m} type="button" className="step-button" onClick={() => shift(m)} aria-label={`${m} minutes later`}>
              +{m}
            </button>
          ))}
        </div>
        <button type="button" className="button" disabled={busy || at === visit.arrival} onClick={() => onArrival(at)} data-testid="save-arrival">
          Set arrival {at}
        </button>
      </div>
      <div className="field">
        <label className="field-label" htmlFor="stay-for">
          Stay
        </label>
        <div className="step-row">
          {[-15, -5].map((m) => (
            <button key={m} type="button" className="step-button" onClick={() => setStay((s) => Math.max(10, s + m))} aria-label={`${-m} minutes shorter`}>
              {m}
            </button>
          ))}
          <input id="stay-for" className="input input-number tabular" type="number" inputMode="numeric" min={10} max={600} step={5} value={stay} onChange={(e) => setStay(Math.max(10, Number(e.target.value) || 10))} data-testid="stay-for" />
          {[5, 15].map((m) => (
            <button key={m} type="button" className="step-button" onClick={() => setStay((s) => Math.min(600, s + m))} aria-label={`${m} minutes longer`}>
              +{m}
            </button>
          ))}
        </div>
        <button type="button" className="button" disabled={busy || stay === visit.stay_minutes} onClick={() => onStay(stay)} data-testid="save-stay">
          Stay {stay} min
        </button>
      </div>
    </BottomPanel>
  );
}

function AddSheet({ region, onClose, onPick }: { region: string; onClose: () => void; onPick: (p: PoiSummary) => void }) {
  const [q, setQ] = useState("");
  const [found, setFound] = useState<PoiSummary[]>([]);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (q.trim().length < 2) {
      setFound([]);
      return;
    }
    let alive = true;
    const t = window.setTimeout(() => {
      currentBackend()
        .searchPois(region, q.trim())
        .then((rows) => alive && (setFound(rows.slice(0, 8)), setError(null)))
        .catch((e: unknown) => alive && setError(e instanceof PlannerError ? e.message : "Search failed."));
    }, 250);
    return () => {
      alive = false;
      window.clearTimeout(t);
    };
  }, [q, region]);
  return (
    <BottomPanel title="Add a place" onClose={onClose}>
      <label className="field-label" htmlFor="add-search">
        Search places here
      </label>
      <input id="add-search" className="input" type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="e.g. museum" autoFocus data-testid="add-search" />
      {error && <p className="small danger-text">{error}</p>}
      <ul className="search-results">
        {found.map((p) => (
          <li key={p.poi_id}>
            <button type="button" className="search-result" onClick={() => onPick(p)}>
              {p.name}
              <span className="muted small"> · {p.category}</span>
            </button>
          </li>
        ))}
      </ul>
    </BottomPanel>
  );
}
