// 5.2 Itinerary: day tabs, a collapsible map, ordered stop cards, mobile editing (action sheet, drag handle with
// Move up / Move down as fallback), replacement suggestions, undo, history and restore. Editing rules live in
// shared/editor; this screen only calls them.
import {
  DndContext,
  KeyboardSensor,
  MouseSensor,
  TouchSensor,
  closestCenter,
  useSensor,
  useSensors,
  type DragEndEvent,
} from "@dnd-kit/core";
import { SortableContext, sortableKeyboardCoordinates, useSortable, verticalListSortingStrategy } from "@dnd-kit/sortable";
import { Suspense, lazy, useEffect, useState } from "react";
import { flushSync } from "react-dom";
import { changeSummary, diffItineraries } from "@shared/editor/diff";
import type { Editor } from "@shared/editor/useEditor";
import { categoryLabel, duration, longDate, rupees } from "@shared/format";
import type { Day, FeatureName, HourWeather, Itinerary, Visit } from "@shared/types";
import { SKY_ICON, hourAt, isWet, skyOfHour, skyText } from "@shared/weatherView";
import { Facts } from "../../ui/Facts";
import { CategoryIcon } from "../../ui/CategoryIcon";
import { Icon } from "../../shell/icons";
import { hrefFor } from "../../shell/routes";
import EmptyState from "../../shell/EmptyState";
import { useTrip } from "../../state/TripContext";
import { Illustration, Skeleton } from "../../ui/Brand";
import { useAppNow } from "../../state/ModeContext";
import { datePart, timePart } from "@shared/clock";
import { DiscoverCard } from "./Discover";
import { initialDay, isPastTrip, moveWithinDay, runEdit } from "./editActions";
import { HistorySheet, StopSheet, SuggestionsSheet } from "./ItinerarySheets";
const TripMap = lazy(() => import("./TripMap")); // only when the screen is used outside the map home
import { useHome } from "../../home/HomeContext";

type MapSize = "half" | "full" | "hidden";

export default function ItineraryScreen({ features }: { features?: Partial<Record<FeatureName, boolean>> }) {
  const trip = useTrip();
  const itinerary = trip.editor.itinerary;

  if (trip.status === "loading") {
    return (
      <>
        <h1 className="screen-title">Itinerary</h1>
        <Skeleton label="Opening your trip…" cards={3} lines={0} />
      </>
    );
  }

  if (trip.status === "missing" || trip.status === "error") {
    return (
      <>
        <h1 className="screen-title">Itinerary</h1>
        <section className="card empty-state" data-testid="trip-missing">
          <Illustration name="error" width={150} />
          <p className="empty-title">{trip.problem}</p>
          <div className="row-actions">
            {trip.status === "missing" && trip.openId && (
              <button type="button" className="button" onClick={() => trip.forget(trip.openId as string)} data-testid="forget-missing">
                Remove from My trips
              </button>
            )}
            {trip.status === "error" && trip.openId && (
              <button type="button" className="button" onClick={() => void trip.open(trip.openId as string)}>
                Try again
              </button>
            )}
            <a className="button button-primary" href={hrefFor("plan")}>
              Plan a trip
            </a>
          </div>
        </section>
      </>
    );
  }

  if (!itinerary) {
    return (
      <>
        <h1 className="screen-title">Itinerary</h1>
        <EmptyState title="No trip yet." body="Plan one to get started." action={{ label: "Plan a trip", href: hrefFor("plan") }} />
      </>
    );
  }

  return (
    <ItineraryView
      itinerary={itinerary}
      editor={trip.editor}
      title={trip.entry?.title ?? null}
      discover={!!features?.discover}
      placeSearch={!!features?.place_search}
      places={!!features?.places}
    />
  );
}

