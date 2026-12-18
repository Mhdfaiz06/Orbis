// The current trip for every screen: which itinerary is open, the shared editor (so Itinerary and Trip use the same
// head version, undo and conflict state), the plan's extra facts, and the "My trips" list on this device.
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { PlannerError, type EditBackend } from "@shared/api";
import { useEditor, type Editor } from "@shared/editor/useEditor";
import type { Itinerary, PlanResponse } from "@shared/types";
import { adoptItinerary, currentBackend, loadItinerary } from "../services";
import { deviceStorage, lastOpened, readTrips, removeTrip, saveTrip, setLastOpened, tripFacts, tripTitle, type TripEntry } from "./myTrips";
import { fromTrash, readTrash, toTrash, type TrashEntry } from "../logic/tripLists";

export type TripStatus = "none" | "loading" | "ready" | "missing" | "error";

/** Facts about how the plan was made (shown on the Itinerary screen). */
export type PlanFacts = Pick<PlanResponse, "recommender_mode"> & { warnings: string[] };

export interface TripState {
  status: TripStatus;
  /** Why the trip could not be opened (status "missing" or "error"). */
  problem: string | null;
  /** The itinerary_id being opened or open. */
  openId: string | null;
  entry: TripEntry | null;
  trips: TripEntry[];
  facts: PlanFacts | null;
  backend: EditBackend;
  editor: Editor;
  /** A fresh plan or a group plan: open it and add it to My trips. */
  adopt(itinerary: Itinerary, info: { kind: TripEntry["kind"]; facts?: PlanFacts; trip_code?: string; member_id?: string; token?: string }): void;
  open(itineraryId: string): Promise<void>;
  forget(itineraryId: string): void;
  /** Spec 15 U2: delete to the device trash (30 days); `restore` brings it back (Undo). */
  trash: TrashEntry[];
  remove(itineraryId: string): void;
  restore(itineraryId: string): void;
  rename(itineraryId: string, title: string): void;
  /** Close the open trip (back to Launch) without forgetting it. */
  close(): void;
}

const TripContext = createContext<TripState | null>(null);

export function useTrip(): TripState {
  const state = useContext(TripContext);
  if (!state) throw new Error("useTrip must be used inside TripProvider");
  return state;
}

export function TripProvider({ children }: { children: ReactNode }) {
  const [initial, setInitial] = useState<Itinerary | null>(null);
  const [backend, setBackend] = useState<EditBackend>(() => currentBackend());
  const [status, setStatus] = useState<TripStatus>("none");
  const [problem, setProblem] = useState<string | null>(null);
  const [openId, setOpenId] = useState<string | null>(null);
  const [facts, setFacts] = useState<PlanFacts | null>(null);
  const [trips, setTrips] = useState<TripEntry[]>(() => readTrips());
  const editor = useEditor(backend, initial);

  const adopt: TripState["adopt"] = useCallback((itinerary, info) => {
    const current = adoptItinerary(itinerary);
    const entry: TripEntry = {
      itinerary_id: current.itinerary_id,
      title: tripTitle(current),
      created_at: new Date().toISOString(),
      ...tripFacts(current),
      kind: info.kind,
      ...(info.trip_code ? { trip_code: info.trip_code } : {}),
      ...(info.member_id ? { member_id: info.member_id } : {}),
      ...(info.token ? { token: info.token } : {}),
    };
    setTrips(saveTrip(entry));
    setLastOpened(current.itinerary_id);
    setBackend(currentBackend());
    setInitial(current);
    setFacts(info.facts ?? null);
    setOpenId(current.itinerary_id);
    setProblem(null);
    setStatus("ready");
  }, []);

  const open = useCallback(async (itineraryId: string) => {
    setOpenId(itineraryId);
    setStatus("loading");
    setProblem(null);
    try {
      const itinerary = await loadItinerary(itineraryId);
      setBackend(currentBackend());
      setInitial(itinerary);
      setFacts(null);
      setLastOpened(itineraryId);
      setStatus("ready");
    } catch (e) {
      const missing = e instanceof PlannerError && e.kind === "data";
      setStatus(missing ? "missing" : "error");
      setProblem(missing ? "This trip is no longer on the server." : e instanceof PlannerError ? e.message : "The trip could not be loaded.");
    }
  }, []);

  const forget = useCallback(
    (itineraryId: string) => {
      setTrips(removeTrip(itineraryId));
      if (openId === itineraryId) {
        setInitial(null);
        setOpenId(null);
        setStatus("none");
        setProblem(null);
      }
    },
    [openId],
  );

  // The last opened trip reopens at start.
  useEffect(() => {
    const last = lastOpened();
    if (last) void open(last);
  }, [open]);

  const entry = useMemo(() => trips.find((t) => t.itinerary_id === openId) ?? null, [trips, openId]);

  const [trash, setTrash] = useState<TrashEntry[]>(() => readTrash(deviceStorage()));
  const remove = useCallback(
    (itineraryId: string) => {
      const found = trips.find((t) => t.itinerary_id === itineraryId);
      if (!found) return;
      setTrash(toTrash(found, deviceStorage()));
      forget(itineraryId);
    },
    [trips, forget],
  );
  const restore = useCallback((itineraryId: string) => {
    const { entry: back, trash: rest } = fromTrash(itineraryId, deviceStorage());
    setTrash(rest);
    if (back) setTrips(saveTrip(back));
  }, []);
  const rename = useCallback(
    (itineraryId: string, title: string) => {
      const found = trips.find((t) => t.itinerary_id === itineraryId);
      if (found && title.trim()) setTrips(saveTrip({ ...found, title: title.trim() }));
    },
    [trips],
  );
  const close = useCallback(() => {
    setLastOpened(null);
  }, []);

  const value: TripState = { status, problem, openId, entry, trips, facts, backend, editor, adopt, open, forget, trash, remove, restore, rename, close };
  return <TripContext.Provider value={value}>{children}</TripContext.Provider>;
}
