// Hard rule 0 (docs/webapp/5_MAPS_UX_PROMPT.md): one clock. Live = Kerala wall time, Simulation = the simulator's
// clock (read through ModeContext, running between reads). Pure functions, no React.
import { virtualNow, type SimClockState } from "./simulatorApi";

export const SLOT_MINUTES = 5;
const IST_OFFSET_MS = (5 * 60 + 30) * 60_000;

/** Kerala (IST) wall time as a naive ISO string "YYYY-MM-DDTHH:MM:SS", like itinerary times. */
export function keralaNow(ms: number): string {
  return new Date(ms + IST_OFFSET_MS).toISOString().slice(0, 19);
}

/** The app's "now": the simulator's clock in Simulation (when known), else Kerala time. */
export function appNow(mode: "live" | "sim" | null, sim: { clock: SimClockState; syncedAt: number } | null, ms: number): string {
  return mode === "sim" && sim ? virtualNow(sim.clock, sim.syncedAt, ms) : keralaNow(ms);
}

export const datePart = (iso: string): string => iso.slice(0, 10);
export const timePart = (iso: string): string => iso.slice(11, 16);

/** "HH:MM" rounded UP to the next 5 minutes (19:11 -> 19:15, 19:15 -> 19:15). Seconds count: 19:15:20 -> 19:20.
 * Returns null past midnight. */
export function nextSlot(iso: string): string | null {
  const [h, m, s] = [Number(iso.slice(11, 13)), Number(iso.slice(14, 16)), Number(iso.slice(17, 19)) || 0];
  let total = h * 60 + m + (s > 0 ? 1 : 0);
  total = Math.ceil(total / SLOT_MINUTES) * SLOT_MINUTES;
  if (total >= 24 * 60) return null;
  return `${String(Math.floor(total / 60)).padStart(2, "0")}:${String(total % 60).padStart(2, "0")}`;
}

/** The earliest start time a trip on `date` may have: the next slot when `date` is today, null otherwise. Past dates
 * have no valid start ("" = none). */
export function earliestStart(date: string, nowIso: string): string | null | "" {
  const today = datePart(nowIso);
  if (date < today) return "";
  if (date > today) return null;
  return nextSlot(nowIso) ?? "";
}

/** "Live 19:18" / "Sim 19:18" for the header. */
export function clockLabel(mode: "live" | "sim" | null, nowIso: string): string {
  return `${mode === "sim" ? "Sim" : "Live"} ${timePart(nowIso)}`;
}
