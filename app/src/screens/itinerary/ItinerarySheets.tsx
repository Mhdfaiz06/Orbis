// Sheets of the Itinerary screen: what to do with a stop, replacement suggestions after a removal, and history.
import { Facts } from "../../ui/Facts";
import { useEffect, useState } from "react";
import { PlannerError } from "@shared/api";
import { changeLine, diffItineraries } from "@shared/editor/diff";
import type { Editor } from "@shared/editor/useEditor";
import { categoryLabel, duration } from "@shared/format";
import type { Itinerary, VersionInfo, Visit } from "@shared/types";
import { useTrip } from "../../state/TripContext";
import { ErrorLine, Spinner } from "../../ui/Feedback";
import { Skeleton } from "../../ui/Brand";
import { Sheet } from "../../ui/Sheet";
import { DURATIONS, moveToDay, setDuration } from "./editActions";
import PlaceDetails from "./PlaceDetails";

interface StopSheetProps {
  editor: Editor;
  itinerary: Itinerary;
  visit: Visit;
  day: number;
  index: number;
  onClose: () => void;
  /** Show the curated place details (capability `places`). */
  showPlace?: boolean;
}

/** Remove, Replace, Move to another day, Change how long. */
export function StopSheet({ editor, itinerary, visit, day, onClose, showPlace = false }: StopSheetProps) {
  const [view, setView] = useState<"menu" | "day" | "duration">("menu");
  const [minutes, setMinutes] = useState(visit.stay_minutes);
  const otherDays = itinerary.days.filter((d) => d.day !== day);

  /** Both remove the stop and then offer places that fit the gap (the editor opens the suggestions sheet);
   * "Leave it removed" there keeps the gap. Replace tells the planner why, which shapes the suggestions. */
  function remove(replace: boolean) {
    onClose();
    void editor.remove(visit, replace ? "other" : undefined);
  }

  return (
    <Sheet title={visit.name} onClose={onClose} testId="stop-sheet">
      {view === "menu" && (
        <div className="sheet-menu">
          <Facts
            className="muted small sheet-sub"
            items={[`Day ${day}`, <span className="mono">{visit.arrival} to {visit.departure}</span>, categoryLabel(visit.category)]}
          />
          {showPlace && <PlaceDetails poiId={visit.poi_id} date={itinerary.days.find((d) => d.day === day)?.date ?? itinerary.days[0].date} />}
          {visit.popular_with_travellers && (
            <p className="small" data-testid="stop-popular-why">
              Popular with travellers: people on past Orbis trips kept visiting {visit.name}, so the plan gave it a little more weight.
            </p>
          )}
          {visit.locked && <p className="small">This stop is locked, so it cannot be moved or removed.</p>}
          <button type="button" className="menu-item" onClick={() => remove(true)} disabled={visit.locked} data-testid="action-replace">
            Replace with another place
          </button>
          <button type="button" className="menu-item" onClick={() => remove(false)} disabled={visit.locked} data-testid="action-remove">
            Remove this stop
          </button>
          {otherDays.length > 0 && (
            <button type="button" className="menu-item" onClick={() => setView("day")} disabled={visit.locked} data-testid="action-move-day">
              Move to another day
            </button>
          )}
          <button type="button" className="menu-item" onClick={() => setView("duration")} data-testid="action-duration">
            Change how long ({duration(visit.stay_minutes)})
          </button>
        </div>
      )}

      {view === "day" && (
        <div className="stack">
          <p className="small">Move {visit.name} to the end of:</p>
          <div className="chips">
            {otherDays.map((d) => (
              <button
                key={d.day}
                type="button"
                className="chip"
                data-testid={`move-to-day-${d.day}`}
                onClick={() => {
                  onClose();
                  void moveToDay(editor, itinerary, day, visit.poi_id, visit.name, d.day);
                }}
              >
                Day {d.day}
              </button>
            ))}
          </div>
          <button type="button" className="button" onClick={() => setView("menu")}>
            Back
          </button>
        </div>
      )}

      {view === "duration" && (
        <div className="stack">
          <label className="field">
            <span>Time at {visit.name}</span>
            <select value={minutes} onChange={(e) => setMinutes(Number(e.target.value))} data-testid="duration-select">
              {[...new Set([...DURATIONS, visit.stay_minutes])].sort((a, b) => a - b).map((m) => (
                <option key={m} value={m}>
                  {duration(m)}
                </option>
              ))}
            </select>
          </label>
          <div className="row-actions">
            <button type="button" className="button" onClick={() => setView("menu")}>
              Back
            </button>
            <button
              type="button"
              className="button button-primary"
              disabled={minutes === visit.stay_minutes}
              data-testid="duration-save"
              onClick={() => {
                onClose();
                void setDuration(editor, day, visit.poi_id, visit.name, minutes);
              }}
            >
              Save
            </button>
          </div>
        </div>
      )}
    </Sheet>
  );
}

