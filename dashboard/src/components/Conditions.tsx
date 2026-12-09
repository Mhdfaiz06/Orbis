// P6: the conditions strip (hourly weather per day) and the monitor's proposal banner
// (V1_FEATURES.md F2 and F3; V1_API_AND_DATA.md 2.5 and 3).
import { useState } from "react";
import { changeLine, changeSummary } from "@shared/editor/diff";
import { Est } from "../edit/Badges";
import type {
  ConditionsReport,
  Day,
  DayConditions,
  HourWeather,
  Itinerary,
  Proposal,
} from "@shared/types";

// Same thresholds as the backend rule of thumb (F2).
const RAIN_POP = 60;
const RAIN_MM = 1.0;
const FOG_M = 1000;

const wet = (h: HourWeather) =>
  (h.pop ?? 0) >= RAIN_POP || (h.mm ?? 0) >= RAIN_MM;
const foggy = (h: HourWeather) =>
  h.visibility_m !== null && h.visibility_m < FOG_M;

function shortDate(iso: string): string {
  const d = new Date(`${iso}T00:00:00`);
  return Number.isNaN(d.getTime())
    ? iso
    : d.toLocaleDateString("en-GB", {
        weekday: "short",
        day: "numeric",
        month: "short",
      });
}

/** "forecast" is shown plainly; everything else is marked as not a forecast. */
function sourceTag(source: string): string | null {
  if (source.includes("open-meteo"))
    return source.includes("climatology")
      ? "partly typical for the month"
      : null;
  if (source.includes("climatology")) return "typical for this month";
  if (source.includes("mock")) return "example data";
  return source;
}

function hourLabel(h: HourWeather): string {
  const parts = [`${String(h.hour).padStart(2, "0")}:00`];
  if (h.pop !== null) parts.push(`rain chance ${Math.round(h.pop)}%`);
  if (h.mm) parts.push(`${h.mm} mm`);
  if (foggy(h)) parts.push(`visibility ${h.visibility_m} m`);
  if (h.temp_c !== null) parts.push(`${Math.round(h.temp_c)} °C`);
  return parts.join(", ");
}

function DayStrip({ day }: { day: DayConditions }) {
  const tag = sourceTag(day.source);
  return (
    <div className="cond-day">
      <p className="cond-summary">
        <span className="cond-name">Day {day.day}</span>{" "}
        <span className="muted small">{shortDate(day.date)}</span>{" "}
        <span>{day.summary}</span> {tag && <Est>{tag}</Est>}
      </p>
      <ol className="hours" aria-label={`Day ${day.day} hourly weather`}>
        {day.hours.map((h) => {
          const cls = wet(h) ? "hour wet" : foggy(h) ? "hour fog" : "hour";
          return (
            <li
              key={h.hour}
              className={cls}
              title={hourLabel(h)}
              aria-label={hourLabel(h)}
            >
              <span className="hour-bar" aria-hidden="true">
                <span
                  className="hour-fill"
                  style={{
                    height: `${Math.max(4, Math.min(100, h.pop ?? 0))}%`,
                  }}
                />
              </span>
              <span className="hour-num num" aria-hidden="true">
                {h.hour % 2 === 0 ? String(h.hour).padStart(2, "0") : ""}
              </span>
            </li>
          );
        })}
      </ol>
    </div>
  );
}

export function ConditionsStrip({
  report,
  days,
  problem,
  checking,
  onCheck,
  simulate,
  closure,
}: {
  report: ConditionsReport | null;
  days: Day[];
  problem: string | null;
  checking: boolean;
  onCheck: () => void;
  /** Mock mode only: switch the made-up weather to the demo storm and back. */
  simulate?: { raining: boolean; toggle: () => void };
  /** Live backend only: report a stop closed; the agent answers with a proposal or a reason. */
  closure?: { stops: { poi_id: string; name: string }[]; onReport: (poiId: string, reason: string) => void };
}) {
  const wanted = new Set(days.map((d) => d.day));
  const shown = report?.days.filter((d) => wanted.has(d.day)) ?? [];

  return (
    <section className="conditions" aria-label="Weather and conditions">
      <div className="cond-head">
        <h2>Weather and conditions</h2>
        <div className="menu-actions">
          <button
            type="button"
            className="secondary small-btn"
            disabled={checking}
            onClick={onCheck}
          >
            {checking ? "Checking" : "Check now"}
          </button>
          {simulate && (
            <button
              type="button"
              className="secondary small-btn"
              disabled={checking}
              onClick={simulate.toggle}
            >
              {simulate.raining
                ? "Clear simulated rain"
                : "Simulate heavy rain"}
            </button>
          )}
        </div>
      </div>
      {problem && <p className="small muted">{problem}</p>}
      {closure && closure.stops.length > 0 && <ClosureForm {...closure} busy={checking} />}
      {!report && !problem && <p className="small muted">Loading conditions</p>}
      {shown.map((d) => (
        <DayStrip key={d.day} day={d} />
      ))}
      {report && (
        <p className="small muted cond-legend">
          Bars show the chance of rain per hour.{" "}
          <span className="key wet" aria-hidden="true" /> rain likely{" "}
          <span className="key fog" aria-hidden="true" /> mist
        </p>
      )}
      {report?.notes.map((n) => (
        <p key={n} className="small muted">
          {n}
        </p>
      ))}
    </section>
  );
}

