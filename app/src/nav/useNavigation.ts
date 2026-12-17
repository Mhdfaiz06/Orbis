// Navigation mode state (docs/webapp/5_MAPS_UX_PROMPT.md): the position source (Live: watchPosition, high accuracy,
// sent to the server at most every 8 s; Simulation: the simulator traveller, polled every second; one code path), the
// leg being driven (the plan's leg with steps, or a route from here via POST /api/reroute), progress along it,
// arrival within 60 m with auto-advance to the next stop, and off-route detection (> 40 m for > 8 s).
import { useCallback, useEffect, useRef, useState } from "react";
import type { Day, Itinerary, Visit } from "@shared/types";
import {
  OFF_ROUTE_M,
  drivePlan,
  headingFrom,
  monotonicNext,
  pollMs,
  isPlanned,
  offRoute,
  vehicleStillAt,
  vehiclePassed,
  plannedLeg,
  progressOf,
  type LonLat,
  type NavLeg,
  type Progress,
  type StopMode,
} from "@shared/navigation";
import type { SimPosition, SimulatorApi } from "@shared/simulatorApi";
import { ApiError } from "@shared/runtimeApi";
import { shouldSend } from "../pwa/geolocation";
import { runtime } from "../services";

/** Poll interval at 1x; faster clocks poll faster (pollMs). */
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
  /** Simulation: the simulated time of arrival "HH:MM". */
  simAt?: string;
  /** Planned visit length (minutes). */
  stayMin?: number;
  /** The car waits for Next ("At each stop: Ask me", or Live). */
  waits?: boolean;
  /** The stop after this one, or null at the last stop. */
  next?: { poiId: string; name: string; km: number | null; min: number | null } | null;
}

export interface TripSummary {
  km: number;
  minutes: number;
  stops: number;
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
  /** How often positions come (ms): the map glides over this. */
  fixMs: number;
  /** A short message for the person (e.g. "No start was chosen..."). */
  notice: string | null;
  /** At a stop: the next leg, shown faintly on the map. */
  preview: NavLeg | null;
  /** At a stop: leave now for the next stop. */
  next: () => Promise<void>;
  /** At a stop: stay `minutes` longer. */
  stay: (minutes: number) => Promise<void>;
  /** After the last stop. */
  summary: TripSummary | null;
  /** Simulation: send the rest of the day again (after "At each stop" changed); from the next stop on. */
  resend: () => Promise<void>;
  /** Simulation: send the rest of the day again once a plan change just committed has rendered (the new day). */
  resendAfterChange: () => void;
  start: () => Promise<void>;
  end: () => void;
}