/** After a removal: places that fit the gap. "Leave it removed" keeps the gap. */
export function SuggestionsSheet({ editor }: { editor: Editor }) {
  const drawer = editor.drawer;
  if (!drawer) return null;
  return (
    <Sheet
      title={drawer.title}
      onClose={editor.closeDrawer}
      testId="suggestions-sheet"
      actions={
        <button type="button" className="button" onClick={editor.closeDrawer} data-testid="leave-removed">
          Leave it removed
        </button>
      }
    >
      {drawer.loading && <Skeleton label="Finding places that fit…" cards={2} lines={0} />}
      {!drawer.loading && drawer.items.length === 0 && <p className="muted">No other place fits this gap.</p>}
      <ul className="suggestions">
        {drawer.items.map((s) => (
          <li key={s.poi_id} className="suggestion" data-testid={`suggestion-${s.poi_id}`}>
            <div>
              <p className="stop-name">{s.name}</p>
              <p className="small muted">
                {categoryLabel(s.category)}
                {s.slot.arrival ? ` · ${s.slot.arrival}–${s.slot.departure}` : ""}
              </p>
              {s.reason && <p className="small">{s.reason}</p>}
              <ErrorLine text={drawer.problems[s.poi_id] ?? null} />
            </div>
            <button type="button" className="button button-small button-primary" disabled={editor.busy} onClick={async () => {
                if ((await editor.addSuggestion(s)).ok) editor.say(`Added ${s.name} to day ${s.slot.day}.`, "info", true);
              }}
              data-testid="add-suggestion"
            >
              Add
            </button>
          </li>
        ))}
      </ul>
    </Sheet>
  );
}

const SOURCE_LABEL: Record<VersionInfo["source"], string> = {
  plan: "Planned",
  user_edit: "Your change",
  monitor: "Suggested change applied",
  undo: "Undo",
  restore: "Restored",
};

/** Versions, newest first. Picking one shows what restoring it would change; Restore makes it the new head. */
export function HistorySheet({ editor, itinerary, readOnly, onClose }: { editor: Editor; itinerary: Itinerary; readOnly: boolean; onClose: () => void }) {
  const { backend } = useTrip();
  const [versions, setVersions] = useState<VersionInfo[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [picked, setPicked] = useState<{ version: number; lines: string[] } | null>(null);
  const [loading, setLoading] = useState<number | null>(null);

  useEffect(() => {
    backend
      .versions(itinerary.itinerary_id)
      .then((list) => setVersions([...list].sort((a, b) => b.version - a.version)))
      .catch((e: unknown) => setError(e instanceof PlannerError ? e.message : "History could not be loaded."));
  }, [backend, itinerary.itinerary_id, itinerary.version]);

  async function pick(version: number) {
    setLoading(version);
    setError(null);
    try {
      const old = await backend.itinerary(itinerary.itinerary_id, version);
      setPicked({ version, lines: diffItineraries(itinerary, old).map(changeLine) });
    } catch (e) {
      setError(e instanceof PlannerError ? e.message : "That version could not be loaded.");
    } finally {
      setLoading(null);
    }
  }

  return (
    <Sheet title="History" onClose={onClose} testId="history-sheet">
      {!versions && !error && <Skeleton label="Loading history…" lines={4} />}
      <ErrorLine text={error} />
      {versions && (
        <ol className="versions">
          {versions.map((v) => (
            <li key={v.version} className={v.version === itinerary.version ? "version current" : "version"} data-testid={`version-${v.version}`}>
              <button type="button" className="version-button" onClick={() => void pick(v.version)} disabled={v.version === itinerary.version}>
                <span className="version-title">
                  Version {v.version} · {SOURCE_LABEL[v.source] ?? v.source}
                  {v.version === itinerary.version ? " (now)" : ""}
                </span>
                <span className="small muted">{v.summary}</span>
              </button>
              {loading === v.version && <Spinner label="Loading…" />}
              {picked?.version === v.version && (
                <div className="version-preview" data-testid="version-preview">
                  {picked.lines.length === 0 ? (
                    <p className="small muted">Same stops and times as now.</p>
                  ) : (
                    <ul className="small">
                      {picked.lines.slice(0, 8).map((line) => (
                        <li key={line}>{line}</li>
                      ))}
                      {picked.lines.length > 8 && <li>and {picked.lines.length - 8} more changes</li>}
                    </ul>
                  )}
                  {!readOnly && (
                    <button
                      type="button"
                      className="button button-small button-primary"
                      disabled={editor.busy}
                      data-testid="restore-version"
                      onClick={async () => {
                        if (await editor.restore(v.version)) {
                          editor.say(`Restored version ${v.version}.`, "info", true);
                          onClose();
                        }
                      }}
                    >
                      Restore this version
                    </button>
                  )}
                </div>
              )}
            </li>
          ))}
        </ol>
      )}
    </Sheet>
  );
}
