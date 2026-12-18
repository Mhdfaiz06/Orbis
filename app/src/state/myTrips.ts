// "My trips": the trips this device has planned or joined, in localStorage (FAIZ_V2_BUILD 5.6). Pure functions over a
// storage object, so they can be tested and ported. Every read and write is wrapped: storage can be missing, full or
// blocked (private windows), and then the app simply works without a saved list.
import type { Itinerary } from "@shared/types";

export const TRIPS_KEY = "orbis.trips.v1";
/** The trip to reopen at start (an itinerary_id). Kept apart so the list entries keep their documented shape. */
export const LAST_KEY = "orbis.trips.last";

export interface TripEntry {
  itinerary_id: string;
  title: string;
  created_at: string;
  kind: "solo" | "group";
  trip_code?: string;
  member_id?: string;
  token?: string;
  // spec 15 Launch page (optional: entries saved before it have none)
  region?: string;
  start_date?: string;
  end_date?: string;
  stops?: number;
}

type Storage = Pick<globalThis.Storage, "getItem" | "setItem" | "removeItem">;

export function deviceStorage(): Storage | null {
  try {
    return window.localStorage;
  } catch {
    return null; // blocked storage: the app works without a saved list
  }
}

function isEntry(value: unknown): value is TripEntry {
  const v = value as Partial<TripEntry> | null;
  return !!v && typeof v.itinerary_id === "string" && typeof v.title === "string" && typeof v.created_at === "string" && (v.kind === "solo" || v.kind === "group");
}

export function readTrips(storage: Storage | null = deviceStorage()): TripEntry[] {
  if (!storage) return [];
  try {
    const parsed: unknown = JSON.parse(storage.getItem(TRIPS_KEY) ?? "[]");
    return Array.isArray(parsed) ? parsed.filter(isEntry) : [];
  } catch {
    return []; // unreadable list: start again rather than crash
  }
}

function write(storage: Storage | null, trips: TripEntry[]): boolean {
  if (!storage) return false;
  try {
    storage.setItem(TRIPS_KEY, JSON.stringify(trips));
    return true;
  } catch {
    return false; // full or blocked: the trip still works for this visit
  }
}

/** Add or update a trip (newest first). */
export function saveTrip(entry: TripEntry, storage: Storage | null = deviceStorage()): TripEntry[] {
  const trips = [entry, ...readTrips(storage).filter((t) => t.itinerary_id !== entry.itinerary_id)];
  write(storage, trips);
  return trips;
}

/** Remove from this device's list only; the trip stays on the server. */
export function removeTrip(itineraryId: string, storage: Storage | null = deviceStorage()): TripEntry[] {
  const trips = readTrips(storage).filter((t) => t.itinerary_id !== itineraryId);
  write(storage, trips);
  if (lastOpened(storage) === itineraryId) setLastOpened(null, storage);
  return trips;
}

export function lastOpened(storage: Storage | null = deviceStorage()): string | null {
  try {
    return storage?.getItem(LAST_KEY) ?? null;
  } catch {
    return null;
  }
}

export function setLastOpened(itineraryId: string | null, storage: Storage | null = deviceStorage()): void {
  try {
    if (itineraryId) storage?.setItem(LAST_KEY, itineraryId);
    else storage?.removeItem(LAST_KEY);
  } catch {
    // blocked storage: the trip just does not reopen next time
  }
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

function shortDate(iso: string): { day: number; month: string; year: string } {
  const [y, m, d] = iso.split("-");
  return { day: Number(d), month: MONTHS[Number(m) - 1] ?? m, year: y };
}

/** The Launch page's facts of a plan: region, first and last date, number of stops. */
export function tripFacts(itinerary: Pick<Itinerary, "region" | "days">): Pick<TripEntry, "region" | "start_date" | "end_date" | "stops"> {
  return {
    region: itinerary.region,
    start_date: itinerary.days[0]?.date,
    end_date: itinerary.days[itinerary.days.length - 1]?.date,
    stops: itinerary.days.reduce((n, d) => n + d.visits.length, 0),
  };
}

/** "Munnar · 19–21 Dec 2026" from the plan's region and dates. */
export function tripTitle(itinerary: Pick<Itinerary, "region" | "days">): string {
  const place = itinerary.region ? itinerary.region.charAt(0).toUpperCase() + itinerary.region.slice(1) : "Trip";
  const first = itinerary.days[0]?.date;
  const last = itinerary.days[itinerary.days.length - 1]?.date;
  if (!first || !last) return place;
  const a = shortDate(first);
  const b = shortDate(last);
  const range =
    first === last
      ? `${a.day} ${a.month} ${a.year}`
      : a.month === b.month && a.year === b.year
        ? `${a.day}–${b.day} ${b.month} ${b.year}`
        : `${a.day} ${a.month} – ${b.day} ${b.month} ${b.year}`;
  return `${place} · ${range}`;
}