interface Options {
  itinerary: Itinerary | null;
  day: Day | null;
  mode: "live" | "sim" | null;
  simulator: SimulatorApi | null;
  /** The simulated clock's speed (1, 10, 60, ...); 1 in Live. */
  clockSpeed?: number;
  /** Simulation: "At each stop" (default ask). */
  stopMode?: StopMode;
  /** A stop was reached (or passed): record it on the server, so a replan or the monitor never treats it as ahead. */
  onArrived?: (poiId: string, day: number) => void;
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

export function useNavigation({ itinerary, day, mode, simulator, clockSpeed = 1, stopMode = "ask", onArrived }: Options): Navigation {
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
  const [notice, setNotice] = useState<string | null>(null);
  // Simulation drive (spec 8): the legs the vehicle drives, by stop, and the last maneuver index on this leg
  const driveLegs = useRef<Record<string, NavLeg>>({});
  const nextRef = useRef<number | null>(null);
  const drive = mode === "sim" && !!simulator;
  const speedRef = useRef(clockSpeed);
  speedRef.current = clockSpeed;
  const stopModeRef = useRef(stopMode);
  stopModeRef.current = stopMode;
  // at a stop: the arrival lasts until the car leaves (Simulation) or Next is tapped (Live)
  const arrivalRef = useRef<Arrival | null>(null);
  const [preview, setPreview] = useState<NavLeg | null>(null);
  const [summary, setSummary] = useState<TripSummary | null>(null);
  const startedAt = useRef<{ ms: number; along: number } | null>(null);
  const ctx = useRef({ itinerary, day });
  ctx.current = { itinerary, day };
  // Next tapped while the car is still pulling in (not dwelling yet): it leaves as soon as it has stopped
  const leaveWanted = useRef<string | null>(null);
  const leaving = useRef(false);
  const onArrivedRef = useRef(onArrived);
  onArrivedRef.current = onArrived;

  const nextStop = useCallback((): Visit | null => {
    const d = ctx.current.day;
    return d?.visits.find((v) => isPlanned(v) && !doneRef.current.has(v.poi_id)) ?? null;
  }, []);

  const applyLeg = useCallback((next: NavLeg | null) => {
    legRef.current = next;
    nextRef.current = null;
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
    return { to_poi_id: r.to_stop_id, name: r.name, line: r.geometry.coordinates as LonLat[], steps: r.steps, distance_m: r.distance_m, duration_s: r.duration_s, source: r.source, no_alternative: !!r.no_alternative };
  }, []);

  /** Simulation: hand the vehicle the rest of the day from where it is, `first` being the leg to the next stop. */
  const sendDrive = useCallback(
    async (first: NavLeg, here: LonLat, how: "drive" | "reroute") => {
      const { itinerary: it, day: d } = ctx.current;
      if (!simulator || !it || !d) return;
      const plan = drivePlan(d, first, { lat: here[1], lon: here[0] }, doneRef.current, stopModeRef.current);
      if (how === "drive") await simulator.drive({ itinerary_id: it.itinerary_id, segments: plan.segments });
      else await simulator.rerouteVehicle({ segments: plan.segments });
      driveLegs.current = plan.legs;
      applyLeg(plan.legs[first.to_poi_id] ?? first);
    },
    [simulator, applyLeg],
  );

  /** One position fix, whatever its source. `sim`: the simulator's answer (vehicle or traveller). */
  const onFix = useCallback(
    async (lat: number, lon: number, heading: number | null, sim?: SimPosition) => {
      const here: LonLat = [lon, lat];
      const h = heading ?? headingFrom(lastFix.current, here);
      lastFix.current = here;
      const vehicle = !!sim?.vehicle;
      // At a stop (spec 9): the banner shows the visit, never the next leg's turns, until the car leaves.
      const at = arrivalRef.current;
      if (at) {
        const stillThere = vehicle && sim ? vehicleStillAt(sim, at.poiId) : true;
        if (stillThere) {
          setPosition({ lat, lon, heading: null });
          setProgress(null);
          if (vehicle && sim?.state === "dwelling" && leaveWanted.current === at.poiId && simulator && !leaving.current) {
            leaveWanted.current = null;
            leaving.current = true;
            void simulator
              .leave()
              .catch((e) => setError(message(e, "The car could not leave the stop.")))
              .finally(() => {
                leaving.current = false;
              });
          }
          if (vehicle && sim?.state === "dwelling") {
            const upd = { ...at, leaveAt: sim.leaves_at ? sim.leaves_at.slice(11, 16) : at.leaveAt, waits: !!sim.waits_for_next };
            arrivalRef.current = upd;
            setArrival((a) => (a && a.poiId === upd.poiId ? { ...upd, at: a.at } : a));
          }
          return;
        }
        arrivalRef.current = null; // the car left (Next, or the plan's leave time): on to the next leg
        leaveWanted.current = null;
        setArrival(null);
        setPreview(null);
      }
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
        if (vehicle && !fresh && driveLegs.current[stop.poi_id]) {
          current = driveLegs.current[stop.poi_id]; // the vehicle already drives this leg
          applyLeg(current);
        } else {
          if (routing.current) return;
          routing.current = true;
          try {
            current = await legTo(stop, here, fresh);
            forceRef.current = false;
            if (current && vehicle) await sendDrive(current, here, "reroute");
            else applyLeg(current);
            current = legRef.current;
            setError(null);
            if (vehicle) {
              // this fix was read before the new drive was sent: judge progress on the next one
              setPosition({ lat, lon, heading: h });
              return;
            }
          } catch (e) {
            setError(message(e, "The route could not be loaded. Retrying with the next position."));
            return;
          } finally {
            routing.current = false;
          }
        }
      }
      if (!current) return;
      // The vehicle drives this very line: its exact distance along the leg beats projecting (hairpins, 60x jumps).
      const onLeg = vehicle && sim?.state === "driving" && sim.next_poi_id === current.to_poi_id && sim.distance_m_leg !== undefined;
      const raw = progressOf(current, here, onLeg ? sim?.distance_m_leg : undefined);
      const next = monotonicNext(nextRef.current, raw.next);
      nextRef.current = next;
      const p = next === raw.next ? raw : { ...raw, next, toNext_m: 0 };
      setProgress(p);
      setPosition({ lat, lon, heading: h ?? p.snap.heading });
      // Off-route counts simulated time in Simulation (8 s of the simulated clock), wall time in Live.
      const clockMs = sim?.at ? Date.parse(`${sim.at}Z`) : Date.now();
      const off = offRoute(p.snap.offset, clockMs, offSince.current);
      offSince.current = off.since;
      const order = (ctx.current.day?.visits ?? []).map((v) => v.poi_id);
      const passed = vehicle && !!sim && vehiclePassed(sim, current.to_poi_id, order);
      if (p.arrived || passed) {
        const stop = ctx.current.day?.visits.find((v) => v.poi_id === current?.to_poi_id);
        doneRef.current.add(current.to_poi_id);
        if (ctx.current.day) onArrivedRef.current?.(current.to_poi_id, ctx.current.day.day);
        const leaveAt = sim?.leave_at ? sim.leave_at.slice(11, 16) : stop?.departure ?? "";
        const after = nextStop();
        const nextLeg = after ? driveLegs.current[after.poi_id] ?? plannedLeg(ctx.current.day as Day, after.poi_id, after.name) : null;
        const a: Arrival = {
          poiId: current.to_poi_id,
          name: current.name,
          leaveAt,
          at: Date.now(),
          simAt: sim?.at?.slice(11, 16),
          stayMin: stop?.stay_minutes,
          waits: vehicle ? stopModeRef.current === "ask" : true,
          next: after ? { poiId: after.poi_id, name: after.name, km: nextLeg ? Math.round(nextLeg.distance_m / 100) / 10 : null, min: nextLeg ? Math.max(1, Math.round(nextLeg.duration_s / 60)) : null } : null,
        };
        setIsOff(false);
        applyLeg(null);
        setPreview(nextLeg);
        if (!after) {
          setFinished(true);
          const s0 = startedAt.current;
          const nowMs = sim?.at ? Date.parse(`${sim.at}Z`) : Date.now();
          setSummary({
            km: Math.round(((sim?.distance_m_along ?? 0) - (s0?.along ?? 0)) / 100) / 10,
            minutes: s0 ? Math.round((nowMs - s0.ms) / 60000) : 0,
            stops: doneRef.current.size,
          });
        } else if (vehicle && passed && sim?.state === "driving") {
          return; // the car already left (plan / quick mode passed the stop between two fixes): no card
        }
        arrivalRef.current = a;
        setArrival(a);
        return;
      }
      if (!startedAt.current) startedAt.current = { ms: sim?.at ? Date.parse(`${sim.at}Z`) : Date.now(), along: sim?.distance_m_along ?? 0 };
      setIsOff(off.off);
    },
    [legTo, nextStop, applyLeg, sendDrive, simulator],
  );

