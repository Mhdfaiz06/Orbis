import { useSortable } from "@dnd-kit/sortable";
import { useEffect, useId, useRef, useState } from "react";

import { Est, FlagBadges, GripIcon, LockIcon } from "../edit/Badges";
import { REMOVE_REASONS, scoreLabel } from "@shared/editor/labels";
import type { Editor, Outcome } from "@shared/editor/useEditor";
import { categoryLabel, duration, rupees } from "@shared/format";
import { useFits } from "../groups/GroupPanel";
import type { ConditionFlag, Itinerary, Recommendation, Violation, Visit } from "@shared/types";

interface Props {
  visit: Visit;
  index: number;
  day: number;
  itinerary: Itinerary;
  focused: boolean;
  onFocus: () => void;
  editMode: boolean;
  editor: Editor | null;
  why: Recommendation | undefined;
  dropBefore: boolean;
}

function entryText(visit: Visit): string {
  if (!visit.entry_cost_known) return "Entry fee not available";
  return visit.entry_cost > 0 ? `Entry ${rupees(visit.entry_cost)} per person` : "Free entry";
}

function shortReason(reason: string): string {
  const clean = reason.replace(/^Offline rule-based ranking:\s*/i, "").trim();
  return clean.length > 140 ? `${clean.slice(0, 137).trimEnd()}...` : clean;
}

const WEATHER_SOURCES = new Set(["forecast", "mock", "climatology"]);

/** What the card itself shows: weather for this visit's hours, closures and "closes soon". The rest is in "Why this stop?". */
function alertsOf(visit: Visit): ConditionFlag[] {
  const c = visit.conditions;
  if (!c) return [];
  const flags = c.flags.filter(
    (f) => ((f.code === "rain_risk" || f.code === "fog_risk") && WEATHER_SOURCES.has(f.source)) || f.code === "closed" || f.code === "seasonal_closure",
  );
  if (c.status === "closes_soon" && c.closes) flags.push({ code: "closes_soon", detail: `Closes ${c.closes}`, source: c.hours_source ?? "curated" });
  return flags;
}

export function isAnchor(visit: Visit): boolean {
  return visit.locked || visit.status === "completed";
}

type Mode = "closed" | "list" | "why-remove" | "stay" | "move" | "note";

