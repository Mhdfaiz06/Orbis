import {
  closestCenter,
  DndContext,
  KeyboardSensor,
  PointerSensor,
  pointerWithin,
  useDroppable,
  useSensor,
  useSensors,
  type CollisionDetection,
  type DragEndEvent,
  type DragOverEvent,
} from "@dnd-kit/core";
import { SortableContext, sortableKeyboardCoordinates, verticalListSortingStrategy } from "@dnd-kit/sortable";
import { useEffect, useRef, useState } from "react";

import { dayColour, dayTextColour } from "@shared/colours";
import type { Editor } from "@shared/editor/useEditor";
import { dayVisitMinutes, duration, isEstimated, km, longDate, rupees, toMinutes } from "@shared/format";
import type { Break, Day, Itinerary, Recommendation, Visit } from "@shared/types";
import { StopCard } from "./StopCard";

interface Props {
  itinerary: Itinerary;
  days: Day[];
  dayStart: string;
  dayEnd: string;
  focused: string | null;
  onFocus: (poiId: string) => void;
  editMode?: boolean;
  editor?: Editor | null;
  recommended?: Recommendation[];
}

// A day ending this long before the requested end time gets a note.
const EARLY_END_MINUTES = 90;
// Wait this long after the pointer settles before asking the backend about a drop.
const PREVIEW_DEBOUNCE_MS = 250;

type Row =
  | { kind: "start"; time: string }
  | { kind: "travel"; visit: Visit; index: number; estimated: boolean }
  | { kind: "lunch"; brk: Break }
  | { kind: "stop"; visit: Visit; index: number };

/** Order the rows so lunch sits where it happens: before or after the drive into a stop. */
function rowsFor(day: Day, dayStart: string): Row[] {
  const lunch = day.breaks.find((b) => b.type === "lunch");
  const estimated = isEstimated(day.route?.source);
  // The scheduler leaves the start point at the day's start time.
  const rows: Row[] = [{ kind: "start", time: dayStart }];
  let lunchShown = !lunch;
  let previousEnd = toMinutes(dayStart);

  day.visits.forEach((visit, index) => {
    const arrive = toMinutes(visit.arrival);
    const driveStart = arrive - visit.waiting_minutes - visit.travel_minutes;

    if (!lunchShown && lunch && driveStart >= toMinutes(lunch.end)) {
      rows.push({ kind: "lunch", brk: lunch });
      lunchShown = true;
    }

    rows.push({ kind: "travel", visit, index, estimated });

    if (!lunchShown && lunch && previousEnd <= toMinutes(lunch.start) && arrive >= toMinutes(lunch.end)) {
      rows.push({ kind: "lunch", brk: lunch });
      lunchShown = true;
    }

    rows.push({ kind: "stop", visit, index });
    previousEnd = toMinutes(visit.departure);
  });

  if (!lunchShown && lunch && previousEnd <= toMinutes(lunch.start)) {
    rows.push({ kind: "lunch", brk: lunch });
  }

  return rows;
}

function DayNote({ day, dayEnd, onSuggest }: { day: Day; dayEnd: string; onSuggest?: () => void }) {
  const last = day.visits[day.visits.length - 1];

  if (!last) {
    return (
      <p className="note">
        No stops on this day.{" "}
        {onSuggest && (
          <button type="button" className="link" onClick={onSuggest}>
            Suggested here
          </button>
        )}
      </p>
    );
  }

  if (toMinutes(last.departure) <= toMinutes(dayEnd) - EARLY_END_MINUTES) {
    return onSuggest ? (
      <p className="note">
        Day {day.day} ends at <span className="num">{last.departure}</span>. Add something?{" "}
        <button type="button" className="link" onClick={onSuggest}>
          Suggested here
        </button>
      </p>
    ) : (
      <p className="note">
        Day {day.day} ends at <span className="num">{last.departure}</span>. The remaining places are too far from
        today&apos;s route.
      </p>
    );
  }

  if (day.visits.length < 3) {
    return <p className="note">Only {day.visits.length} stops fit this day.</p>;
  }

  return null;
}

interface DropTarget {
  poiId: string;
  fromDay: number;
  toDay: number;
  toIndex: number;
  /** Card the dragged stop would land before (null: end of the day). */
  beforeId: string | null;
}

export interface DragFeedback {
  state: "checking" | "ok" | "bad";
  text: string;
}