function ClosureForm({
  stops,
  onReport,
  busy,
}: {
  stops: { poi_id: string; name: string }[];
  onReport: (poiId: string, reason: string) => void;
  busy: boolean;
}) {
  const [poiId, setPoiId] = useState(stops[0].poi_id);
  const [reason, setReason] = useState("");
  const chosen = stops.some((s) => s.poi_id === poiId) ? poiId : stops[0].poi_id;

  return (
    <form
      className="closure-form"
      aria-label="Report a closure"
      onSubmit={(e) => {
        e.preventDefault();
        onReport(chosen, reason.trim() || "Reported closed");
      }}
    >
      <label className="field">
        <span>Report a closure</span>
        <select value={chosen} onChange={(e) => setPoiId(e.target.value)}>
          {stops.map((s) => (
            <option key={s.poi_id} value={s.poi_id}>
              {s.name}
            </option>
          ))}
        </select>
      </label>
      <label className="field">
        <span>Reason</span>
        <input type="text" value={reason} maxLength={120} placeholder="Landslide, closed for the day" onChange={(e) => setReason(e.target.value)} />
      </label>
      <button type="submit" className="secondary small-btn" disabled={busy}>
        {busy ? "Asking the agent" : "Report closed"}
      </button>
    </form>
  );
}

/** The question the banner asks, from the proposal's change list. */
function question(p: Proposal): string {
  const removed = p.changes.filter((c) => c.action === "removed").length;
  const added = p.changes.filter((c) => c.action === "added").length;
  const moved = p.changes.filter((c) => c.action === "moved").length;
  const stops = (n: number) => `${n} stop${n === 1 ? "" : "s"}`;
  if (removed && added)
    return `Swap ${stops(removed)} for ${added} indoor ${added === 1 ? "place" : "places"}?`;
  if (moved && !removed) return `Move ${stops(moved)} out of the way?`;
  if (removed) return `Drop ${stops(removed)}?`;
  return "Apply the suggested change?";
}

export function ProposalBanner({
  proposal,
  itinerary,
  seeing,
  busy,
  onSee,
  onAccept,
  onDecline,
  onCheckAgain,
}: {
  proposal: Proposal;
  itinerary: Itinerary;
  seeing: boolean;
  busy: boolean;
  onSee: () => void;
  onAccept: () => void;
  onDecline: () => void;
  onCheckAgain: () => void;
}) {
  const stale = proposal.base_version !== itinerary.version;
  const delta = proposal.delta;

  return (
    <section
      className={proposal.severity === "high" ? "proposal high" : "proposal"}
      aria-label="Suggested change"
      role="region"
    >
      <p className="proposal-reason">
        {proposal.reason}. {question(proposal)}
      </p>
      <p className="small">{proposal.explanation}</p>
      <p className="small muted">Nothing changes unless you accept.</p>
      {proposal.explanation_source === "llm" && (
        <p className="small muted">
          Worded by an AI model from the facts above.
        </p>
      )}
      {!seeing && (
        <p className="small muted">
          {changeSummary(
            proposal.changes,
            itinerary,
            proposal.preview_itinerary,
          )}
          {delta.visits !== 0 &&
            `, ${delta.visits > 0 ? "+" : "−"}${Math.abs(delta.visits)} stop${Math.abs(delta.visits) === 1 ? "" : "s"}`}
        </p>
      )}
      {seeing && (
        <ul className="change-list">
          {proposal.changes.map((c) => (
            <li key={`${c.action}-${c.poi_id}`}>{changeLine(c)}</li>
          ))}
        </ul>
      )}
      {seeing && (
        <p className="small muted">
          The map shows the new route; the current one is the dashed grey line.
        </p>
      )}
      {stale ? (
        <div className="menu-actions">
          <p className="small muted">
            The plan changed since this was suggested.
          </p>
          <button
            type="button"
            className="secondary small-btn"
            disabled={busy}
            onClick={onCheckAgain}
          >
            Check again
          </button>
          <button
            type="button"
            className="link"
            disabled={busy}
            onClick={onDecline}
          >
            Dismiss
          </button>
        </div>
      ) : (
        <div className="menu-actions">
          <button
            type="button"
            className="secondary"
            aria-pressed={seeing}
            onClick={onSee}
          >
            {seeing ? "Hide changes" : "See changes"}
          </button>
          <button
            type="button"
            className="primary"
            disabled={busy}
            onClick={onAccept}
          >
            Accept
          </button>
          <button
            type="button"
            className="secondary"
            disabled={busy}
            onClick={onDecline}
          >
            Decline
          </button>
        </div>
      )}
      {proposal.expires_at && !stale && (
        <p className="small muted">Open until {expiry(proposal.expires_at)}.</p>
      )}
    </section>
  );
}

/** The trip is in local time (+05:30); show the time as sent, not in the browser zone. */
function expiry(iso: string): string {
  return /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/.test(iso)
    ? `${shortDate(iso.slice(0, 10))} ${iso.slice(11, 16)}`
    : iso;
}