  // the position source while navigating
  useEffect(() => {
    if (!active || !itinerary) return;
    let stopped = false;
    if (mode === "sim" && simulator) {
      const id = itinerary.itinerary_id;
      let timer: number | undefined;
      const tick = async () => {
        try {
          const p = await simulator.position(id);
          if (!stopped) await onFix(p.lat, p.lon, p.heading ?? null, p);
        } catch (e) {
          if (!stopped) setError(message(e, "The simulated vehicle did not answer."));
        }
        // about one fix per simulated second: 1000 ms at 1x, 150 ms at 10x and above (spec 8)
        if (!stopped) timer = window.setTimeout(() => void tick(), pollMs(speedRef.current));
      };
      void tick();
      return () => {
        stopped = true;
        window.clearTimeout(timer);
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

  // the arrival toast lasts a few seconds; the arrival card and dwell banner stay while at the stop
  useEffect(() => {
    if (!arrival || arrival.at === 0) return;
    const at = arrival.at;
    const t = window.setTimeout(() => setArrival((a) => (a && a.at === at ? { ...a, at: 0 } : a)), 4000);
    return () => window.clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [arrival?.at]);

  const start = useCallback(async () => {
    if (!itinerary || !day) return;
    setStarting(true);
    setError(null);
    setFinished(false);
    doneRef.current = new Set(day.visits.filter((v) => !isPlanned(v)).map((v) => v.poi_id));
    applyLeg(null);
    setProgress(null);
    setArrival(null);
    arrivalRef.current = null;
    setPreview(null);
    setSummary(null);
    startedAt.current = null;
    try {
      if (mode === "sim" && simulator) {
        // Simulation (spec 8): the vehicle drives from where it is parked (the start chosen in the simulator).
        const state = await simulator.state();
        let car = state.vehicle ?? null;
        if (!car) {
          const from = itinerary.start ?? day.visits[0];
          car = await simulator.setVehicle({ lat: from.lat, lon: from.lon });
          setNotice(itinerary.start ? "No start was chosen in the simulator: the car starts at the trip's start point." : "No start was chosen in the simulator: the car starts at the first stop.");
        } else if (car.state === "driving" || car.state === "dwelling") {
          car = await simulator.park(); // a drive of another trip (or an older one) stops where it is
        }
        const here: LonLat = [car.position.lon, car.position.lat];
        lastFix.current = here;
        const stop = day.visits.find((v) => isPlanned(v) && !doneRef.current.has(v.poi_id));
        if (!stop) throw new ApiError("invalid_request", "All of today's stops are done.", 400);
        const first = await legTo(stop, here, true);
        if (!first) throw new ApiError("invalid_request", "No route to the next stop.", 400);
        await sendDrive(first, here, "drive");
        if (state.clock.paused) await simulator.setClock({ paused: false });
      }
      void runtime.watchTrip(itinerary.itinerary_id).catch(() => undefined); // the monitor checks this trip first
      setActive(true);
    } catch (e) {
      setError(message(e, "Navigation could not start."));
    } finally {
      setStarting(false);
    }
  }, [itinerary, day, mode, simulator, applyLeg, legTo, sendDrive]);

  const end = useCallback(() => {
    if (drive && simulator) void simulator.park().catch(() => undefined); // the car stays where it is
    setActive(false);
    setNotice(null);
    arrivalRef.current = null;
    setPreview(null);
    setSummary(null);
    applyLeg(null);
    setPosition(null);
    setProgress(null);
    setArrival(null);
    setFinished(false);
    setError(null);
    lastFix.current = null;
  }, [applyLeg, drive, simulator]);

  const swapLeg = useCallback(
    (next: NavLeg) => {
      // Simulation: the vehicle takes the new route from where it is (no jump); Live: just show it
      if (drive && lastFix.current) void sendDrive(next, lastFix.current, "reroute").catch((e) => setError(message(e, "The new route could not be sent to the simulator.")));
      else applyLeg(next);
    },
    [applyLeg, drive, sendDrive],
  );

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

  // While navigating the monitor watches this trip (a heartbeat: it stops watching a few minutes after we stop)
  useEffect(() => {
    if (!active || !itinerary) return;
    const id = itinerary.itinerary_id;
    const t = window.setInterval(() => void runtime.watchTrip(id).catch(() => undefined), 60_000);
    return () => window.clearInterval(t);
  }, [active, itinerary]);

  useEffect(() => {
    if (!notice) return;
    const t = window.setTimeout(() => setNotice(null), 6000);
    return () => window.clearTimeout(t);
  }, [notice]);

  const next = useCallback(async () => {
    const a = arrivalRef.current;
    if (!a) return;
    if (drive && simulator) {
      if (leaving.current || leaveWanted.current === a.poiId) return; // a second tap: already on it
      const car = await simulator.position(ctx.current.itinerary?.itinerary_id ?? "").catch(() => null);
      if (car?.state !== "dwelling") {
        leaveWanted.current = a.poiId; // still pulling in: leave once it has stopped
        return;
      }
      leaving.current = true;
      try {
        await simulator.leave(); // the next fix sees the car driving and takes the next leg
      } catch (e) {
        setError(message(e, "The car could not leave the stop."));
      } finally {
        leaving.current = false;
      }
      return;
    }
    arrivalRef.current = null; // Live: route to the next stop with the next position
    setArrival(null);
    setPreview(null);
  }, [drive, simulator]);

  const stay = useCallback(
    async (minutes: number) => {
      const a = arrivalRef.current;
      if (!a) return;
      if (drive && simulator) {
        try {
          await simulator.extendDwell(minutes);
        } catch (e) {
          setError(message(e, "The visit could not be extended."));
        }
        return;
      }
      const [h, m] = (a.leaveAt || "00:00").split(":").map(Number);
      const t = h * 60 + m + minutes;
      const upd = { ...a, leaveAt: `${String(Math.floor(t / 60) % 24).padStart(2, "0")}:${String(t % 60).padStart(2, "0")}` };
      arrivalRef.current = upd;
      setArrival(upd);
    },
    [drive, simulator],
  );

  const resend = useCallback(async () => {
    if (!drive || !active) return;
    try {
      const leg = await routeFromHere();
      if (leg && lastFix.current) await sendDrive(leg, lastFix.current, "reroute");
      if (arrivalRef.current) applyLeg(null); // still at the stop: keep the visit on screen
    } catch (e) {
      setError(message(e, "The new stop setting could not be sent to the simulator."));
    }
  }, [drive, active, routeFromHere, sendDrive, applyLeg]);

  // A plan change committed just now renders on the next pass: send the drive from that new day, not the old one
  const resendPending = useRef(false);
  const resendAfterChange = useCallback(() => {
    resendPending.current = true;
  }, []);
  useEffect(() => {
    if (!resendPending.current) return;
    resendPending.current = false;
    void resend();
  }, [day, resend]);

  const fixMs = drive ? pollMs(clockSpeed) : 1000;
  return { active, starting, leg, position, progress, arrival, offRoute: isOff, finished, error, swapLeg, routeFromHere, rerouteNext, legKey, fixMs, notice, preview, next, stay, summary, resend, resendAfterChange, start, end };
}
