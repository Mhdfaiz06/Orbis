// The arrival card (spec 9): at a stop the bottom of the map says where you are, how long the visit is planned for,
// when you leave (simulated time in Simulation) with a countdown, and offers Next / Stay +15 min / End trip. With
// "Ask me" the car never leaves by itself: once the planned time passes the card pulses "Time to leave". After the
// last stop it shows the trip summary.
import type { StopMode } from "@shared/navigation";
import { duration, toMinutes } from "@shared/format";
import { STOP_MODES } from "./stopMode";
import type { Arrival, TripSummary } from "./useNavigation";

interface Props {
  arrival: Arrival;
  /** App clock "HH:MM" (simulated in Simulation). */
  now: string;
  summary: TripSummary | null;
  simulated: boolean;
  stopMode: StopMode;
  onStopMode: ((m: StopMode) => void) | null;
  onNext: () => void;
  onStay: () => void;
  onEnd: () => void;
  /** Open the route overview (the card covers the bottom bar and its button while at a stop). */
  onOverview?: () => void;
}

export default function ArrivalCard({ arrival, now, summary, simulated, stopMode, onStopMode, onNext, onStay, onEnd, onOverview }: Props) {
  if (!arrival.next) {
    return (
      <section className="arrival-card" role="status" data-testid="arrival-card" data-last="true">
        <p className="arrival-title">Trip finished</p>
        <p className="small">
          Arrived at {arrival.name}
          {summary ? ` · ${summary.stops} stop${summary.stops === 1 ? "" : "s"} · ${summary.km} km · ${duration(Math.max(1, summary.minutes))}` : ""}
        </p>
        <div className="arrival-actions">
          <button type="button" className="button button-primary" onClick={onEnd} data-testid="arrival-end">
            End
          </button>
        </div>
      </section>
    );
  }
  const left = arrival.leaveAt ? toMinutes(arrival.leaveAt) - toMinutes(now) : null;
  const due = left !== null && left <= 0;
  const n = arrival.next;
  return (
    <section className={`arrival-card${due ? " is-due" : ""}`} role="status" data-testid="arrival-card">
      <p className="arrival-title">Arrived at {arrival.name}</p>
      <p className="small">
        {arrival.stayMin ? `Visit planned ${duration(arrival.stayMin)}` : "Visit"}
        {arrival.leaveAt && (
          <>
            {" · "}
            <span data-testid="arrival-leave">
              {due ? (arrival.waits ? "Time to leave" : "Leaving now") : `Leaves at ${arrival.leaveAt}${simulated ? " (simulated)" : ""} · in ${duration(left ?? 0)}`}
            </span>
          </>
        )}
      </p>
      <div className="arrival-actions">
        <button type="button" className="button button-primary" onClick={onNext} data-testid="arrival-next">
          Next: {n.name}
          {n.km !== null && n.min !== null ? ` (${n.km} km, ${duration(n.min)})` : ""}
        </button>
        <button type="button" className="button" onClick={onStay} data-testid="arrival-stay">
          Stay +15 min
        </button>
        <button type="button" className="button" onClick={onEnd} data-testid="arrival-end">
          End trip
        </button>
        {onOverview && (
          <button type="button" className="button button-text" onClick={onOverview} data-testid="arrival-overview">
            Rest of today
          </button>
        )}
      </div>
      {simulated && onStopMode && (
        <label className="small arrival-mode">
          At each stop{" "}
          <select value={stopMode} onChange={(e) => onStopMode(e.target.value as StopMode)} data-testid="stop-mode">
            {STOP_MODES.map((m) => (
              <option key={m.value} value={m.value}>
                {m.label}
              </option>
            ))}
          </select>
        </label>
      )}
    </section>
  );
}
