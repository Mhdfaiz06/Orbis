// Route overview while navigating (app/design.md 5): the rest of today in order with planned times, drawn on the map as
// dashed straight teal lines from the traveller through the remaining stops. Edit mode stages changes (Add place,
// Remove, Reorder) without touching the plan; the orange Reroute applies them together through the existing edit
// operations (remove_stop, insert_stop, reorder_day) and sends the new day to the drive. Nothing changes until then.
import { useEffect, useMemo, useState } from "react";
import type { Day, Itinerary, PoiSummary, Visit } from "@shared/types";
import { Icon } from "../shell/icons";
import { useTrip } from "../state/TripContext";

interface Props {
  itinerary: Itinerary;
  day: Day;
  /** The stop being driven to; earlier stops are behind the traveller and stay as they are. */
  nextId: string | null;
  onClose: () => void;
  /** After the plan changed: send the new rest of the day to the drive. */
  onRerouted: () => void;
  /** The remaining stops in their staged order (the map draws them). */
  onPreview: (stops: { id: string; lat: number; lon: number }[]) => void;
}

type Staged = { id: string; name: string; arrival: string | null; lat: number; lon: number; added: boolean };

export default function RouteOverview({ itinerary, day, nextId, onClose, onRerouted, onPreview }: Props) {
  const { editor, backend } = useTrip();
  const remaining = useMemo(() => remainingOf(day, nextId), [day, nextId]);
  const [order, setOrder] = useState<Staged[]>(() => remaining.map(stagedOf));
  const [removed, setRemoved] = useState<Visit[]>([]);
  const [editing, setEditing] = useState(false);
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<PoiSummary[]>([]);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  useEffect(() => onPreview(order.map((s) => ({ id: s.id, lat: s.lat, lon: s.lon }))), [order, onPreview]);

  useEffect(() => {
    const q = query.trim();
    if (q.length < 2) return setResults([]);
    let alive = true;
    const t = window.setTimeout(() => {
      void backend
        .searchPois(itinerary.region, q)
        .then((rows) => alive && setResults(rows.filter((r) => r.lat !== undefined && !inDay(itinerary, r.poi_id) && !order.some((s) => s.id === r.poi_id)).slice(0, 5)))
        .catch(() => alive && setResults([]));
    }, 250);
    return () => {
      alive = false;
      window.clearTimeout(t);
    };
  }, [query, backend, itinerary, order]);

  const changed = removed.length > 0 || order.some((s) => s.added) || order.map((s) => s.id).join() !== remaining.map((v) => v.poi_id).join();

  const move = (i: number, by: number) =>
    setOrder((list) => {
      const next = [...list];
      const [item] = next.splice(i, 1);
      next.splice(i + by, 0, item);
      return next;
    });
  const remove = (s: Staged) => {
    setOrder((list) => list.filter((x) => x.id !== s.id));
    const visit = remaining.find((v) => v.poi_id === s.id);
    if (visit) setRemoved((r) => [...r, visit]);
  };
  const add = (p: PoiSummary) => {
    setOrder((list) => [...list, { id: p.poi_id, name: p.name, arrival: null, lat: p.lat ?? 0, lon: p.lon ?? 0, added: true }]);
    setQuery("");
    setResults([]);
  };

  async function reroute() {
    setBusy(true);
    setProblem(null);
    try {
      for (const v of removed) {
        const r = await editor.commit({ op: "remove_stop", day: day.day, poi_id: v.poi_id });
        if (!r.ok) return setProblem(r.message ?? `${v.name} could not be removed.`);
      }
      for (const s of order.filter((x) => x.added)) {
        const r = await editor.commit({ op: "insert_stop", day: day.day, poi_id: s.id, position: "best" });
        if (!r.ok) return setProblem(r.message ?? `${s.name} does not fit today.`);
      }
      // Behind = every other stop of the day, from the staged list itself: the day can change while this is open (a
      // stop just reached is marked done), and a stop must never be listed twice or left out.
      const staged = order.map((s) => s.id);
      const behind = day.visits.map((v) => v.poi_id).filter((id) => !staged.includes(id) && !removed.some((x) => x.poi_id === id));
      const r = await editor.commit({ op: "reorder_day", day: day.day, order: [...behind, ...staged] });
      if (!r.ok) return setProblem(r.message ?? "This order does not fit today.");
      onRerouted(); // the map home says "Route changed" over the map (the snackbar is in the hidden sheet)
      onClose();
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="route-overview on-navy" role="dialog" aria-labelledby="route-overview-title" data-testid="route-overview">
      <div className="route-overview-head">
        <h2 id="route-overview-title">Rest of today</h2>
        <button type="button" className="button button-small" onClick={() => setEditing((e) => !e)} aria-pressed={editing} data-testid="route-edit">
          {editing ? "Done" : "Edit"}
        </button>
      </div>
      <ol className="route-list">
        {order.map((s, i) => (
          <li key={s.id} className={`route-stop${s.added ? " is-added" : ""}`} data-testid="route-stop">
            <span className="route-num" aria-hidden="true">
              {i + 1}
            </span>
            <span className="route-name">
              {s.name}
              <span className="route-eta mono">{s.added ? "new" : s.arrival}</span>
            </span>
            {editing && (
              <span className="route-tools">
                <button type="button" className="icon-button" onClick={() => move(i, -1)} disabled={i === 0} aria-label={`Move ${s.name} earlier`}>
                  <Icon name="navigate" size={16} />
                </button>
                <button type="button" className="icon-button route-down" onClick={() => move(i, 1)} disabled={i === order.length - 1} aria-label={`Move ${s.name} later`}>
                  <Icon name="navigate" size={16} />
                </button>
                <button type="button" className="button button-text route-remove" onClick={() => remove(s)} data-testid="route-remove">
                  Remove
                </button>
              </span>
            )}
          </li>
        ))}
        {order.length === 0 && <li className="route-empty">No stops left today.</li>}
      </ol>
      {editing && (
        <div className="route-add">
          <label className="field">
            <span>Add place</span>
            <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search a place near your route" data-testid="route-add-search" />
          </label>
          {results.length > 0 && (
            <ul className="plain-list route-results">
              {results.map((p) => (
                <li key={p.poi_id}>
                  <button type="button" className="button button-small" onClick={() => add(p)} data-testid="route-add-result">
                    Add {p.name}
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      {problem && (
        <p className="route-problem small" role="alert">
          {problem}
        </p>
      )}
      <div className="route-actions">
        <button type="button" className="button button-primary button-block" onClick={() => void reroute()} disabled={!changed || busy} data-testid="route-reroute">
          {busy ? "Rerouting…" : "Reroute"}
        </button>
        {!changed && <p className="small route-why">Change the order, remove or add a stop to reroute.</p>}
        <button type="button" className="button button-text" onClick={onClose} data-testid="route-close">
          Close
        </button>
      </div>
    </section>
  );
}

function remainingOf(day: Day, nextId: string | null): Visit[] {
  const planned = day.visits.filter((v) => (v.status ?? "planned") === "planned");
  const from = nextId ? planned.findIndex((v) => v.poi_id === nextId) : 0;
  return from < 0 ? planned : planned.slice(from);
}

function stagedOf(v: Visit): Staged {
  return { id: v.poi_id, name: v.name, arrival: v.arrival, lat: v.lat, lon: v.lon, added: false };
}

function inDay(itinerary: Itinerary, poiId: string): boolean {
  return itinerary.days.some((d) => d.visits.some((v) => v.poi_id === poiId));
}
