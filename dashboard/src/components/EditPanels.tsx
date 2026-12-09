// Smaller edit-mode panels: the diff bar, the history drawer, the add-place search and the toast.
import { useEffect, useRef, useState } from "react";

import type { EditBackend } from "@shared/api";
import { changeLine, changeSummary, diffItineraries } from "@shared/editor/diff";
import type { DiffState, Editor, Toast } from "@shared/editor/useEditor";
import { categoryLabel } from "@shared/format";
import type { Itinerary, PoiSummary, VersionInfo } from "@shared/types";

export function DiffBar({ diff, itinerary, editor }: { diff: DiffState; itinerary: Itinerary; editor: Editor }) {
  const changes = diffItineraries(diff.before, itinerary);
  const [open, setOpen] = useState(false);

  return (
    <section className="diffbar" aria-label="What changed">
      <p className="diff-summary">{changeSummary(changes, diff.before, itinerary)}</p>
      <p className="small muted">The old route is the dashed grey line on the map.</p>
      {changes.length > 0 && (
        <button type="button" className="link" aria-expanded={open} onClick={() => setOpen(!open)}>
          {open ? "Hide details" : `Show ${changes.length} change${changes.length === 1 ? "" : "s"}`}
        </button>
      )}
      {open && (
        <ul className="change-list">
          {changes.map((c) => (
            <li key={`${c.action}-${c.poi_id}`}>{changeLine(c)}</li>
          ))}
        </ul>
      )}
      <div className="menu-actions">
        <button type="button" className="secondary" onClick={editor.keep}>
          Keep
        </button>
        <button type="button" className="secondary" disabled={editor.busy} onClick={editor.revert}>
          Revert
        </button>
      </div>
    </section>
  );
}

const SOURCE_LABELS: Record<VersionInfo["source"], string> = {
  plan: "Plan",
  user_edit: "Edit",
  monitor: "Monitor",
  undo: "Undo",
  restore: "Restore",
};

function clock(iso: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "" : d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
}

export function HistoryDrawer({
  backend,
  itinerary,
  editor,
  previewing,
  onPreview,
  onClose,
  simulate,
}: {
  backend: EditBackend;
  itinerary: Itinerary;
  editor: Editor;
  previewing: number | null;
  onPreview: (version: number | null) => void;
  onClose: () => void;
  simulate?: () => void;
}) {
  const [versions, setVersions] = useState<VersionInfo[] | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    backend
      .versions(itinerary.itinerary_id)
      .then((rows) => live && setVersions([...rows].sort((a, b) => b.version - a.version)))
      .catch(() => live && setProblem("Could not load the history."));
    return () => {
      live = false;
    };
  }, [backend, itinerary.itinerary_id, itinerary.version]);

  return (
    <section className="drawer" aria-label="History">
      <div className="drawer-head">
        <h2>History</h2>
        <button type="button" className="link" onClick={onClose}>
          Close
        </button>
      </div>
      {problem && <p className="problem-text">{problem}</p>}
      {!versions && !problem && <p className="muted">Loading versions</p>}
      {versions && (
        <ol className="versions">
          {versions.map((v) => {
            const head = v.version === itinerary.version;
            return (
              <li key={v.version} className={previewing === v.version ? "version on" : "version"}>
                <div>
                  <span className="num">v{v.version}</span> {v.summary}
                  <span className="small muted">
                    {" "}
                    · {SOURCE_LABELS[v.source] ?? v.source}
                    {clock(v.created_at) && <span className="num"> {clock(v.created_at)}</span>}
                    {head && " · current"}
                  </span>
                </div>
                {!head && (
                  <div className="menu-actions">
                    <button type="button" className="link" onClick={() => onPreview(previewing === v.version ? null : v.version)}>
                      {previewing === v.version ? "Stop preview" : "Preview"}
                    </button>
                    <button
                      type="button"
                      className="secondary small-btn"
                      disabled={editor.busy}
                      onClick={async () => {
                        if (await editor.restore(v.version)) {
                          onPreview(null);
                          editor.say(`Restored v${v.version}.`);
                        }
                      }}
                    >
                      Restore
                    </button>
                  </div>
                )}
              </li>
            );
          })}
        </ol>
      )}
      {simulate && (
        <div className="simulate">
          <p className="small muted">Offline example only:</p>
          <button type="button" className="secondary small-btn" onClick={simulate}>
            Simulate a change from another device
          </button>
        </div>
      )}
    </section>
  );
}

