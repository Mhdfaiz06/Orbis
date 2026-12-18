// Spec 15 section 3: the first screen on every open. Returning travellers see their trips first; a new one sees one
// big way to start. The only filled button is the sticky "Plan a trip". Trips live on this device (myTrips.ts).
import { useMemo, useState, type ReactNode } from "react";
import { datePart } from "@shared/clock";
import { useAppNow } from "../../state/ModeContext";
import { useTrip } from "../../state/TripContext";
import type { TripEntry } from "../../state/myTrips";
import { dayOfTrip, groupTrips } from "../../logic/tripLists";
import { STEP_LABEL, type StepId } from "../../logic/appRoutes";
import { Snack, useFocusHeading } from "./widgets";
import { ClockChip, ModeToggle } from "../../shell/ModeToggle";

interface Props {
  draftStep: StepId | null;
  draftWhere: string | null;
  onPlan: () => void;
  onResume: () => void;
  onDiscardDraft: () => void;
  onOpen: (id: string) => void;
  onNavigate: (id: string) => void;
  onDuplicate: (entry: TripEntry) => void;
  onJoin: (code: string) => void;
  onDemo: () => void;
  onHow: () => void;
  onProfile: () => void;
  modeChip: boolean;
  snack: string | null;
  onSnackDone: () => void;
  /** Under the header: the mode warning (simulator not reachable), as on the map home. */
  banner?: ReactNode;
}

const greetingFor = (hhmm: string): string => {
  const h = Number(hhmm.slice(0, 2));
  return h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening";
};

export default function Launch(p: Props) {
  const trip = useTrip();
  const now = useAppNow(30000);
  const today = datePart(now);
  const groups = useMemo(() => groupTrips(trip.trips, today), [trip.trips, today]);
  const [deleted, setDeleted] = useState<TripEntry | null>(null);
  const [code, setCode] = useState("");
  const heading = useFocusHeading("launch");
  const empty = trip.trips.length === 0;

  const remove = (t: TripEntry) => {
    trip.remove(t.itinerary_id);
    setDeleted(t);
  };

  return (
    <div className="flow launch" data-testid="launch">
      <a className="skip-link" href="#launch-main">
        Skip to your trips
      </a>
      <header className="launch-top">
        <div>
          <p className="launch-brand">Orbis</p>
          <p className="small muted">{greetingFor(now.slice(11, 16))}</p>
        </div>
        <div className="launch-top-end">
          <ClockChip />
          {p.modeChip && <ModeToggle />}
          <button type="button" className="icon-button avatar-button" aria-label="Profile and settings" onClick={p.onProfile} data-testid="launch-profile">
            <svg viewBox="0 0 24 24" width="24" height="24" aria-hidden="true"><circle cx="12" cy="9" r="4" fill="none" stroke="currentColor" strokeWidth="2" /><path d="M4 21a8 8 0 0 1 16 0" fill="none" stroke="currentColor" strokeWidth="2" /></svg>
          </button>
        </div>
      </header>

      {p.banner}
      <main className="flow-body launch-body" id="launch-main">
        <h1 className="launch-title" tabIndex={-1} ref={heading}>
          {empty ? "Where in Kerala next?" : "Your trips"}
        </h1>

        {empty && !p.draftStep && (
          <section className="launch-empty" data-testid="launch-empty">
            <Illustration />
            <p>Tell us who is going and what you like. We build the day.</p>
          </section>
        )}

        {p.draftStep && (
          <section className="trip-card resume-card" data-testid="resume-card">
            <p className="trip-card-title">Resume your plan</p>
            <p className="small muted">
              {p.draftWhere ? `${p.draftWhere} · ` : ""}stopped at {STEP_LABEL[p.draftStep]}
            </p>
            <div className="trip-card-actions">
              <button type="button" className="button" onClick={p.onResume} data-testid="resume-plan">
                Resume your plan
              </button>
              <button type="button" className="link-button" onClick={p.onDiscardDraft} data-testid="discard-draft">
                Start again
              </button>
            </div>
          </section>
        )}

        {groups.current.map((t) => {
          const d = dayOfTrip(t, today);
          return (
            <section key={t.itinerary_id} className="trip-card current-card" data-testid="current-trip">
              <p className="small current-tag">Happening now</p>
              <p className="trip-card-title">{t.title}</p>
              {d && (
                <>
                  <p className="small muted">
                    Day {d.day} of {d.of}
                  </p>
                  <span className="trip-progress" aria-hidden="true">
                    <span style={{ transform: `scaleX(${d.day / d.of})` }} />
                  </span>
                </>
              )}
              <div className="trip-card-actions">
                <button type="button" className="button" onClick={() => p.onOpen(t.itinerary_id)} data-testid="continue-trip">
                  Continue
                </button>
                <button type="button" className="button button-quiet" onClick={() => p.onNavigate(t.itinerary_id)} data-testid="navigate-trip">
                  Navigate
                </button>
              </div>
            </section>
          );
        })}

        {groups.upcoming.length > 0 && <TripList title="Upcoming" trips={groups.upcoming} onOpen={p.onOpen} onDuplicate={p.onDuplicate} onRename={trip.rename} onDelete={remove} />}
        {groups.past.length > 0 && <TripList title="Past" past trips={groups.past} onOpen={p.onOpen} onDuplicate={p.onDuplicate} onRename={trip.rename} onDelete={remove} />}

        <section className="launch-more">
          <form
            className="join-form"
            onSubmit={(e) => {
              e.preventDefault();
              if (code.trim()) p.onJoin(code.trim());
            }}
          >
            <label htmlFor="join-code" className="field-label">
              Join a group trip
            </label>
            <div className="join-row">
              <input id="join-code" className="input" value={code} onChange={(e) => setCode(e.target.value.toUpperCase())} placeholder="Trip code" autoComplete="off" inputMode="text" data-testid="join-code" />
              <button type="submit" className="button" disabled={!code.trim()}>
                Join
              </button>
            </div>
          </form>
          <div className="launch-links">
            <button type="button" className="link-button" onClick={p.onDemo} data-testid="try-demo">
              Try the demo
            </button>
            <button type="button" className="link-button" onClick={p.onHow} data-testid="how-it-works">
              How it works
            </button>
          </div>
          <p className="small muted">Trips are kept on this device. There are no accounts yet.</p>
        </section>
      </main>

      <div className="flow-actions launch-actions">
        <button type="button" className="button button-primary flow-primary" onClick={p.onPlan} data-testid="plan-a-trip">
          Plan a trip
        </button>
      </div>

      {deleted && (
        <Snack
          text={`Deleted ${deleted.title}. It stays in the trash for 30 days.`}
          action="Undo"
          onAction={() => {
            trip.restore(deleted.itinerary_id);
            setDeleted(null);
          }}
          onDone={() => setDeleted(null)}
        />
      )}
      {!deleted && p.snack && <Snack text={p.snack} action="Resume" onAction={p.onResume} onDone={p.onSnackDone} />}
    </div>
  );
}

