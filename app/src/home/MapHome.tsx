// The home screen IS the map (docs/webapp/5_MAPS_UX_PROMPT.md "Screen model"): the trip's day drawn full screen, a
// floating top bar (Where to? / clock / Live-Simulation / More) and a bottom sheet whose sections are the old screens
// (Plan, Itinerary, Trip, Group, More). Old routes (#/plan, #/trip, ...) open the matching section and become #/.
import { useEffect, useMemo, useState, type CSSProperties, type Dispatch, type ReactNode, type SetStateAction } from "react";
import { dayColour, dayTextColour } from "@shared/colours";
import { datePart, timePart } from "@shared/clock";
import type { FeatureName } from "@shared/types";
import MapView from "../map/MapView";
import type { MapPadding } from "../map/types";
import { Icon, OfflineIcon, TabIcon } from "../shell/icons";
import type { TabDef, TabId } from "../shell/routes";
import { useAppNow } from "../state/ModeContext";
import { useTrip } from "../state/TripContext";
import BottomSheet from "./BottomSheet";
import "./home.css";
import { HomeProvider, useHome } from "./HomeContext";
import { stopsOf, summaryOf } from "./homeLogic";
import { SECTION_SNAP, SNAP_RANK, type Snap } from "./sheetLogic";


interface Props {
  tabs: TabDef[];
  section: TabId;
  onSection: (id: TabId) => void;
  snap: Snap;
  onSnap: Dispatch<SetStateAction<Snap>>;
  online: boolean;
  simulation: boolean;
  demo: boolean;
  badges?: Partial<Record<TabId, boolean>>;
  features: Record<FeatureName, boolean>;
  /** Clock chip, Live/Simulation pill. */
  controls: ReactNode;
  /** Under the top bar (mode warning). */
  banner: ReactNode;
  /** Floating over the map (Start button, reroute card, snackbars). */
  overlay?: ReactNode;
  children: ReactNode;
}

export default function MapHome(props: Props) {
  return (
    <HomeProvider>
      <MapHomeView {...props} />
    </HomeProvider>
  );
}

function MapHomeView({ tabs, section, onSection, snap, onSnap, online, simulation, demo, badges = {}, controls, banner, overlay, children }: Props) {
  const { editor, entry } = useTrip();
  const home = useHome();
  const itinerary = editor.itinerary;
  const now = useAppNow(15000);
  const [covered, setCovered] = useState({ bottom: 0, left: 0 });
  const reducedMotion = useReducedMotion();

  const day = useMemo(() => {
    if (!itinerary) return null;
    return itinerary.days.find((d) => d.day === home?.day) ?? itinerary.days.find((d) => d.date === datePart(now)) ?? itinerary.days[0] ?? null;
  }, [itinerary, home?.day, now]);

  const padding: MapPadding = { top: window.innerWidth < 720 ? 116 : 64, right: 0, bottom: covered.bottom, left: covered.left };
  const stops = useMemo(() => (day ? stopsOf(day, home?.focus?.poiId ?? null) : []), [day, home?.focus?.poiId]);
  const route = useMemo(() => (day?.route && day.route.geometry.coordinates.length > 1 ? (day.route.geometry.coordinates as [number, number][]) : null), [day]);
  const summary = itinerary && day ? summaryOf(itinerary, day, datePart(now), timePart(now)) : null;

  const choose = (id: TabId) => {
    onSection(id);
    // functional: a trip that finishes loading in the same moment must not leave the sheet lowered
    onSnap((s) => (SNAP_RANK[s] < SNAP_RANK[SECTION_SNAP[id]] ? SECTION_SNAP[id] : s));
  };

  return (
    <div
      className={`home${simulation ? " is-simulation" : ""}`}
      data-mode={simulation ? "sim" : "live"}
      data-testid="map-home"
      style={{ "--sheet-covered": `${covered.bottom}px` } as CSSProperties}
    >
      <div className="home-map">
        <MapView
          route={route}
          stops={stops}
          start={itinerary?.start ?? null}
          colour={day ? dayColour(day.day) : "#B8420F"}
          textColour={day ? dayTextColour(day.day) : "#1F2A1C"}
          mode="overview"
          padding={padding}
          fitKey={`${itinerary?.itinerary_id ?? "none"}:${itinerary?.version ?? 0}:${day?.day ?? 0}`}
          reducedMotion={reducedMotion}
          label={day ? `Map of day ${day.day}` : "Map"}
          onStopClick={(id) => {
            home?.focusStop(id);
            onSection("itinerary");
            onSnap((s) => (s === "peek" ? "half" : s));
          }}
        />
      </div>

      <header className="home-top">
        <button type="button" className="search-pill" onClick={() => choose("plan")} data-testid="search-pill" aria-label={itinerary ? "Plan a new trip" : "Where to? Plan a trip"}>
          <Icon name="search" size={18} />
          <span className="search-text">{itinerary ? entry?.title ?? "Your trip" : "Where to?"}</span>
        </button>
        <div className="home-top-end">
          {demo && (
            <span className="demo-badge" data-testid="demo-badge">
              Demo
            </span>
          )}
          {controls}
        </div>
        <button type="button" className="round-button" onClick={() => choose("more")} aria-label="More" data-testid="open-more">
          <TabIcon tab="more" />
        </button>
        <span className="sim-line" aria-hidden="true" />
      </header>

      <div className="home-banners">
        {banner}
        {!online && (
          <div className="offline-banner" role="status" data-testid="offline-banner">
            <OfflineIcon />
            <span>You are offline. Showing what is saved on this device.</span>
          </div>
        )}
      </div>

      {overlay}

      <BottomSheet
        snap={snap}
        onSnap={onSnap}
        onCovered={setCovered}
        summary={
          <div className="sheet-summary" data-testid="sheet-summary">
            {summary ? (
              <>
                <p className="sheet-title">{summary.title}</p>
                <p className="small muted">{summary.line}</p>
                {summary.next && (
                  <p className="small sheet-next" data-testid="sheet-next">
                    {summary.next}
                  </p>
                )}
              </>
            ) : (
              <>
                <p className="sheet-title">Plan a trip</p>
                <p className="small muted">Tap Where to? and Orbis builds the days on this map.</p>
              </>
            )}
            <nav className="sheet-tabs" aria-label="Sections">
              {tabs.map((t) => (
                <button
                  key={t.id}
                  type="button"
                  className="tab"
                  aria-current={t.id === section ? "page" : undefined}
                  onClick={() => choose(t.id)}
                  data-testid={`tab-${t.id}`}
                >
                  <TabIcon tab={t.id} />
                  {badges[t.id] && <span className="tab-dot" data-testid={`tab-dot-${t.id}`} aria-hidden="true" />}
                  <span className="tab-label">
                    {t.label}
                    {badges[t.id] && <span className="sr-only"> (new)</span>}
                  </span>
                </button>
              ))}
            </nav>
          </div>
        }
      >
        <main className="content" id="main">
          {children}
        </main>
      </BottomSheet>
    </div>
  );
}

function useReducedMotion(): boolean {
  const query = "(prefers-reduced-motion: reduce)";
  const [reduced, setReduced] = useState(() => window.matchMedia(query).matches);
  useEffect(() => {
    const mq = window.matchMedia(query);
    const on = () => setReduced(mq.matches);
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, []);
  return reduced;
}
