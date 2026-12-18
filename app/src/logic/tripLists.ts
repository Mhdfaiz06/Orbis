// Spec 15 section 3: the Launch page's lists. Trip status (current / upcoming / past) from the trip's dates and the app
// clock, the device trash (30 days, Undo), and the wizard draft. Pure functions over a storage object.
import type { TripEntry } from "../state/myTrips";

export type TripStatusKind = "current" | "upcoming" | "past";

type Storage = Pick<globalThis.Storage, "getItem" | "setItem" | "removeItem">;

/** `today` is the app clock's date (YYYY-MM-DD); entries without dates count as upcoming. */
export function tripStatus(entry: Pick<TripEntry, "start_date" | "end_date">, today: string): TripStatusKind {
  if (!entry.start_date || !entry.end_date) return "upcoming";
  if (today > entry.end_date) return "past";
  if (today >= entry.start_date) return "current";
  return "upcoming";
}

/** Day N of M for a current trip. */
export function dayOfTrip(entry: Pick<TripEntry, "start_date" | "end_date">, today: string): { day: number; of: number } | null {
  if (!entry.start_date || !entry.end_date) return null;
  const ms = (iso: string) => Date.UTC(Number(iso.slice(0, 4)), Number(iso.slice(5, 7)) - 1, Number(iso.slice(8, 10)));
  const of = Math.round((ms(entry.end_date) - ms(entry.start_date)) / 86400000) + 1;
  const day = Math.round((ms(today) - ms(entry.start_date)) / 86400000) + 1;
  return day >= 1 && day <= of ? { day, of } : null;
}

export function groupTrips(trips: TripEntry[], today: string): Record<TripStatusKind, TripEntry[]> {
  const out: Record<TripStatusKind, TripEntry[]> = { current: [], upcoming: [], past: [] };
  for (const t of trips) out[tripStatus(t, today)].push(t);
  out.upcoming.sort((a, b) => (a.start_date ?? "9").localeCompare(b.start_date ?? "9"));
  out.past.sort((a, b) => (b.end_date ?? "").localeCompare(a.end_date ?? ""));
  return out;
}

// trash (spec 15 U2): deleted trips stay restorable on this device for 30 days

export const TRASH_KEY = "orbis.trash.v1";
export const TRASH_DAYS = 30;

export interface TrashEntry {
  entry: TripEntry;
  deleted_at: string;
}

export function readTrash(storage: Storage | null, now: Date = new Date()): TrashEntry[] {
  if (!storage) return [];
  try {
    const rows: unknown = JSON.parse(storage.getItem(TRASH_KEY) ?? "[]");
    if (!Array.isArray(rows)) return [];
    const cutoff = now.getTime() - TRASH_DAYS * 86400000;
    return (rows as TrashEntry[]).filter((r) => r && r.entry && typeof r.deleted_at === "string" && Date.parse(r.deleted_at) >= cutoff);
  } catch {
    return [];
  }
}

function writeTrash(storage: Storage | null, rows: TrashEntry[]): void {
  try {
    storage?.setItem(TRASH_KEY, JSON.stringify(rows));
  } catch {
    // blocked storage: the trash lives for this visit only
  }
}

export function toTrash(entry: TripEntry, storage: Storage | null, now: Date = new Date()): TrashEntry[] {
  const rows = [{ entry, deleted_at: now.toISOString() }, ...readTrash(storage, now).filter((r) => r.entry.itinerary_id !== entry.itinerary_id)];
  writeTrash(storage, rows);
  return rows;
}

export function fromTrash(itineraryId: string, storage: Storage | null, now: Date = new Date()): { entry: TripEntry | null; trash: TrashEntry[] } {
  const rows = readTrash(storage, now);
  const hit = rows.find((r) => r.entry.itinerary_id === itineraryId) ?? null;
  const rest = rows.filter((r) => r.entry.itinerary_id !== itineraryId);
  writeTrash(storage, rest);
  return { entry: hit?.entry ?? null, trash: rest };
}

// the wizard draft (spec 15 section 4): saved on every step change and on Close

export const DRAFT_KEY = "orbis.draft.v1";

export function readDraft<T>(storage: Storage | null): T | null {
  if (!storage) return null;
  try {
    const raw = storage.getItem(DRAFT_KEY);
    return raw ? (JSON.parse(raw) as T) : null;
  } catch {
    return null;
  }
}

export function writeDraft<T>(storage: Storage | null, draft: T | null): void {
  try {
    if (draft === null) storage?.removeItem(DRAFT_KEY);
    else storage?.setItem(DRAFT_KEY, JSON.stringify(draft));
  } catch {
    // full or blocked: the wizard still works, the draft is not kept
  }
}