function TripList({ title, trips, past, onOpen, onDuplicate, onRename, onDelete }: { title: string; trips: TripEntry[]; past?: boolean; onOpen: (id: string) => void; onDuplicate: (t: TripEntry) => void; onRename: (id: string, title: string) => void; onDelete: (t: TripEntry) => void }) {
  const [menu, setMenu] = useState<string | null>(null);
  const [renaming, setRenaming] = useState<{ id: string; title: string } | null>(null);
  return (
    <section className="trip-list" aria-labelledby={`list-${title}`}>
      <h2 className="launch-h2" id={`list-${title}`}>
        {title}
      </h2>
      <ul>
        {trips.map((t) => (
          <li key={t.itinerary_id} className="trip-card trip-row" data-testid={`trip-${t.itinerary_id}`}>
            <button type="button" className="trip-row-main" onClick={() => onOpen(t.itinerary_id)}>
              <span className="trip-card-title">{t.title}</span>
              <span className="small muted">
                {t.region ? <span className="region-chip">{t.region.charAt(0).toUpperCase() + t.region.slice(1)}</span> : null}
                {t.stops !== undefined ? ` ${t.stops} stops` : ""}
                {t.kind === "group" ? " · group" : ""}
              </span>
            </button>
            <button type="button" className="icon-button" aria-label={`More for ${t.title}`} aria-expanded={menu === t.itinerary_id} onClick={() => setMenu(menu === t.itinerary_id ? null : t.itinerary_id)} data-testid={`trip-menu-${t.itinerary_id}`}>
              <svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true"><circle cx="5" cy="12" r="2" /><circle cx="12" cy="12" r="2" /><circle cx="19" cy="12" r="2" /></svg>
            </button>
            {menu === t.itinerary_id && (
              <div className="trip-menu" role="menu">
                <button type="button" role="menuitem" onClick={() => onOpen(t.itinerary_id)}>
                  Open
                </button>
                <button type="button" role="menuitem" onClick={() => onDuplicate(t)}>
                  {past ? "Plan again" : "Duplicate as new plan"}
                </button>
                <button type="button" role="menuitem" onClick={() => setRenaming({ id: t.itinerary_id, title: t.title })}>
                  Rename
                </button>
                <button type="button" role="menuitem" className="danger-text" onClick={() => onDelete(t)} data-testid={`trip-delete-${t.itinerary_id}`}>
                  Delete
                </button>
              </div>
            )}
            {renaming?.id === t.itinerary_id && (
              <form
                className="rename-form"
                onSubmit={(e) => {
                  e.preventDefault();
                  onRename(t.itinerary_id, renaming.title);
                  setRenaming(null);
                  setMenu(null);
                }}
              >
                <label className="field-label" htmlFor={`rename-${t.itinerary_id}`}>
                  Trip name
                </label>
                <input id={`rename-${t.itinerary_id}`} className="input" value={renaming.title} onChange={(e) => setRenaming({ ...renaming, title: e.target.value })} autoFocus />
                <button type="submit" className="button">
                  Save name
                </button>
              </form>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}

/** A small drawn scene: hills, a palm and the backwater line (no stock image). */
function Illustration() {
  return (
    <svg className="launch-art" viewBox="0 0 240 120" role="img" aria-label="Hills and backwaters">
      <path d="M0 92 Q40 40 80 80 T160 70 T240 84 V120 H0Z" className="art-hill-far" />
      <path d="M0 104 Q60 70 120 98 T240 96 V120 H0Z" className="art-hill" />
      <path d="M0 112 C60 104 120 118 240 108" className="art-water" fill="none" />
      <path d="M186 98 C186 80 190 66 196 54" className="art-trunk" fill="none" />
      <path d="M196 54 C186 48 176 50 170 58 M196 54 C204 46 214 46 220 52 M196 54 C194 44 188 38 180 36 M196 54 C202 44 210 40 218 42" className="art-leaf" fill="none" />
      <circle cx="54" cy="30" r="12" className="art-sun" />
    </svg>
  );
}