function DayTimeline({
  day,
  heading,
  dayStart,
  dayEnd,
  focused,
  onFocus,
  editMode,
  editor,
  itinerary,
  recommended,
  target,
}: Omit<Props, "days"> & { day: Day; heading: boolean; target: DropTarget | null }) {
  const visitMinutes = dayVisitMinutes(day);
  const droppable = useDroppable({ id: `day-${day.day}`, disabled: !editMode });
  const isTarget = target !== null && target.toDay === day.day;
  const suggest = editMode && editor ? (index: number, title: string) => editor.openGap(day.day, index, title) : undefined;

  return (
    <section
      ref={droppable.setNodeRef}
      className={isTarget && target.fromDay !== day.day ? "day drop-target" : "day"}
      data-day={day.day}
      aria-label={`Day ${day.day}`}
      style={{ "--day-colour": dayColour(day.day), "--day-text": dayTextColour(day.day) } as React.CSSProperties}
    >
      {heading && (
        <h2 className="day-title">
          Day {day.day} <span className="muted">{longDate(day.date)}</span>
        </h2>
      )}
      <SortableContext items={day.visits.map((v) => v.poi_id)} strategy={verticalListSortingStrategy}>
        <ol className="timeline">
          {rowsFor(day, dayStart).map((row, i) => {
            switch (row.kind) {
              case "start":
                return (
                  <li key="start" className="row start">
                    <span className="node" aria-hidden="true" />
                    <span>
                      Start: Munnar town <span className="num muted">{row.time}</span>
                    </span>
                  </li>
                );
              case "travel": {
                const prev = row.index === 0 ? "the start" : day.visits[row.index - 1].name;
                return (
                  <li key={`t-${row.visit.poi_id}`} className="row travel">
                    <span className="num">
                      {duration(row.visit.travel_minutes)} · {km(row.visit.travel_km)} by car
                    </span>
                    {row.estimated && <span className="muted"> (estimated)</span>}
                    {suggest && (
                      <button
                        type="button"
                        className="link gap-link"
                        aria-label={`Suggested places between ${prev} and ${row.visit.name}`}
                        onClick={() => suggest(row.index, `Between ${prev} and ${row.visit.name}`)}
                      >
                        Suggested here
                      </button>
                    )}
                  </li>
                );
              }
              case "lunch":
                return (
                  <li key={`lunch-${i}`} className="row lunch">
                    <span className="node node-break" aria-hidden="true" />
                    <span>
                      Lunch break{" "}
                      <span className="num">
                        {row.brk.start}–{row.brk.end}
                      </span>
                    </span>
                  </li>
                );
              case "stop":
                return (
                  <StopCard
                    key={row.visit.poi_id}
                    visit={row.visit}
                    index={row.index}
                    day={day.day}
                    itinerary={itinerary}
                    focused={focused === row.visit.poi_id}
                    onFocus={() => onFocus(row.visit.poi_id)}
                    editMode={Boolean(editMode)}
                    editor={editor ?? null}
                    why={recommended?.find((r) => r.poi_id === row.visit.poi_id)}
                    dropBefore={target !== null && target.fromDay !== day.day && target.beforeId === row.visit.poi_id}
                  />
                );
            }
          })}
          {isTarget && target.fromDay !== day.day && target.beforeId === null && <li className="row drop-end" aria-hidden="true" />}
        </ol>
      </SortableContext>
      <DayNote day={day} dayEnd={dayEnd} onSuggest={suggest ? () => suggest(day.visits.length, `At the end of day ${day.day}`) : undefined} />
      <dl className="day-totals">
        <div>
          <dt>Visit time</dt>
          <dd className="num">{duration(visitMinutes)}</dd>
        </div>
        <div>
          <dt>Travel time</dt>
          <dd className="num">{duration(day.totals.travel_minutes)}</dd>
        </div>
        <div>
          <dt>Known cost</dt>
          <dd className="num">{rupees(day.totals.cost)}</dd>
        </div>
      </dl>
    </section>
  );
}

/** Stops first; a day container only when the pointer is over no stop; nearest for the keyboard. */
const collision: CollisionDetection = (args) => {
  const within = pointerWithin(args);
  const stops = within.filter((c) => !String(c.id).startsWith("day-"));
  if (stops.length) return stops;
  if (within.length) return within;
  return closestCenter(args);
};

function signedMinutes(n: number): string {
  if (n === 0) return "no change";
  return `${n > 0 ? "+" : "−"}${duration(Math.abs(n))}`;
}

