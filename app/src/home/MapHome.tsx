// The home screen IS the map (docs/webapp/5_MAPS_UX_PROMPT.md "Screen model"): the trip's day drawn full screen, a
// floating top bar (Where to? / clock / Live-Simulation / More) and a bottom sheet whose sections are the old screens
// (Plan, Itinerary, Trip, Group, More). Old routes (#/plan, #/trip, ...) open the matching section and become #/.
import { useCallback, useEffect, useMemo, useState, type CSSProperties, type Dispatch, type ReactNode, type SetStateAction } from "react";
import { tokens } from "@shared/tokens";
import { datePart, timePart } from "@shared/clock";
import type { FeatureName } from "@shared/types";
import MapView from "../map/MapView";
import type { MapPadding } from "../map/types";
import { Icon, OfflineIcon, TabIcon } from "../shell/icons";
import type { TabDef, TabId } from "../shell/routes";
import { useAppNow, useModeContext } from "../state/ModeContext";
import { VOICE_MAX_SPEED, startState } from "@shared/navigation";
import { useSimVehicle } from "../nav/useSimVehicle";
import ArrivalCard from "../nav/ArrivalCard";
import { useStopMode } from "../nav/stopMode";
import AlertBar from "../nav/AlertBar";
import { useAlerts } from "../nav/useAlerts";
import { whereAmI } from "../pwa/whereAmI";
import type { Alert, AlertAction } from "@shared/types";
import NavigationOverlay from "../nav/NavigationOverlay";
import { useNavigation } from "../nav/useNavigation";
import RerouteCard from "../nav/RerouteCard";
import RouteOverview from "../nav/RouteOverview";
import { useRerouteOffers } from "../nav/useRerouteOffers";
import { useVoice, voiceSupported } from "../nav/useVoice";
import { useWakeLock } from "../pwa/wakeLock";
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
  /** The weather chip: beside the search on phones, before the clock on wide screens. */
  weather?: ReactNode;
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

