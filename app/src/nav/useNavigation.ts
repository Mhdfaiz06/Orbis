// Navigation mode state (docs/webapp/5_MAPS_UX_PROMPT.md): the position source (Live: watchPosition, high accuracy,
// sent to the server at most every 8 s; Simulation: the simulator traveller, polled every second; one code path), the
// leg being driven (the plan's leg with steps, or a route from here via POST /api/reroute), progress along it,
// arrival within 60 m with auto-advance to the next stop, and off-route detection (> 40 m for > 8 s).
import { useCallback, useEffect, useRef, useState } from "react";
import type { Day, Itinerary, Visit } from "@shared/types";
import {
  OFF_ROUTE_M,
  headingFrom,
  isPlanned,
  offRoute,
  plannedLeg,
  progressOf,
  type LonLat,
  type NavLeg,
  type Progress,
} from "@shared/navigation";
import type { SimulatorApi } from "@shared/simulatorApi";
import { ApiError } from "@shared/runtimeApi";
import { shouldSend } from "../pwa/geolocation";
import { runtime } from "../services";

export const SIM_POLL_MS = 1000;

export interface NavPosition {
  lat: number;
  lon: number;
  /** Degrees from north: the device's or simulator's heading, else the road's. */
  heading: number | null;
}

export interface Arrival {
  poiId: string;
  name: string;
  /** Planned departure "HH:MM" (the dwell timer counts down to it). */
  leaveAt: string;
  at: number;
}

export interface Navigation {
  active: boolean;
  starting: boolean;
  leg: NavLeg | null;
  position: NavPosition | null;
  progress: Progress | null;
  arrival: Arrival | null;
  /** True after OFF_ROUTE_M for OFF_ROUTE_MS (the reroute card offers a new route). */
  offRoute: boolean;
  finished: boolean;
  error: string | null;
  /** Replace the leg (an accepted reroute): same stop, new line and steps, no reload. */
  swapLeg: (leg: NavLeg) => void;
  /** A road route from where the traveller is to the next stop (a preview: nothing changes). */
  routeFromHere: () => Promise<NavLeg | null>;
  /** On the next position, route from there to the (possibly new) next stop: after an accepted change. */
  rerouteNext: () => void;
  /** Bumps when the leg is replaced (the map fades the new line in). */
  legKey: number;
  start: () => Promise<void>;
  end: () => void;
}

interface Options {
  itinerary: Itinerary | null;
  day: Day | null;
  mode: "live" | "sim" | null;
  simulator: SimulatorApi | null;
}

const message = (e: unknown, fallback: string) => (e instanceof ApiError ? e.message : fallback);

/** The plan's stops for the simulator traveller: the start point (leaving at the planned departure), then the day's
 * visits, each with the road geometry of the leg that ends there. */
export function travellerStops(itinerary: Itinerary, day: Day) {
  const first = day.visits[0];
  const pad = (n: number) => String(n).padStart(2, "0");
  const at = (hhmm: string) => `${day.date}T${hhmm}:00`;
  const leaveMin = first ? Math.max(0, Number(first.arrival.slice(0, 2)) * 60 + Number(first.arrival.slice(3, 5)) - first.travel_minutes) : 0;
  const leave = `${pad(Math.floor(leaveMin / 60))}:${pad(leaveMin % 60)}`;
  const start = itinerary.start
    ? [{ poi_id: "__start__", name: "Start", lat: itinerary.start.lat, lon: itinerary.start.lon, arrival: at(leave), departure: at(leave) }]
    : [];
  return [
    ...start,
    ...day.visits.map((v) => {
      const leg = day.route?.legs.find((l) => l.to_poi_id === v.poi_id);
      return { poi_id: v.poi_id, name: v.name, lat: v.lat, lon: v.lon, arrival: at(v.arrival), departure: at(v.departure), ...(leg?.geometry ? { path: leg.geometry.coordinates } : {}) };
    }),
  ];
}