function ItineraryView({
  itinerary,
  editor,
  title,
  discover,
  placeSearch,
  places,
}: {
  itinerary: Itinerary;
  editor: Editor;
  title: string | null;
  discover: boolean;
  placeSearch: boolean;
  places: boolean;
}) {
  const nowIso = useAppNow(60000); // the app clock: simulator time in Simulation
  const today = datePart(nowIso);
  // On the map home the day is shared with the map; on its own the screen keeps it.
  const home = useHome();
  const [localDay, setLocalDay] = useState(() => initialDay(itinerary, today));
  const dayNumber = home?.day ?? localDay;
  const setDayNumber = (d: number) => {
    setLocalDay(d);
    home?.setDay(d);
  };
  const [mapSize, setMapSize] = useState<MapSize>("half");
  const [sheet, setSheetState] = useState<{ visit: Visit; day: number; index: number } | null>(null);
  const [history, setHistory] = useState(false);

  // app/design.md 7, "expand the same element": opening a stop, its card becomes the sheet in one shared-element
  // transition (View Transitions API); without it, or with reduced motion, the sheet simply opens. Closing is plain.
  const setSheet = (next: { visit: Visit; day: number; index: number } | null) => {
    if (!next) return setSheetState(null);
    const { visit } = next;
    const open = () => flushSync(() => setSheetState(next));
    const doc = document as Document & { startViewTransition?: (update: () => void) => { finished: Promise<void> } };
    const card = document.querySelector<HTMLElement>(`[data-testid="stop-${visit.poi_id}"] .stop-card`);
    if (!card || !doc.startViewTransition || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return open();
    card.style.setProperty("view-transition-name", "stop-focus");
    const t = doc.startViewTransition(() => {
      card.style.removeProperty("view-transition-name");
      open();
    });
    void t.finished.finally(() => card.style.removeProperty("view-transition-name"));
  };
  const readOnly = isPastTrip(itinerary, today);
  const day = itinerary.days.find((d) => d.day === dayNumber) ?? itinerary.days[0];
  const stops = itinerary.days.reduce((n, d) => n + d.visits.length, 0);
  const weather = useDayWeather(itinerary);

  useEffect(() => {
    if (!itinerary.days.some((d) => d.day === dayNumber)) setDayNumber(itinerary.days[0]?.day ?? 1);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [itinerary, dayNumber]);

  // A stop tapped on the map opens its sheet.
  useEffect(() => {
    if (!home?.focus) return;
    for (const d of itinerary.days) {
      const index = d.visits.findIndex((v) => v.poi_id === home.focus?.poiId);
      if (index >= 0) {
        setDayNumber(d.day);
        setSheet({ visit: d.visits[index], day: d.day, index });
        return;
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [home?.focus?.n]);

  return (
    <div className="itinerary" data-testid="itinerary">
      <div className="itinerary-head">
        <div>
          <h1 className="screen-title">{title ?? "Itinerary"}</h1>
          <Facts
            className="muted small trip-totals"
            data-testid="trip-totals"
            items={[
              `${stops} stops`,
              `${itinerary.days.length} ${itinerary.days.length === 1 ? "day" : "days"}`,
              `${duration(itinerary.totals.travel_minutes)} driving`,
              `${rupees(itinerary.totals.cost)} entry`,
            ]}
          />
        </div>
        <button type="button" className="button button-small" onClick={() => setHistory(true)} data-testid="open-history">
          History
        </button>
      </div>

      {readOnly && (
        <p className="banner" data-testid="read-only">
          This trip is over. You can look at it, but not change it.
        </p>
      )}
      {itinerary.warnings.length > 0 && (
        <ul className="banner banner-warn warnings" data-testid="warnings">
          {itinerary.warnings.map((w) => (
            <li key={w}>{w}</li>
          ))}
        </ul>
      )}

      <DiffBar editor={editor} itinerary={itinerary} />

      <div className="chip-row day-tabs" role="tablist" aria-label="Days">
        {itinerary.days.map((d) => (
          <button
            key={d.day}
            type="button"
            role="tab"
            className="chip"
            aria-selected={d.day === day.day}
            onClick={() => setDayNumber(d.day)}
            data-testid={`day-tab-${d.day}`}
          >
            Day {d.day} · {longDate(d.date)}
          </button>
        ))}
      </div>

      {!home && <section className={`map-panel map-${mapSize}`} aria-label="Map">
        {mapSize !== "hidden" && (
          <Suspense fallback={null}>
            <TripMap itinerary={itinerary} day={day} size={mapSize} />
          </Suspense>
        )}
        <div className="map-controls">
          {mapSize !== "full" && (
            <button type="button" className="button button-small" onClick={() => setMapSize("full")} data-testid="map-bigger">
              {mapSize === "hidden" ? "Show map" : "Bigger map"}
            </button>
          )}
          {mapSize === "full" && (
            <button type="button" className="button button-small" onClick={() => setMapSize("half")}>
              Smaller map
            </button>
          )}
          {mapSize !== "hidden" && (
            <button type="button" className="button button-small" onClick={() => setMapSize("hidden")} data-testid="map-hide">
              Hide map
            </button>
          )}
        </div>
      </section>}

      <DayList
        hours={weather[day.day] ?? null}
        nextId={day.date === today ? nextStopId(day, timePart(nowIso)) : null}
        day={day}
        editor={editor}
        readOnly={readOnly}
        onActions={(visit, index) => setSheet({ visit, day: day.day, index })}
      />

      {discover && !readOnly && <DiscoverCard itinerary={itinerary} editor={editor} day={day.day} placeSearch={placeSearch} />}

      {sheet && (
        <StopSheet
          editor={editor}
          itinerary={itinerary}
          visit={sheet.visit}
          day={sheet.day}
          index={sheet.index}
          showPlace={places}
          onClose={() => setSheet(null)}
        />
      )}
      {editor.drawer && <SuggestionsSheet editor={editor} />}
      {history && <HistorySheet editor={editor} itinerary={itinerary} readOnly={readOnly} onClose={() => setHistory(false)} />}
    </div>
  );
}

function DiffBar({ editor, itinerary }: { editor: Editor; itinerary: Itinerary }) {
  if (!editor.diff) return null;
  const changes = diffItineraries(editor.diff.before, itinerary);
  if (changes.length === 0) return null;
  return (
    <div className="banner diff-bar" data-testid="diff-bar">
      <span>{changeSummary(changes, editor.diff.before, itinerary)}</span>
      <div className="row-actions">
        <button type="button" className="button button-small" onClick={editor.keep}>
          Keep
        </button>
        <button type="button" className="button button-small" onClick={() => void editor.revert()} disabled={editor.busy}>
          Revert
        </button>
      </div>
    </div>
  );
}

/** The stop the day timeline marks "now" (app/design.md 5): the first planned stop not yet started by the app clock. */
function nextStopId(day: Day, time: string): string | null {
  return day.visits.find((v) => (v.status ?? "planned") === "planned" && v.departure > time)?.poi_id ?? null;
}

function DayList({ day, editor, readOnly, onActions, hours, nextId }: { day: Day; editor: Editor; readOnly: boolean; onActions: (visit: Visit, index: number) => void; hours: HourWeather[] | null; nextId: string | null }) {
  const sensors = useSensors(
    useSensor(MouseSensor, { activationConstraint: { distance: 6 } }),
    useSensor(TouchSensor, { activationConstraint: { delay: 250, tolerance: 8 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );
  const ids = day.visits.map((v) => v.poi_id);

  function onDragEnd(event: DragEndEvent) {
    const { active, over } = event;
    if (!over || active.id === over.id) return;
    const to = ids.indexOf(String(over.id));
    const visit = day.visits.find((v) => v.poi_id === active.id);
    if (visit && to >= 0) void moveWithinDay(editor, day.day, visit.poi_id, visit.name, to);
  }

  const last = day.visits[day.visits.length - 1];
  // spec 15 5.2: one stop's details open at a time (accordion)
  const [openId, setOpenId] = useState<string | null>(null);

  return (
    <section className="day-list" aria-label={`Day ${day.day}`} data-testid={`day-list-${day.day}`}>
      {/* the sheet's header already says the day's stops, hours and driving: this line adds only what it does not */}
      <Facts
        className="day-summary small muted"
        data-testid="day-totals"
        items={[`${rupees(day.totals.cost)} entry on day ${day.day}`, last && <>Ends at <span className="mono">{last.departure}</span></>]}
      />
      {day.visits.length === 0 && <p className="card muted">No stops on this day.</p>}
      <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={onDragEnd}>
        <SortableContext items={ids} strategy={verticalListSortingStrategy}>
          <ol className="stops">
            {day.visits.map((v, i) => (
              <StopCard
                key={v.poi_id}
                visit={v}
                index={i}
                day={day.day}
                count={day.visits.length}
                editor={editor}
                readOnly={readOnly}
                hour={hours ? hourAt(hours, v.arrival) : null}
                isNext={v.poi_id === nextId}
                onActions={() => onActions(v, i)}
                open={openId === v.poi_id}
                onToggle={() => setOpenId((o) => (o === v.poi_id ? null : v.poi_id))}
              />
            ))}
          </ol>
        </SortableContext>
      </DndContext>
    </section>
  );
}

interface CardProps {
  visit: Visit;
  index: number;
  day: number;
  count: number;
  editor: Editor;
  readOnly: boolean;
  hour: HourWeather | null;
  isNext: boolean;
  onActions: () => void;
  open?: boolean;
  onToggle?: () => void;
}

function StopCard({ visit, index, day, count, editor, readOnly, hour, isNext, onActions, open = false, onToggle }: CardProps) {
  const sortable = useSortable({ id: visit.poi_id, disabled: readOnly || visit.locked });
  const t = sortable.transform;
  const style = t ? { transform: `translate3d(${Math.round(t.x)}px, ${Math.round(t.y)}px, 0)`, transition: sortable.transition } : undefined;

  return (
    <li
      ref={sortable.setNodeRef}
      style={style}
      className={`stop${sortable.isDragging ? " dragging" : ""}${isNext ? " is-next" : ""}${visit.status === "completed" ? " is-visited" : ""}`}
      data-testid={`stop-${visit.poi_id}`}
    >
      {visit.travel_minutes > 0 && (
        <p className="leg small muted">
          {duration(visit.travel_minutes)} to get here ({visit.travel_km.toFixed(1)} km)
        </p>
      )}
      <div className="card stop-card">
        <span className="stop-number" aria-hidden="true">
          {visit.status === "completed" ? <Icon name="check" size={14} /> : index + 1}
        </span>
        {isNext && <span className="sr-only">Next stop. </span>}
        <div className="stop-main">
          <p className="stop-name" data-testid="stop-name">
            {visit.name}
          </p>
          <Facts
            className="stop-meta small"
            items={[
              <span className="mono">
                {visit.arrival} to {visit.departure}
              </span>,
              <>
                <CategoryIcon category={visit.category} />
                {categoryLabel(visit.category)}
              </>,
              duration(visit.stay_minutes),
              hour && <StopWeather hour={hour} />,
            ]}
          />
          <Facts
            className="stop-meta small muted"
            items={[
              visit.entry_cost_known ? (visit.entry_cost > 0 ? `${rupees(visit.entry_cost)} entry` : "Free entry") : "Entry fee not known",
              visit.popular_with_travellers && <span data-testid="stop-popular">Popular with travellers</span>,
              visit.locked && "Locked",
            ]}
          />
        </div>
        {!readOnly && (
          <div className="stop-tools">
            <button type="button" className="button button-small" onClick={onActions} aria-label={`Change ${visit.name}`} data-testid="stop-actions">
              Change
            </button>
            {!visit.locked && (
              <button
                type="button"
                className="drag-handle"
                aria-label={`Drag to reorder ${visit.name}`}
                {...sortable.attributes}
                {...sortable.listeners}
                ref={sortable.setActivatorNodeRef}
              >
                ⋮⋮
              </button>
            )}
          </div>
        )}
      </div>
      {onToggle && (
        <button type="button" className="link-button small details-toggle" aria-expanded={open} aria-controls={`details-${visit.poi_id}`} onClick={onToggle} data-testid="stop-details-toggle">
          {open ? "Hide details" : visit.reasons?.[0] ? `Why: ${visit.reasons[0].text}` : "Details"}
        </button>
      )}
      {open && <StopDetails visit={visit} day={day} editor={editor} readOnly={readOnly} onActions={onActions} />}
      {!readOnly && !visit.locked && count > 1 && (
        <div className="move-buttons">
          <button type="button" className="link-button small" disabled={index === 0 || editor.busy} onClick={() => void moveWithinDay(editor, day, visit.poi_id, visit.name, index - 1)} data-testid="move-up">
            Move up
          </button>
          <button type="button" className="link-button small" disabled={index === count - 1 || editor.busy} onClick={() => void moveWithinDay(editor, day, visit.poi_id, visit.name, index + 1)} data-testid="move-down">
            Move down
          </button>
        </div>
      )}
    </li>
  );
}

/** Each day's hourly weather from the conditions report (forecast, simulator or example data), refetched per version. */
function useDayWeather(itinerary: Itinerary): Record<number, HourWeather[]> {
  const { backend } = useTrip();
  const [byDay, setByDay] = useState<Record<number, HourWeather[]>>({});
  useEffect(() => {
    let alive = true;
    backend
      .conditions(itinerary.itinerary_id)
      .then((r) => alive && setByDay(Object.fromEntries(r.days.map((d) => [d.day, d.hours]))))
      .catch((e: unknown) => console.warn(`Stop weather not available: ${e instanceof Error ? e.message : String(e)}`));
    return () => {
      alive = false;
    };
  }, [backend, itinerary.itinerary_id, itinerary.version]);
  return byDay;
}

function StopWeather({ hour }: { hour: HourWeather }) {
  const sky = skyOfHour(hour);
  if (sky === "unknown") return null;
  const text = skyText(sky, hour.temp_c);
  return (
    <span className={`stop-weather${isWet(sky) ? " weather-wet" : ""}`} data-testid="stop-weather" data-sky={sky} title={`${text} when you arrive`}>
      <Icon name={SKY_ICON[sky]} size={14} />
      {text}
    </span>
  );
}

/** The stop's details in place (spec 15 5.2): its reasons, hours, crowd, entry cost, then Directions, Details and
 * Remove (with Undo). Real data only; a missing value says "Not available". */
function StopDetails({ visit, day, editor, readOnly, onActions }: { visit: Visit; day: number; editor: Editor; readOnly: boolean; onActions: () => void }) {
  const c = visit.conditions;
  const crowd = c?.flags.find((f) => f.code === "peak" || f.code === "quiet");
  return (
    <div className="stop-details card" id={`details-${visit.poi_id}`} data-testid="stop-details">
      {visit.reasons && visit.reasons.length > 0 && (
        <ul className="why-list small">
          {visit.reasons.map((r) => (
            <li key={r.kind + r.text}>{r.text}</li>
          ))}
        </ul>
      )}
      <dl className="detail-facts small">
        <div>
          <dt>Open</dt>
          <dd>{c?.opens && c?.closes ? `${c.opens} to ${c.closes}${c.hours_source === "estimate" ? " (estimated)" : ""}` : "Not available"}</dd>
        </div>
        <div>
          <dt>Crowd at {visit.arrival}</dt>
          <dd>{crowd ? `${crowd.code === "peak" ? "Usually busy" : "Usually quiet"}${crowd.source === "estimate" ? " (estimated)" : ""}` : "Not available"}</dd>
        </div>
        <div>
          <dt>Entry</dt>
          <dd>{visit.entry_cost_known ? (visit.entry_cost > 0 ? rupees(visit.entry_cost) : "Free") : "Not available"}</dd>
        </div>
      </dl>
      <div className="detail-actions">
        <a className="button button-small" href={`https://www.google.com/maps/dir/?api=1&destination=${visit.lat},${visit.lon}`} target="_blank" rel="noreferrer">
          Directions
        </a>
        <button type="button" className="button button-small" onClick={onActions} data-testid="stop-details-more">
          Details
        </button>
        {!readOnly && (
          <button type="button" className="link-button small danger-text" disabled={editor.busy} onClick={() => void runEdit(editor, { op: "remove_stop", day, poi_id: visit.poi_id }, `Removed ${visit.name}.`)} data-testid="stop-details-remove">
            Remove
          </button>
        )}
      </div>
    </div>
  );
}