function MapHomeView({ tabs, section, onSection, snap, onSnap, online, simulation, demo, badges = {}, features, controls, weather, banner, overlay, children }: Props) {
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
  const stops = useMemo(() => (day ? stopsOf(day, home?.focus?.poiId ?? null, home?.changed ?? []) : []), [day, home?.focus?.poiId, home?.changed]);
  const route = useMemo(() => (day?.route && day.route.geometry.coordinates.length > 1 ? (day.route.geometry.coordinates as [number, number][]) : null), [day]);
  const summary = itinerary && day ? summaryOf(itinerary, day, datePart(now), timePart(now)) : null;

  // Start and navigation (spec 5): today's day, driven from the traveller's position.
  const { mode, simulator, simClock, setSimClock } = useModeContext();
  const clockSpeed = mode === "sim" && simClock ? simClock.clock.speed : 1;
  const today = itinerary?.days.find((d) => d.date === datePart(now)) ?? null;
  const [stopMode, setStopMode] = useStopMode();
  const markVisited = useCallback(
    (poiId: string, dayNo: number) => {
      void editor.commit({ op: "mark_status", day: dayNo, poi_id: poiId, status: "completed" }, { showDiff: false }).then((r) => {
        if (!r.ok) console.warn(`Could not record the visit to ${poiId}: ${r.message ?? "unknown error"}`);
      });
    },
    [editor],
  );
  const nav = useNavigation({ itinerary, day: today, mode, simulator, clockSpeed, stopMode, onArrived: markVisited });
  // Simulation: the parked or driving vehicle is "you are here" on the map (spec 8)
  const simCar = useSimVehicle(mode === "sim" && !nav.active ? simulator : null);
  const [homeNote, setHomeNote] = useState<string | null>(null);
  useEffect(() => {
    if (!homeNote) return;
    const t = window.setTimeout(() => setHomeNote(null), 4000);
    return () => window.clearTimeout(t);
  }, [homeNote]);
  const [panned, setPanned] = useState(false);
  const [recenterKey, setRecenterKey] = useState(0);
  const [voice, toggleVoice] = useVoice(nav);
  const reroute = useRerouteOffers(nav, today?.day ?? null);
  // Alerts (spec 9): conditions touching the trip, in the planning view and while navigating
  const { alerts, dismiss } = useAlerts(itinerary?.itinerary_id ?? null, !!features.alerts && !!itinerary);
  const circles = useMemo(
    () => alerts.map((a) => ({ id: a.id, lat: a.where.lat, lon: a.where.lon, radius_m: a.where.radius_m, colour: CIRCLE_COLOUR[a.kind] ?? tokens.color.teal, label: a.title })),
    [alerts],
  );
  const onAlert = async (a: Alert, action: AlertAction) => {
    if (action === "continue" || action === "wait") return dismiss(a.id);
    if (action === "reroute") {
      if (nav.active) reroute.manual();
      else setHomeNote("Start navigation to get a route around it.");
      return;
    }
    // replan: the rest of today from where you are, with Undo (consent: nothing changed before this tap)
    const here = await whereAmI(mode, simulator, itinerary?.itinerary_id);
    const result = await editor.commit({ op: "replan_from_here", ...(today ? { day: today.day } : {}), ...(here ? { start: here } : {}) });
    if (result.ok) {
      setHomeNote("Rest of today rebuilt from here.");
      if (nav.active) nav.rerouteNext();
      dismiss(a.id);
    } else setHomeNote(result.message ?? "Replan from here did not work.");
  };
  useWakeLock(nav.active); // keep the screen on while navigating (the app must stay in front)
  const start = features.navigation && itinerary && !nav.active ? startState(itinerary, datePart(now), timePart(now)) : null;
  const [overview, setOverview] = useState(false);
  const [routeNote, setRouteNote] = useState<string | null>(null);
  useEffect(() => {
    if (!routeNote) return;
    const t = window.setTimeout(() => setRouteNote(null), 5000);
    return () => window.clearTimeout(t);
  }, [routeNote]);
  const [overviewStops, setOverviewStops] = useState<{ id: string; lat: number; lon: number }[]>([]);
  useEffect(() => {
    if (!nav.active) setOverview(false);
  }, [nav.active]);
  const navStops = useMemo(() => (nav.active && today ? stopsOf(today, nav.leg?.to_poi_id ?? null) : stops), [nav.active, today, nav.leg?.to_poi_id, stops]);

  const choose = (id: TabId) => {
    onSection(id);
    // functional: a trip that finishes loading in the same moment must not leave the sheet lowered
    onSnap((s) => (SNAP_RANK[s] < SNAP_RANK[SECTION_SNAP[id]] ? SECTION_SNAP[id] : s));
  };

  return (
    <div
      className={`home${simulation ? " is-simulation" : ""}${nav.active ? " is-navigating" : ""}`}
      data-mode={simulation ? "sim" : "live"}
      data-snap={snap}
      data-testid="map-home"
      style={{ "--sheet-covered": `${covered.bottom}px` } as CSSProperties}
    >
      <div className="home-map">
        <MapView
          route={overview ? null : nav.active ? nav.progress?.remaining ?? nav.leg?.line ?? null : route}
          passed={nav.active ? (nav.preview && !nav.leg ? nav.preview.line : nav.progress?.passed ?? null) : null}
          stops={overview ? overviewStops.map((s, i) => ({ id: s.id, lat: s.lat, lon: s.lon, label: String(i + 1), title: `${i + 1}` })) : navStops}
          start={overview && nav.position ? { lat: nav.position.lat, lon: nav.position.lon } : itinerary?.start ?? null}
          colour={ROUTE_COLOUR}
          textColour={tokens.color["on-navy"]}
          mode={nav.active && !overview ? "navigate" : "overview"}
          position={nav.active ? nav.position : simCar}
          followMs={nav.active ? nav.fixMs : 1000}
          recenterKey={recenterKey}
          routeKey={nav.legKey}
          circles={circles}
          zoomOut={nav.active && mode === "sim" ? (clockSpeed >= 60 ? 2 : clockSpeed >= 10 ? 1 : 0) : 0}
          onUserPan={() => setPanned(true)}
          padding={nav.active ? { top: 120, right: 0, bottom: 96, left: 0 } : padding}
          fitKey={`${itinerary?.itinerary_id ?? "none"}:${itinerary?.version ?? 0}:${day?.day ?? 0}`}
          reducedMotion={reducedMotion}
          label={day ? `Map of day ${day.day}` : "Map"}
          onLongPress={
            mode === "sim" && simulator && !nav.active
              ? (lat, lon) =>
                  void simulator
                    .setVehicle({ lat, lon })
                    .then(() => setHomeNote(`Simulated location set to ${lat.toFixed(4)}, ${lon.toFixed(4)}.`))
                    .catch((e: unknown) => setHomeNote(e instanceof Error ? e.message : "The simulated location could not be set."))
              : undefined
          }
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
        {weather ? <div className="home-weather">{weather}</div> : null}
        <div className="home-top-end">
          {demo && (
            <span className="demo-badge" data-testid="demo-badge">
              Demo
            </span>
          )}
          {controls}
        </div>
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

      <AlertBar alerts={alerts} onAction={(a, x) => void onAlert(a, x)} onDismiss={dismiss} navigating={nav.active} />

      {start?.kind === "start" && (
        <button type="button" className="start-fab" onClick={() => void nav.start()} disabled={nav.starting} data-testid="start-trip" aria-label="Start navigation">
          {nav.starting ? <span className="spinner spinner-small" aria-hidden="true" /> : "Start"}
        </button>
      )}
      {start?.kind === "later" && (
        <span className="start-chip" data-testid="starts-chip">
          {start.label}
        </span>
      )}
      {homeNote && (
        <div className="nav-toast home-note" role="status" data-testid="sim-location-note">
          {homeNote}
        </div>
      )}
      {!nav.active && nav.error && (
        <p className="start-error banner banner-warn" role="alert">
          {nav.error}
        </p>
      )}

      {nav.active && (
        <NavigationOverlay
          nav={nav}
          now={timePart(now)}
          panned={panned}
          onRecenter={() => {
            setPanned(false);
            setRecenterKey((k) => k + 1);
          }}
          voice={voice && clockSpeed <= VOICE_MAX_SPEED}
          onVoice={toggleVoice}
          voiceSupported={voiceSupported()}
          voiceNote={mode === "sim" && clockSpeed > VOICE_MAX_SPEED ? `Voice is off above ${VOICE_MAX_SPEED}x.` : null}
          sim={mode === "sim" && simulator ? { speed: clockSpeed, paused: !!simClock?.clock.paused, setSpeed: (x) => void simulator.setClock({ speed: x, paused: false }).then((st) => setSimClock(st.clock)) } : null}
          onReroute={reroute.offer ? undefined : reroute.manual}
          onOverview={today && itinerary ? () => setOverview(true) : undefined}
        />
      )}
      {nav.active && nav.arrival && !nav.leg && !overview && ( /* the route overview, once opened, has the bottom of the screen */
        <ArrivalCard
          arrival={nav.arrival}
          now={timePart(now)}
          summary={nav.summary}
          simulated={mode === "sim"}
          stopMode={stopMode}
          onStopMode={
            mode === "sim"
              ? (m) => {
                  setStopMode(m);
                  window.setTimeout(() => void nav.resend(), 0);
                }
              : null
          }
          onNext={() => void nav.next()}
          onStay={() => void nav.stay(15)}
          onEnd={nav.end}
          onOverview={today && itinerary ? () => setOverview(true) : undefined}
        />
      )}
      {nav.active && overview && today && itinerary && (
        <RouteOverview
          itinerary={itinerary}
          day={today}
          nextId={nav.leg?.to_poi_id ?? null}
          onClose={() => setOverview(false)}
          onRerouted={() => {
            nav.resendAfterChange(); // once the new day has rendered: the car must not get the old order
            setRouteNote("Route changed. The drive follows the new order.");
          }}
          onPreview={setOverviewStops}
        />
      )}
      {nav.active && reroute.offer && (
        <RerouteCard offer={reroute.offer} busy={reroute.busy} onAccept={() => void reroute.accept()} onKeep={(auto) => void reroute.keep(auto)} />
      )}
      {nav.active && nav.notice && (
        <div className="nav-toast nav-notice nav-notice-start" role="status" data-testid="nav-notice">
          {nav.notice}
        </div>
      )}
      {nav.active && routeNote && (
        <div className="nav-toast nav-notice" role="status" data-testid="route-notice">
          {routeNote}
        </div>
      )}
      {nav.active && reroute.notice && (
        <div className="nav-toast nav-notice" role="status" data-testid="reroute-notice">
          {reroute.notice}
        </div>
      )}

      {!nav.active && <BottomSheet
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
                <p className="sheet-title">{EMPTY_HEAD[section].title}</p>
                <p className="small muted">{EMPTY_HEAD[section].line}</p>
              </>
            )}
          </div>
        }
      >
        <main className="content" id="main">
          {children}
        </main>
      </BottomSheet>}

      {!nav.active && (
        <nav className="dock on-navy" aria-label="Sections" data-testid="dock">
          {tabs.map((t) => (
            <button
              key={t.id}
              type="button"
              className="tab dock-item"
              aria-current={t.id === section ? "page" : undefined}
              onClick={() => choose(t.id)}
              data-testid={`tab-${t.id}`}
            >
              <span className="dock-pill">
                <TabIcon tab={t.id} />
              </span>
              {badges[t.id] && <span className="tab-dot" data-testid={`tab-dot-${t.id}`} aria-hidden="true" />}
              <span className="tab-label">
                {DOCK_LABEL[t.id]}
                {badges[t.id] && <span className="sr-only"> (new)</span>}
              </span>
            </button>
          ))}
        </nav>
      )}
    </div>
  );
}

