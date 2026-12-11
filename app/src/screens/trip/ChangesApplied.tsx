// "Changes applied" (app/design.md 5): after a suggested change is applied, what changed in plain groups (Added,
// Removed, Moved, Re-timed) with Undo and OK; the changed stops pulse on the map for 10 s. An in-place panel, not a
// modal, so the snackbar's own Undo stays reachable.
import { useEffect, useMemo, useRef } from "react";
import { diffItineraries } from "@shared/editor/diff";
import type { Change, Itinerary } from "@shared/types";
import { useHome } from "../../home/HomeContext";

const GROUPS: { title: string; actions: Change["action"][] }[] = [
  { title: "Added", actions: ["added"] },
  { title: "Removed", actions: ["removed"] },
  { title: "Moved", actions: ["moved"] },
  { title: "Re-timed", actions: ["retimed", "resized"] },
];

export function ChangesApplied({ title, before, after, onUndo, onClose, busy }: {
  title: string;
  before: Itinerary;
  after: Itinerary;
  onUndo: () => void;
  onClose: () => void;
  busy: boolean;
}) {
  const changes = useMemo(() => diffItineraries(before, after), [before, after]);
  const home = useHome();
  const panel = useRef<HTMLElement>(null);
  useEffect(() => {
    // the panel opens where the person is looking, even when the sheet was scrolled further down
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    panel.current?.scrollIntoView({ block: "start", behavior: reduce ? "auto" : "smooth" });
  }, []);
  useEffect(() => {
    home?.showChanged(changes.filter((c) => c.action !== "removed").map((c) => c.poi_id));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [changes]);

  return (
    <section ref={panel} className="card changes-applied" role="status" aria-labelledby="changes-applied-title" data-testid="changes-applied">
      <div className="changes-applied-head">
        <h2 className="card-title" id="changes-applied-title">Changes applied</h2>
        <p className="changes-head small">{title}</p>
      </div>
      {changes.length === 0 && <p className="small muted">The plan is the same as before.</p>}
      {GROUPS.map((g) => {
        const items = changes.filter((c) => g.actions.includes(c.action));
        if (!items.length) return null;
        return (
          <section key={g.title} className="changes-group" data-testid={`changes-${g.title.toLowerCase()}`}>
            <h3 className="changes-group-title">{g.title}</h3>
            <ul className="plain-list">
              {items.map((c) => (
                <li key={`${c.action}-${c.poi_id}`} className={`changes-item is-${c.action}`}>
                  {itemText(c)}
                </li>
              ))}
            </ul>
          </section>
        );
      })}
      <div className="row-actions changes-actions">
        <button type="button" className="button button-text" onClick={onUndo} disabled={busy} data-testid="changes-undo">
          Undo
        </button>
        <button type="button" className="button" onClick={onClose} data-testid="changes-ok">
          OK
        </button>
      </div>
    </section>
  );
}

/** One line under its group head: the group already says what happened, so the line says to which stop and when. */
function itemText(c: Change): string {
  switch (c.action) {
    case "added":
      return `${c.name}, day ${c.day} at ${c.to}`;
    case "removed":
      return `${c.name}, day ${c.day}`;
    case "moved":
      return `${c.name}: ${c.from} to ${c.to}`;
    case "retimed":
      return `${c.name}: now ${c.to} (was ${c.from})`;
    case "resized":
      return `${c.name}: stay ${c.from} to ${c.to}`;
    default:
      return c.name;
  }
}