export function AddPlace({
  backend,
  itinerary,
  editor,
  onClose,
}: {
  backend: EditBackend;
  itinerary: Itinerary;
  editor: Editor;
  onClose: () => void;
}) {
  const [q, setQ] = useState("");
  const [results, setResults] = useState<PoiSummary[]>([]);
  const [searching, setSearching] = useState(false);
  const [problems, setProblems] = useState<Record<string, string>>({});
  const input = useRef<HTMLInputElement>(null);
  const inTrip = new Set(itinerary.days.flatMap((d) => d.visits.map((v) => v.poi_id)));

  useEffect(() => input.current?.focus(), []);

  useEffect(() => {
    const needle = q.trim();
    if (needle.length < 2) {
      setResults([]);
      return;
    }
    let live = true;
    setSearching(true);
    const timer = window.setTimeout(() => {
      backend
        .searchPois(itinerary.region, needle)
        .then((rows) => live && setResults(rows))
        .catch(() => live && setResults([]))
        .finally(() => live && setSearching(false));
    }, 200);
    return () => {
      live = false;
      window.clearTimeout(timer);
    };
  }, [q, backend, itinerary.region]);

  async function add(p: PoiSummary, day: number) {
    const result = await editor.commit({ op: "insert_stop", day, poi_id: p.poi_id, position: "best" });
    if (result.ok) {
      editor.say(`Added ${p.name} to day ${day}.`);
      setProblems((x) => ({ ...x, [p.poi_id]: "" }));
    } else {
      setProblems((x) => ({ ...x, [p.poi_id]: result.message }));
    }
  }

  return (
    <section className="drawer" aria-label="Add a place">
      <div className="drawer-head">
        <h2>Add a place</h2>
        <button type="button" className="link" onClick={onClose}>
          Close
        </button>
      </div>
      <label className="field">
        <span>Search places</span>
        <input ref={input} type="search" value={q} autoComplete="off" onChange={(e) => setQ(e.target.value)} />
      </label>
      {searching && <p className="small muted">Searching</p>}
      {!searching && q.trim().length >= 2 && results.length === 0 && <p className="small muted">No verified place matches.</p>}
      <ul className="search-results">
        {results.map((p) => (
          <li key={p.poi_id}>
            <div>
              <span className="card-name">{p.name}</span> <span className="small muted">{categoryLabel(p.category)}</span>
            </div>
            {inTrip.has(p.poi_id) ? (
              <p className="small muted">Already in the trip.</p>
            ) : (
              <div className="menu-actions">
                {itinerary.days.map((d) => (
                  <button key={d.day} type="button" className="secondary small-btn" disabled={editor.busy} onClick={() => add(p, d.day)}>
                    Add to day {d.day}
                  </button>
                ))}
              </div>
            )}
            {problems[p.poi_id] && (
              <p className="problem-text" role="alert">
                {problems[p.poi_id]}
              </p>
            )}
          </li>
        ))}
      </ul>
      <p className="small muted">A new place goes where it adds the least driving. Use &quot;Suggested here&quot; between two stops for ideas that fit that gap.</p>
    </section>
  );
}

export function ToastView({ toast, onUndo, onClose }: { toast: Toast; onUndo: () => void; onClose: () => void }) {
  return (
    <div className={toast.tone === "error" ? "toast error-toast" : "toast"} role={toast.tone === "error" ? "alert" : "status"}>
      <span>{toast.text}</span>
      {toast.undo && (
        <button type="button" className="toast-btn" onClick={onUndo}>
          Undo
        </button>
      )}
      <button type="button" className="toast-btn" aria-label="Dismiss" onClick={onClose}>
        Close
      </button>
    </div>
  );
}