/** The sheet's header before any trip exists: it names the section, so no screen repeats it in a heading. */
const EMPTY_HEAD: Record<TabId, { title: string; line: string }> = {
  plan: { title: "Plan a trip", line: "Tap Where to? and Orbis builds the days on this map." },
  itinerary: { title: "Your trip", line: "Plan a trip and its days appear here and on the map." },
  trip: { title: "Navigate", line: "Your next stop and the drive there, once a trip is planned." },
  group: { title: "Group trip", line: "Plan one trip together: everyone adds what they like." },
  more: { title: "Profile", line: "Your trips on this device, permissions and settings." },
};

/** app/design.md 4: the dock names the four places (Group shows only when the group feature is on). */
const DOCK_LABEL: Record<TabId, string> = { plan: "Explore", itinerary: "Trips", trip: "Navigate", group: "Group", more: "Profile" };

/** app/design.md 1.5 and 6: closures danger, advisories teal, weather and traffic warn. */
const CIRCLE_COLOUR: Record<string, string> = {
  weather: tokens.color.warn, closure: tokens.color.danger, traffic: tokens.color.warn, crowd: tokens.color.teal, hazard: tokens.color.danger,
};

/** The route is teal on a navy casing, planned and while navigating (app/design.md 1.5); the driven part is muted. */
const ROUTE_COLOUR = tokens.color.teal;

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