export function StopCard({ visit, index, day, itinerary, focused, onFocus, editMode, editor, why, dropBefore }: Props) {
  const ref = useRef<HTMLButtonElement>(null);
  const [mode, setMode] = useState<Mode>("closed");
  const [showWhy, setShowWhy] = useState(false);
  const anchor = isAnchor(visit);
  const fits = useFits(visit.poi_id);
  const sortable = useSortable({ id: visit.poi_id, disabled: !editMode || anchor || !editor, data: { day } });

  useEffect(() => {
    if (focused) ref.current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [focused]);

  useEffect(() => {
    if (!editMode) setMode("closed");
  }, [editMode]);

  const style: React.CSSProperties = sortable.transform
    ? { transform: `translate3d(${Math.round(sortable.transform.x)}px, ${Math.round(sortable.transform.y)}px, 0)`, transition: sortable.transition, zIndex: 20, position: "relative" }
    : { transition: sortable.transition };

  const classes = ["row", "stop"];
  if (focused) classes.push("focused");
  if (sortable.isDragging) classes.push("dragging");
  if (dropBefore) classes.push("drop-before");
  if (visit.status === "completed") classes.push("done");

  return (
    <li ref={sortable.setNodeRef} style={style} className={classes.join(" ")} data-poi={visit.poi_id}>
      <span className="node node-number" aria-hidden="true">
        {index + 1}
      </span>
      <div className="stop-line">
        <button ref={ref} type="button" className="card" onClick={onFocus} aria-pressed={focused}>
          <span className="card-head">
            <span className="card-name">{visit.name}</span>
            <span className="card-time num">
              {visit.arrival}–{visit.departure}
            </span>
          </span>
          <span className="card-meta">
            <span>{categoryLabel(visit.category)}</span>
            {visit.mandatory && <span className="tag">Must visit</span>}
            {visit.locked && (
              <span className="tag tag-plain">
                <LockIcon /> Locked
              </span>
            )}
            {visit.status === "completed" && <span className="tag tag-plain">Done</span>}
            {visit.status === "skipped" && <span className="tag tag-plain">Skipped</span>}
            {visit.added_by === "user" && <span className="tag tag-plain">Added by you</span>}
            {visit.added_by === "monitor" && <span className="tag tag-plain">Added for the weather</span>}
            {fits.length > 0 && <span className="tag tag-fit">Fits {fits.join(", ")}</span>}
            <span className="num">Stay {duration(visit.stay_minutes)}</span>
            <span className={visit.entry_cost_known ? "num" : "muted"}>{entryText(visit)}</span>
          </span>
          {visit.waiting_minutes > 0 && <span className="card-wait num">Waits {duration(visit.waiting_minutes)} for opening</span>}
          {alertsOf(visit).length > 0 && <FlagBadges flags={alertsOf(visit)} />}
          {visit.reason && !editMode && <span className="card-reason">{shortReason(visit.reason)}</span>}
          {visit.notes && <span className="card-note">Note: {visit.notes}</span>}
        </button>
        {editMode && editor && (
          <span className="card-tools">
            {anchor ? (
              <span className="handle locked" title="Locked stops keep their day and time" aria-label={`${visit.name} is locked and cannot be dragged`}>
                <LockIcon />
              </span>
            ) : (
              <button
                type="button"
                className="handle"
                aria-label={`Drag ${visit.name} to move it`}
                {...sortable.attributes}
                {...sortable.listeners}
              >
                <GripIcon />
              </button>
            )}
            <button
              type="button"
              className="secondary small-btn"
              aria-expanded={mode !== "closed"}
              aria-label={`Actions for ${visit.name}`}
              onClick={() => setMode(mode === "closed" ? "list" : "closed")}
            >
              Actions
            </button>
          </span>
        )}
      </div>
      {(focused || showWhy) && (
        <div className="stop-extra">
          <button type="button" className="link" aria-expanded={showWhy} onClick={() => setShowWhy(!showWhy)}>
            Why this stop?
          </button>
        </div>
      )}
      {showWhy && <WhyPopover visit={visit} why={why} onClose={() => setShowWhy(false)} />}
      {editMode && editor && mode !== "closed" && (
        <StopMenu
          visit={visit}
          day={day}
          itinerary={itinerary}
          editor={editor}
          mode={mode}
          setMode={setMode}
          onWhy={() => {
            setShowWhy(true);
            setMode("closed");
          }}
        />
      )}
    </li>
  );
}

function WhyPopover({ visit, why, onClose }: { visit: Visit; why: Recommendation | undefined; onClose: () => void }) {
  const c = visit.conditions;
  const parts = why?.score_breakdown ? Object.entries(why.score_breakdown) : [];
  const reason = visit.added_by === "user" ? "You added this place." : shortReason(why?.reason ?? visit.reason ?? "");

  return (
    <div className="why" role="region" aria-label={`Why ${visit.name}`}>
      <p>{reason || "The planner did not give a reason."}</p>
      {parts.length > 0 && (
        <dl className="score-parts">
          {parts.map(([key, value]) => (
            <div key={key}>
              <dt>{scoreLabel(key)}</dt>
              <dd className="num">{value}</dd>
            </div>
          ))}
          {why?.recommendation_score !== undefined && (
            <div>
              <dt>Total</dt>
              <dd className="num">{why.recommendation_score}</dd>
            </div>
          )}
        </dl>
      )}
      {c && (
        <p className="why-hours">
          {c.opens && c.closes ? (
            <span className="num">
              Opens {c.opens} · closes {c.closes}
            </span>
          ) : (
            <span>Opening hours not known</span>
          )}
          {c.status === "closes_soon" && <span className="badge warn">Closes soon</span>}
          {c.hours_source === "estimate" && <Est />}
        </p>
      )}
      {c && <FlagBadges flags={c.flags} />}
      {!visit.entry_cost_known && (
        <p className="small muted">
          Entry fee not verified <Est />
        </p>
      )}
      {!c && <p className="small muted">No condition data for this stop yet.</p>}
      <button type="button" className="link" onClick={onClose}>
        Close
      </button>
    </div>
  );
}

function StopMenu({
  visit,
  day,
  itinerary,
  editor,
  mode,
  setMode,
  onWhy,
}: {
  visit: Visit;
  day: number;
  itinerary: Itinerary;
  editor: Editor;
  mode: Mode;
  setMode: (m: Mode) => void;
  onWhy: () => void;
}) {
  const id = useId();
  const [problem, setProblem] = useState<{ message: string; violations?: Violation[] } | null>(null);
  const [stay, setStay] = useState(visit.stay_minutes);
  const [note, setNote] = useState(visit.notes ?? "");
  const [toDay, setToDay] = useState(day);
  const [toPos, setToPos] = useState(1);
  const first = useRef<HTMLDivElement>(null);
  const anchor = isAnchor(visit);

  useEffect(() => {
    first.current?.querySelector<HTMLElement>("button, input, select, textarea")?.focus();
    setProblem(null);
  }, [mode]);

  async function run(promise: Promise<Outcome>, closeOnOk = true) {
    const result = await promise;
    if (result.ok) {
      if (closeOnOk) setMode("closed");
    } else {
      setProblem({ message: result.message, violations: result.violations });
    }
  }

  const targetVisits = itinerary.days.find((d) => d.day === toDay)?.visits ?? [];
  const positions = toDay === day ? targetVisits.length : targetVisits.length + 1;

  const fixes = (problem?.violations ?? []).filter((v) => v.fixes.includes("remove_stop") && v.poi_id && v.poi_id !== visit.poi_id);

  return (
    <div
      ref={first}
      className="stop-menu"
      role="group"
      aria-label={`Change ${visit.name}`}
      onKeyDown={(e) => {
        if (e.key === "Escape") setMode("closed");
      }}
    >
      {mode === "list" && (
        <div className="menu-list">
          <button type="button" className="menu-item" disabled={anchor} onClick={() => setMode("why-remove")}>
            Remove
          </button>
          <button type="button" className="menu-item" disabled={anchor} onClick={() => run(editor.remove(visit))}>
            Replace
          </button>
          <button
            type="button"
            className="menu-item"
            onClick={() => run(editor.commit({ op: "set_lock", day, poi_id: visit.poi_id, locked: !visit.locked }, { showDiff: false }))}
          >
            {visit.locked ? "Unlock" : "Lock"}
          </button>
          <button type="button" className="menu-item" disabled={visit.status === "completed"} onClick={() => setMode("stay")}>
            Change stay
          </button>
          <button type="button" className="menu-item" disabled={anchor} onClick={() => setMode("move")}>
            Move to day or position
          </button>
          <button
            type="button"
            className="menu-item"
            onClick={() =>
              run(
                editor.commit(
                  { op: "mark_status", day, poi_id: visit.poi_id, status: visit.status === "completed" ? "planned" : "completed" },
                  { showDiff: false },
                ),
              )
            }
          >
            {visit.status === "completed" ? "Mark not done" : "Mark done"}
          </button>
          <button type="button" className="menu-item" onClick={() => setMode("note")}>
            {visit.notes ? "Edit note" : "Add note"}
          </button>
          <button type="button" className="menu-item" onClick={onWhy}>
            Why this stop?
          </button>
          {anchor && <p className="small muted">Unlock this stop to remove or move it.</p>}
        </div>
      )}

      {mode === "why-remove" && (
        <div className="why-remove">
          <p className="menu-title">Why remove {visit.name}?</p>
          <div className="toggles" role="group" aria-label="Reason">
            {REMOVE_REASONS.map((r) => (
              <button key={r.key} type="button" className="toggle" onClick={() => run(editor.remove(visit, r.key))}>
                {r.label}
              </button>
            ))}
          </div>
          <div className="menu-actions">
            <button type="button" className="secondary" onClick={() => run(editor.remove(visit))}>
              Skip
            </button>
            <button type="button" className="link" onClick={() => setMode("list")}>
              Cancel
            </button>
          </div>
        </div>
      )}

      {mode === "stay" && (
        <form
          className="menu-form"
          onSubmit={(e) => {
            e.preventDefault();
            run(editor.commit({ op: "set_duration", day, poi_id: visit.poi_id, minutes: stay }));
          }}
        >
          <label className="field" htmlFor={`${id}-stay`}>
            <span>Stay (minutes)</span>
          </label>
          <div className="inline">
            <input id={`${id}-stay`} type="number" min={5} max={600} step={5} value={stay} onChange={(e) => setStay(Number(e.target.value))} />
            <button type="submit" className="secondary">
              Save
            </button>
            <button type="button" className="link" onClick={() => setMode("list")}>
              Cancel
            </button>
          </div>
        </form>
      )}

      {mode === "move" && (
        <form
          className="menu-form"
          onSubmit={(e) => {
            e.preventDefault();
            run(editor.commit({ op: "move_stop", day, poi_id: visit.poi_id, to_day: toDay, to_index: toPos - 1 }));
          }}
        >
          <div className="field-row">
            <label className="field">
              <span>Day</span>
              <select
                value={toDay}
                onChange={(e) => {
                  setToDay(Number(e.target.value));
                  setToPos(1);
                }}
              >
                {itinerary.days.map((d) => (
                  <option key={d.day} value={d.day}>
                    Day {d.day}
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              <span>Position</span>
              <select value={toPos} onChange={(e) => setToPos(Number(e.target.value))}>
                {Array.from({ length: positions }, (_, i) => (
                  <option key={i} value={i + 1}>
                    {i + 1}
                    {i === positions - 1 ? " (last)" : ""}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <div className="menu-actions">
            <button type="submit" className="secondary">
              Move
            </button>
            <button type="button" className="link" onClick={() => setMode("list")}>
              Cancel
            </button>
          </div>
        </form>
      )}

      {mode === "note" && (
        <form
          className="menu-form"
          onSubmit={(e) => {
            e.preventDefault();
            run(editor.commit({ op: "set_note", day, poi_id: visit.poi_id, note }, { showDiff: false }));
          }}
        >
          <label className="field">
            <span>Note</span>
            <textarea rows={2} maxLength={300} value={note} onChange={(e) => setNote(e.target.value)} />
          </label>
          <div className="menu-actions">
            <button type="submit" className="secondary">
              Save note
            </button>
            <button type="button" className="link" onClick={() => setMode("list")}>
              Cancel
            </button>
          </div>
        </form>
      )}

      {problem && (
        <div className="problem" role="alert">
          <p>{problem.message}</p>
          {fixes.map((v) => {
            const target = itinerary.days.flatMap((d) => d.visits).find((x) => x.poi_id === v.poi_id);
            return target ? (
              <button key={v.poi_id} type="button" className="secondary" onClick={() => run(editor.remove(target))}>
                Remove {target.name}
              </button>
            ) : null;
          })}
        </div>
      )}
    </div>
  );
}
