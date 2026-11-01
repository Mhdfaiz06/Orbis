import { useEffect, useRef } from "react";

import { dayColour, dayTextColour } from "../colours";

import {
  categoryLabel,
  dayVisitMinutes,
  duration,

  isEstimated,
  km,
  longDate,
  rupees,
  toMinutes,
} from "../format";
import type { Break, Day, Visit } from "../types";

interface Props {
  days: Day[];
  dayStart: string;
  dayEnd: string;
  focused: string | null;
  onFocus: (poiId: string) => void;
}

// A day ending this long before the requested end time gets a note.
const EARLY_END_MINUTES = 90;

type Row =
  | { kind: "start"; time: string }
  | { kind: "travel"; visit: Visit; estimated: boolean }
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

    rows.push({ kind: "travel", visit, estimated });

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

function entryText(visit: Visit): string {
  if (!visit.entry_cost_known) return "Entry fee not available";
  return visit.entry_cost > 0 ? `Entry ${rupees(visit.entry_cost)} per person` : "Free entry";
}

function shortReason(reason: string): string {
  const clean = reason.replace(/^Offline rule-based ranking:\s*/i, "").trim();
  return clean.length > 140 ? `${clean.slice(0, 137).trimEnd()}...` : clean;
}

function DayNote({ day, dayEnd }: { day: Day; dayEnd: string }) {
  const last = day.visits[day.visits.length - 1];

  if (!last) {
    return <p className="note">No stops fit this day.</p>;
  }

  if (toMinutes(last.departure) <= toMinutes(dayEnd) - EARLY_END_MINUTES) {
    return (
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

function StopCard({ visit, index, focused, onFocus }: { visit: Visit; index: number; focused: boolean; onFocus: () => void }) {
  const ref = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (focused) ref.current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [focused]);

  return (
    <li className={focused ? "row stop focused" : "row stop"}>
      <span className="node node-number" aria-hidden="true">
        {index + 1}
      </span>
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
          <span className="num">Stay {duration(visit.stay_minutes)}</span>
          <span className={visit.entry_cost_known ? "num" : "muted"}>{entryText(visit)}</span>
        </span>
        {visit.waiting_minutes > 0 && (
          <span className="card-wait num">Waits {duration(visit.waiting_minutes)} for opening</span>
        )}
        {visit.reason && <span className="card-reason">{shortReason(visit.reason)}</span>}
      </button>
    </li>
  );
}

function DayTimeline({ day, dayStart, dayEnd, focused, onFocus, heading }: Omit<Props, "days"> & { day: Day; heading: boolean }) {
  const visitMinutes = dayVisitMinutes(day);

  return (
    <section
      className="day"
      data-day={day.day}
      aria-label={`Day ${day.day}`}
      style={{ "--day-colour": dayColour(day.day), "--day-text": dayTextColour(day.day) } as React.CSSProperties}
    >
      {heading && (
        <h2 className="day-title">
          Day {day.day} <span className="muted">{longDate(day.date)}</span>
        </h2>
      )}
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
            case "travel":
              return (
                <li key={`t-${row.visit.poi_id}`} className="row travel">
                  <span className="num">
                    {duration(row.visit.travel_minutes)} · {km(row.visit.travel_km)} by car
                  </span>
                  {row.estimated && <span className="muted"> (estimated)</span>}
                </li>
              );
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
                  focused={focused === row.visit.poi_id}
                  onFocus={() => onFocus(row.visit.poi_id)}
                />
              );
          }
        })}
      </ol>
      <DayNote day={day} dayEnd={dayEnd} />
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

export function Timeline({ days, ...rest }: Props) {
  return (
    <div className="timelines">
      {days.map((day) => (
        <DayTimeline key={day.day} day={day} heading={days.length > 1} {...rest} />
      ))}
    </div>
  );
}