export function Timeline({ itinerary, days, editMode = false, editor = null, ...rest }: Props) {
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 6 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );
  const [target, setTarget] = useState<DropTarget | null>(null);
  const [feedback, setFeedback] = useState<DragFeedback | null>(null);
  const timer = useRef<number | undefined>(undefined);
  const request = useRef(0);
  const lastResult = useRef<{ key: string; ok: boolean; text: string } | null>(null);
  const clearFeedback = useRef<number | undefined>(undefined);

  useEffect(
    () => () => {
      window.clearTimeout(timer.current);
      window.clearTimeout(clearFeedback.current);
    },
    [],
  );

  const keyOf = (t: DropTarget) => `${t.poiId}>${t.toDay}:${t.toIndex}`;

  function targetFor(event: DragOverEvent | DragEndEvent): DropTarget | null {
    const { active, over } = event;
    if (!over) return null;
    const poiId = String(active.id);
    const from = itinerary.days.find((d) => d.visits.some((v) => v.poi_id === poiId));
    if (!from) return null;
    const fromIndex = from.visits.findIndex((v) => v.poi_id === poiId);
    const overId = String(over.id);

    if (overId.startsWith("day-")) {
      const toDay = Number(overId.slice(4));
      const dayVisits = itinerary.days.find((d) => d.day === toDay)?.visits ?? [];
      const toIndex = toDay === from.day ? dayVisits.length - 1 : dayVisits.length;
      if (toDay === from.day && toIndex === fromIndex) return null;
      return { poiId, fromDay: from.day, toDay, toIndex, beforeId: null };
    }

    const owner = itinerary.days.find((d) => d.visits.some((v) => v.poi_id === overId));
    if (!owner) return null;
    const toIndex = owner.visits.findIndex((v) => v.poi_id === overId);
    if (owner.day === from.day && toIndex === fromIndex) return null;
    return { poiId, fromDay: from.day, toDay: owner.day, toIndex, beforeId: overId };
  }

  function onDragOver(event: DragOverEvent) {
    const next = targetFor(event);
    setTarget(next);
    window.clearTimeout(timer.current);
    window.clearTimeout(clearFeedback.current);

    if (!next || !editor) {
      setFeedback(null);
      return;
    }

    setFeedback({ state: "checking", text: "Checking this slot" });
    const id = ++request.current;
    timer.current = window.setTimeout(async () => {
      const result = await editor.preview({ op: "move_stop", day: next.fromDay, poi_id: next.poiId, to_day: next.toDay, to_index: next.toIndex });
      if (id !== request.current) return;
      if (!result.ok) {
        lastResult.current = { key: keyOf(next), ok: false, text: result.message };
        setFeedback({ state: "bad", text: result.message });
      } else if (result.response) {
        const it = result.response.itinerary;
        const text = `Fits. Driving ${duration(it.totals.travel_minutes)} in total (${signedMinutes(result.response.delta.travel_minutes)}).`;
        lastResult.current = { key: keyOf(next), ok: true, text };
        setFeedback({ state: "ok", text });
      }
    }, PREVIEW_DEBOUNCE_MS);
  }

  function finish(text: DragFeedback | null) {
    setTarget(null);
    setFeedback(text);
    window.clearTimeout(clearFeedback.current);
    if (text) clearFeedback.current = window.setTimeout(() => setFeedback(null), 6000);
  }

  async function onDragEnd(event: DragEndEvent) {
    window.clearTimeout(timer.current);
    request.current++;
    const next = targetFor(event);

    if (!next || !editor) {
      finish(null);
      return;
    }

    const known = lastResult.current?.key === keyOf(next) ? lastResult.current : null;
    if (known && !known.ok) {
      // Known to break something: revert (nothing was changed) and say why.
      finish({ state: "bad", text: `Not moved. ${known.text}` });
      return;
    }

    setTarget(null);
    setFeedback({ state: "checking", text: "Moving" });
    const result = await editor.commit({ op: "move_stop", day: next.fromDay, poi_id: next.poiId, to_day: next.toDay, to_index: next.toIndex });
    finish(result.ok ? null : { state: "bad", text: `Not moved. ${result.message}` });
    // (a conflict shows the refresh banner; the drag itself is simply undone)
  }

  return (
    <DndContext
      sensors={sensors}
      collisionDetection={collision}
      onDragStart={() => {
        lastResult.current = null;
        setFeedback(null);
      }}
      onDragOver={onDragOver}
      onDragEnd={onDragEnd}
      onDragCancel={() => {
        window.clearTimeout(timer.current);
        request.current++;
        finish(null);
      }}
      accessibility={{
        screenReaderInstructions: {
          draggable: "To move a stop, press space or enter, use the arrow keys, then press space or enter again. Press escape to cancel.",
        },
      }}
    >
      <div className="timelines">
        {days.map((day) => (
          <DayTimeline
            key={day.day}
            day={day}
            heading={days.length > 1}
            itinerary={itinerary}
            editMode={editMode}
            editor={editor}
            target={target}
            {...rest}
          />
        ))}
      </div>
      {feedback && (
        <div className={`drag-status ${feedback.state}`} role="status" aria-live="polite">
          {feedback.state === "ok" && <span className="tick" aria-hidden="true" />}
          {feedback.text}
        </div>
      )}
    </DndContext>
  );
}