export function useNavigation({ itinerary, day, mode, simulator }: Options): Navigation {
  const [active, setActive] = useState(false);
  const [starting, setStarting] = useState(false);
  const [leg, setLeg] = useState<NavLeg | null>(null);
  const [position, setPosition] = useState<NavPosition | null>(null);
  const [progress, setProgress] = useState<Progress | null>(null);
  const [arrival, setArrival] = useState<Arrival | null>(null);
  const [isOff, setIsOff] = useState(false);
  const [finished, setFinished] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const legRef = useRef<NavLeg | null>(null);
  const doneRef = useRef<Set<string>>(new Set());
  const offSince = useRef<number | null>(null);
  const lastFix = useRef<LonLat | null>(null);
  const routing = useRef(false);
  const sentAt = useRef<number | null>(null);
  const forceRef = useRef(false);
  const [legKey, setLegKey] = useState(0);
  const ctx = useRef({ itinerary, day });
  ctx.current = { itinerary, day };

  const nextStop = useCallback((): Visit | null => {
    const d = ctx.current.day;
    return d?.visits.find((v) => isPlanned(v) && !doneRef.current.has(v.poi_id)) ?? null;
  }, []);

  const applyLeg = useCallback((next: NavLeg | null) => {
    legRef.current = next;
    setLeg(next);
    if (next) setLegKey((k) => k + 1);
    offSince.current = null;
    setIsOff(false);
  }, []);

  /** The leg to `stop` from `here`: the plan's own leg when the traveller is on it (unless `fresh`), else a route. */
  const legTo = useCallback(async (stop: Visit, here: LonLat, fresh = false): Promise<NavLeg | null> => {
    const { itinerary: it, day: d } = ctx.current;
    if (!it || !d) return null;
    const planned = fresh ? null : plannedLeg(d, stop.poi_id, stop.name);
    if (planned && progressOf(planned, here).snap.offset <= OFF_ROUTE_M) return planned;
    const r = await runtime.reroute({ itinerary_id: it.itinerary_id, from: { lat: here[1], lon: here[0] }, to_stop_id: stop.poi_id });
    return { to_poi_id: r.to_stop_id, name: r.name, line: r.geometry.coordinates as LonLat[], steps: r.steps, distance_m: r.distance_m, duration_s: r.duration_s, source: r.source };
  }, []);

  /** One position fix, whatever its source. */
  const onFix = useCallback(
    async (lat: number, lon: number, heading: number | null) => {
      const here: LonLat = [lon, lat];
      const h = heading ?? headingFrom(lastFix.current, here);
      lastFix.current = here;
      let current = legRef.current;
      const fresh = forceRef.current;
      if (fresh) current = null;
      if (!current) {
        const stop = nextStop();
        if (!stop) {
          setFinished(true);
          setPosition({ lat, lon, heading: h });
          return;
        }
        if (routing.current) return;
        routing.current = true;
        try {
          current = await legTo(stop, here, fresh);
          forceRef.current = false;
          applyLeg(current);
          setError(null);
        } catch (e) {
          setError(message(e, "The route could not be loaded. Retrying with the next position."));
          return;
        } finally {
          routing.current = false;
        }
      }
      if (!current) return;
      const p = progressOf(current, here);
      setProgress(p);
      setPosition({ lat, lon, heading: h ?? p.snap.heading });
      const off = offRoute(p.snap.offset, Date.now(), offSince.current);
      offSince.current = off.since;
      setIsOff(off.off);
      if (p.arrived) {
        const stop = ctx.current.day?.visits.find((v) => v.poi_id === current?.to_poi_id);
        doneRef.current.add(current.to_poi_id);
        setArrival({ poiId: current.to_poi_id, name: current.name, leaveAt: stop?.departure ?? "", at: Date.now() });
        applyLeg(null); // the next fix routes to the next stop (auto-advance)
        if (!nextStop()) setFinished(true);
      }
    },
    [legTo, nextStop, applyLeg],
  );

  // the position source while navigating
  useEffect(() => {
    if (!active || !itinerary) return;
    let stopped = false;
    if (mode === "sim" && simulator) {
      const id = itinerary.itinerary_id;
      const tick = async () => {
        try {
          const p = await simulator.position(id);
          if (!stopped) await onFix(p.lat, p.lon, p.heading ?? null);
        } catch (e) {
          if (!stopped) setError(message(e, "The simulated traveller did not answer."));
        }
      };
      void tick();
      const timer = window.setInterval(() => void tick(), SIM_POLL_MS);
      return () => {
        stopped = true;
        window.clearInterval(timer);
      };
    }
    if (!("geolocation" in navigator)) {
      setError("This browser cannot share its location, so navigation cannot follow you.");
      return;
    }
    const watch = navigator.geolocation.watchPosition(
      (fix) => {
        const heading = fix.coords.heading !== null && !Number.isNaN(fix.coords.heading) ? fix.coords.heading : null;
        void onFix(fix.coords.latitude, fix.coords.longitude, heading);
        const now = Date.now();
        if (shouldSend(sentAt.current, now)) {
          sentAt.current = now;
          const speed = fix.coords.speed;
          void runtime.postPosition(itinerary.itinerary_id, { lat: fix.coords.latitude, lon: fix.coords.longitude, ...(speed !== null && speed >= 0 ? { speed_kmh: Math.round(speed * 3.6) } : {}) }).catch(() => undefined);
        }
      },
      (e) => setError(e.code === e.PERMISSION_DENIED ? "Location is blocked for this site. Allow it to navigate." : "Your position is not available right now."),
      { enableHighAccuracy: true, maximumAge: 1000, timeout: 20000 },
    );
    return () => {
      stopped = true;
      navigator.geolocation.clearWatch(watch);
    };
  }, [active, itinerary, mode, simulator, onFix]);

  // the arrival toast lasts a few seconds; the dwell timer stays in the banner while at the stop
  useEffect(() => {
    if (!arrival) return;
    const t = window.setTimeout(() => setArrival((a) => (a && a.at === arrival.at ? { ...a, at: 0 } : a)), 4000);
    return () => window.clearTimeout(t);
  }, [arrival]);

  const start = useCallback(async () => {
    if (!itinerary || !day) return;
    setStarting(true);
    setError(null);
    setFinished(false);
    doneRef.current = new Set(day.visits.filter((v) => !isPlanned(v)).map((v) => v.poi_id));
    applyLeg(null);
    setProgress(null);
    setArrival(null);
    try {
      if (mode === "sim" && simulator) {
        // Simulation: drive this trip's day (the traveller follows the plan's roads) with the clock running.
        const state = await simulator.state();
        if (!state.travellers.some((t) => t.itinerary_id === itinerary.itinerary_id)) {
          await simulator.traveller({ itinerary_id: itinerary.itinerary_id, style: "punctual", stops: travellerStops(itinerary, day) });
        }
        if (state.clock.paused) await simulator.setClock({ paused: false });
      }
      setActive(true);
    } catch (e) {
      setError(message(e, "Navigation could not start."));
    } finally {
      setStarting(false);
    }
  }, [itinerary, day, mode, simulator, applyLeg]);

  const end = useCallback(() => {
    setActive(false);
    applyLeg(null);
    setPosition(null);
    setProgress(null);
    setArrival(null);
    setFinished(false);
    setError(null);
    lastFix.current = null;
  }, [applyLeg]);

  const swapLeg = useCallback((next: NavLeg) => applyLeg(next), [applyLeg]);

  // Switching Live / Simulation changes where positions come from: navigation stops (nothing carries over).
  const modeAtStart = useRef(mode);
  useEffect(() => {
    if (active && modeAtStart.current !== mode) end();
    modeAtStart.current = mode;
  }, [mode, active, end]);

  const routeFromHere = useCallback(async () => {
    const here = lastFix.current;
    const stop = legRef.current ? ctx.current.day?.visits.find((v) => v.poi_id === legRef.current?.to_poi_id) ?? nextStop() : nextStop();
    if (!here || !stop) return null;
    return legTo(stop, here, true);
  }, [legTo, nextStop]);

  const rerouteNext = useCallback(() => {
    forceRef.current = true;
  }, []);

  // A change to today's plan (an accepted proposal) that drops the stop being driven to: route to the new next one.
  useEffect(() => {
    const target = legRef.current?.to_poi_id;
    if (!active || !target || !day) return;
    if (!day.visits.some((v) => v.poi_id === target && isPlanned(v))) {
      applyLeg(null);
      forceRef.current = true;
    }
  }, [active, day, applyLeg]);

  return { active, starting, leg, position, progress, arrival, offRoute: isOff, finished, error, swapLeg, routeFromHere, rerouteNext, legKey, start, end };
}
