// The home screen IS the map (docs/webapp/5_MAPS_UX_PROMPT.md "Screen model"): the trip's day drawn full screen, a
// floating top bar (Where to? / clock / Live-Simulation / More) and a bottom sheet whose sections are the old screens
// (Plan, Itinerary, Trip, Group, More). Old routes (#/plan, #/trip, ...) open the matching section and become #/.
import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties, type Dispatch, type ReactNode, type SetStateAction } from "react";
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
import type { Alert, AlertAction, Day } from "@shared/types";
import { clampPip, cornerPos, dockVisible, PIP_SIZE, scrollDirection, type Corner } from "../logic/dockPip";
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
  /** #/nav: start navigation once the trip is open (spec 15 section 2). */
  startNav?: boolean;
  /** Back to the Launch page (top-left Back). */
  onExit?: () => void;
  /** The search pill starts a new plan (the wizard). */
  onNewPlan?: () => void;
}

export default function MapHome(props: Props) {
  return (
    <HomeProvider>
      <MapHomeView {...props} />
    </HomeProvider>
  );
}

function MapHomeView({ tabs, section, onSection, snap, onSnap, online, simulation, demo, badges = {}, features, controls, weather, banner, overlay, children, startNav, onExit, onNewPlan }: Props) {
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

  // #/nav opens straight into navigation once today's plan can start (spec 15 section 2)
  const autoStarted = useRef(false);
  useEffect(() => {
    if (!startNav || autoStarted.current || nav.active || !start) return;
    autoStarted.current = true;
    if (start.kind === "start") void nav.start();
    else setHomeNote(start.kind === "later" ? `${start.label}. Navigation starts on the day of the trip.` : "Nothing to navigate today.");
  }, [startNav, start, nav]);
  // leaving navigation on #/nav goes back to the trip map, with a Resume chip for 10 s (spec 15 6.2)
  const wasNav = useRef(false);
  const [resumeChip, setResumeChip] = useState(false);
  useEffect(() => {
    if (nav.active) wasNav.current = true;
    else if (wasNav.current) {
      wasNav.current = false;
      if (window.location.hash === "#/nav") window.history.replaceState(window.history.state, "", "#/map");
      setResumeChip(true);
      const t = window.setTimeout(() => setResumeChip(false), 10000);
      return () => window.clearTimeout(t);
    }
  }, [nav.active]);

  // spec 15 5.3: at half or full the map shrinks into a live, draggable mini-map (same map instance, resized)
  const phone = usePhone();
  const [fullMap, setFullMap] = useState(false);
  const pip = phone && !nav.active && !fullMap && (snap === "half" || snap === "full");
  const [pipPos, setPipPos] = useState<{ x: number; y: number } | null>(null);
  const [pipMenu, setPipMenu] = useState(false);
  const pipInsets = { top: TOP_BAR_PX, bottom: covered.bottom, left: 0, right: 0 };
  const viewport = { width: window.innerWidth, height: window.innerHeight };
  const pipAt = clampPip(pipPos ?? { x: 0, y: 0 }, PIP_SIZE, viewport, pipInsets);
  const pipDrag = useRef<{ dx: number; dy: number; x0: number; y0: number; moved: boolean } | null>(null);
  const beforeFull = useRef<Snap>("half");
  const openFull = () => {
    beforeFull.current = snap;
    setFullMap(true);
    bump();
  };
  const closeFull = () => {
    setFullMap(false);
    onSnap(beforeFull.current === "peek" ? "half" : beforeFull.current);
  };

  // spec 15 6.1: the dock hides after 3 s without interaction on the full-screen map and while the sheet's content
  // scrolls down; the grab pill, a tap on the map, focus or a drag up brings it back
  const [lastTouch, setLastTouch] = useState(() => Date.now());
  const [tick, setTick] = useState(0);
  const [scrollDown, setScrollDown] = useState(false);
  // any interaction shows the dock again until the next scroll down or 3 s idle on the full map
  const bump = useCallback(() => {
    setLastTouch(Date.now());
    setScrollDown(false);
  }, []);
  const [pinned, setPinned] = useState(false);
  useEffect(() => {
    if (!fullMap) return;
    const id = window.setInterval(() => setTick((n) => n + 1), 500);
    return () => window.clearInterval(id);
  }, [fullMap]);
  useEffect(() => {
    const body = document.querySelector(".sheet-body");
    if (!body) return;
    let prev = body.scrollTop;
    // only the traveller's own scrolling hides the dock (wheel, touch, keys), not a focus moving into view
    let userAt = 0;
    const mark = () => (userAt = Date.now());
    body.addEventListener("wheel", mark, { passive: true });
    body.addEventListener("touchmove", mark, { passive: true });
    body.addEventListener("keydown", mark);
    const on = () => {
      const y = body.scrollTop;
      if (Date.now() - userAt > 800 && y > 0) {
        prev = y;
        return;
      }
      if (y <= 0) setScrollDown(false);
      else if (Math.abs(y - prev) >= 8) setScrollDown(scrollDirection(prev, y, "up") === "down");
      else return; // a small move changes nothing (and does not undo a tap on the grab pill)
      prev = y;
    };
    body.addEventListener("scroll", on, { passive: true });
    return () => {
      body.removeEventListener("scroll", on);
      body.removeEventListener("wheel", mark);
      body.removeEventListener("touchmove", mark);
      body.removeEventListener("keydown", mark);
    };
  }, [section, snap]);
  useEffect(() => {
    const check = () => {
      const a = document.activeElement as HTMLElement | null;
      setPinned(!!a && (a.matches("input, textarea, select") || !!a.closest(".dock")) || document.body.classList.contains("sheet-open"));
    };
    document.addEventListener("focusin", check);
    document.addEventListener("focusout", check);
    return () => {
      document.removeEventListener("focusin", check);
      document.removeEventListener("focusout", check);
    };
  }, []);
  void tick;
  const dockShown = dockVisible({ autoHide: fullMap, idleMs: Date.now() - lastTouch, scrolledDown: scrollDown && !fullMap, pinned });

  const choose = (id: TabId) => {
    onSection(id);
    // functional: a trip that finishes loading in the same moment must not leave the sheet lowered
    onSnap((s) => (SNAP_RANK[s] < SNAP_RANK[SECTION_SNAP[id]] ? SECTION_SNAP[id] : s));
  };

  return (
    <div
      className={`home${simulation ? " is-simulation" : ""}${nav.active ? " is-navigating" : ""}${fullMap ? " is-fullmap" : ""}${pip ? " is-pip" : ""}`}
      data-mode={simulation ? "sim" : "live"}
      data-snap={snap}
      data-testid="map-home"
      style={{ "--sheet-covered": `${covered.bottom}px` } as CSSProperties}
    >
      <div
        className="home-map"
        style={pip ? { left: pipAt.x, top: pipAt.y, width: PIP_SIZE.width, height: PIP_SIZE.height } : undefined}
        role={pip ? "region" : undefined}
        aria-label={pip ? "Mini-map of the day" : undefined}
        data-testid="home-map"
        onPointerDown={fullMap ? bump : undefined}
      >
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
          padding={nav.active ? { top: 120, right: 0, bottom: 96, left: 0 } : pip ? { top: 12, right: 12, bottom: 12, left: 12 } : fullMap ? { top: 120, right: 0, bottom: 72, left: 0 } : padding}
          fitKey={`${itinerary?.itinerary_id ?? "none"}:${itinerary?.version ?? 0}:${day?.day ?? 0}:${pip ? "pip" : fullMap ? "full" : "main"}`}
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
            setFullMap(false);
            home?.focusStop(id);
            onSection("itinerary");
            onSnap((s) => (s === "peek" ? "half" : s));
          }}
        />
        {pip && (
          <>
            <div
              className="pip-drag"
              data-testid="pip"
              onPointerDown={(e) => {
                (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
                pipDrag.current = { dx: e.clientX - pipAt.x, dy: e.clientY - pipAt.y, x0: e.clientX, y0: e.clientY, moved: false };
              }}
              onPointerMove={(e) => {
                const d = pipDrag.current;
                if (!d) return;
                if (Math.abs(e.clientX - d.x0) + Math.abs(e.clientY - d.y0) > 6) d.moved = true;
                if (d.moved) setPipPos(clampPip({ x: e.clientX - d.dx, y: e.clientY - d.dy }, PIP_SIZE, viewport, pipInsets));
              }}
              onPointerUp={() => {
                const d = pipDrag.current;
                pipDrag.current = null;
                if (d && !d.moved) openFull();
              }}
              onPointerCancel={() => (pipDrag.current = null)}
            />
            <button type="button" className="pip-button pip-expand" aria-label="Full-screen map" onClick={openFull} data-testid="pip-expand">
              <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" /></svg>
            </button>
            <button type="button" className="pip-button pip-menu-button" aria-label="Move mini-map" aria-expanded={pipMenu} onClick={() => setPipMenu((m) => !m)} data-testid="pip-menu">
              <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><circle cx="6" cy="12" r="1.8" /><circle cx="12" cy="12" r="1.8" /><circle cx="18" cy="12" r="1.8" /></svg>
            </button>
          </>
        )}
      </div>
      {pip && pipMenu && (
        <div className="pip-menu" role="menu" aria-label="Move mini-map" style={{ left: Math.min(pipAt.x, viewport.width - 200), top: pipAt.y + PIP_SIZE.height + 8 }}>
          {(["top-left", "top-right", "bottom-left", "bottom-right"] as Corner[]).map((c) => (
            <button key={c} type="button" role="menuitem" onClick={() => {
              setPipPos(cornerPos(c, PIP_SIZE, viewport, pipInsets));
              setPipMenu(false);
            }} data-testid={`pip-${c}`}>
              {CORNER_LABEL[c]}
            </button>
          ))}
        </div>
      )}
      {fullMap && (
        <button type="button" className="full-back-chip" onClick={closeFull} data-testid="back-to-details">
          Back to details
        </button>
      )}
      {!pip && !fullMap && !nav.active && phone && (
        <button type="button" className="map-full-button" aria-label="Full-screen map" onClick={openFull} data-testid="map-full">
          <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true"><path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" /></svg>
        </button>
      )}
      {resumeChip && !nav.active && start?.kind === "start" && (
        <button type="button" className="full-back-chip resume-nav-chip" onClick={() => void nav.start()} data-testid="resume-nav">
          Resume navigation
        </button>
      )}

      <header className="home-top">
        {onExit && (
          <button type="button" className="icon-button home-back" onClick={onExit} aria-label="Back to home" data-testid="home-back">
            <svg viewBox="0 0 24 24" width="24" height="24" aria-hidden="true"><path d="M15 5l-7 7 7 7" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" /></svg>
          </button>
        )}
        <button type="button" className="search-pill" onClick={() => (onNewPlan ? onNewPlan() : choose("plan"))} data-testid="search-pill" aria-label={itinerary ? "Plan a new trip" : "Where to? Plan a trip"}>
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
                {day && day.visits.length > 0 && <DayStrip day={day} nowTime={datePart(now) === day.date ? timePart(now) : null} />}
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

      {!nav.active && !dockShown && (
        <button type="button" className="grab-pill" aria-label="Show menu" onClick={bump} onFocus={bump} data-testid="grab-pill">
          <span aria-hidden="true" />
        </button>
      )}
      {!nav.active && (
        <nav
          className={`dock on-navy${dockShown ? "" : " is-hidden"}${fullMap ? " is-low" : ""}`}
          aria-label="Sections"
          data-testid="dock"
          aria-hidden={dockShown ? undefined : true}
          {...(dockShown ? {} : { inert: "" })}
          onFocus={bump}
          onPointerDown={bump}
        >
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

const TOP_BAR_PX = 116;

const CORNER_LABEL: Record<Corner, string> = { "top-left": "Top left", "top-right": "Top right", "bottom-left": "Bottom left", "bottom-right": "Bottom right" };

function usePhone(): boolean {
  const query = "(max-width: 1023px)";
  const [phone, setPhone] = useState(() => window.matchMedia(query).matches);
  useEffect(() => {
    const mq = window.matchMedia(query);
    const on = () => setPhone(mq.matches);
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, []);
  return phone;
}

const CATEGORY_TOKEN: Record<string, string> = {
  nature: "sage", viewpoint: "teal", historical: "orange-deep", religious: "orange", museum: "navy-soft", wildlife: "sage-deep",
  adventure: "teal-deep", shopping: "warn", beach: "teal", leisure: "sage",
};

/** Spec 15 5.1: one dot per stop in its category colour, segments sized by travel time, the next stop ringed, a now
 * marker; then stops, hours on the road and entry cost as pills. */
function DayStrip({ day, nowTime }: { day: Day; nowTime: string | null }) {
  const t = (hhmm: string) => Number(hhmm.slice(0, 2)) * 60 + Number(hhmm.slice(3, 5));
  const nextIndex = nowTime ? day.visits.findIndex((v) => t(v.arrival) >= t(nowTime)) : -1;
  const first = day.visits[0];
  const last = day.visits[day.visits.length - 1];
  const span = Math.max(1, t(last.departure) - t(first.arrival) + first.travel_minutes);
  const nowAt = nowTime ? (t(nowTime) - (t(first.arrival) - first.travel_minutes)) / span : null;
  return (
    <div className="day-strip" data-testid="day-strip">
      <div className="day-strip-bar" aria-hidden="true">
        {day.visits.map((v, i) => (
          <span key={v.poi_id} className="day-strip-seg" style={{ flexGrow: Math.max(1, v.travel_minutes) }}>
            <span className={`day-strip-dot${i === nextIndex ? " is-next" : ""}`} style={{ background: `var(--color-${CATEGORY_TOKEN[v.category] ?? "sage"})` }} />
          </span>
        ))}
        {nowAt !== null && nowAt >= 0 && nowAt <= 1 && <span className="day-strip-now" style={{ left: `${nowAt * 100}%` }} />}
      </div>
      <p className="sr-only">{day.visits.map((v) => `${v.arrival} ${v.name}`).join(", ")}</p>
      <div className="stat-pills">
        <span className="stat-pill tabular">{day.visits.length} stops</span>
        <span className="stat-pill tabular">{Math.round((day.totals.travel_minutes / 60) * 10) / 10} h on the road</span>
        <span className="stat-pill tabular">₹{Math.round(day.totals.cost).toLocaleString("en-IN")}</span>
      </div>
    </div>
  );
}
