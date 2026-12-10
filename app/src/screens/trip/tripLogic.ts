// Trip screen rules without React (easy to port). Poll intervals come from docs/FAIZ_V2_BUILD.md 5.3 and the contract.
import { toMinutes } from "@shared/format";
import type { Itinerary, LiveState, Proposal, Visit } from "@shared/types";

export const PROPOSAL_POLL_MS = 10_000;
export const NOTIFICATION_POLL_MS = 5_000;
export const RUN_POLL_MS = 2_000;
export const LIVE_POLL_MS = 15_000;
export const POSITION_MIN_INTERVAL_MS = 8_000;

/** Label per proposal source; unknown sources get a generic label (never crash on a new one). */
const SOURCE_LABELS: Record<string, string> = {
  monitor_rain: "Rain expected",
  monitor_fog: "Fog expected",
  monitor_closure: "A place is closed",
  user_delay: "Running late",
  monitor_peak: "Very busy",
};

export function proposalLabel(source: Proposal["source"] | string): string {
  return SOURCE_LABELS[source] ?? "Suggested change";
}

/** "20 min behind", "On time", "5 min early". Positive minutes are late. */
export function behindText(minutes: number): string {
  if (minutes > 0) return `${minutes} min behind`;
  if (minutes < 0) return `${-minutes} min early`;
  return "On time";
}

export const STATUS_TEXT: Record<LiveState["status"], string> = {
  before_start: "Trip not started yet",
  travelling: "On the way",
  at_stop: "At a stop",
  between_days: "Done for today",
  between_stops: "Between stops",
  finished: "Trip finished",
  off_route: "Off the planned route",
};

export interface NextStop {
  day: number;
  visit: Visit | null;
  /** Shown when there is no next stop, or before the trip. */
  note: string | null;
}

/** Without live tracking: the next stop by the device clock. `date` YYYY-MM-DD, `time` HH:MM. */
export function nextStopByClock(itinerary: Itinerary, date: string, time: string): NextStop {
  const first = itinerary.days[0];
  const last = itinerary.days[itinerary.days.length - 1];
  if (!first || !last) return { day: 1, visit: null, note: "This trip has no stops." };
  if (date < first.date) return { day: first.day, visit: first.visits[0] ?? null, note: `The trip starts on day 1.` };
  if (date > last.date) return { day: last.day, visit: null, note: "This trip is over." };

  const today = itinerary.days.find((d) => d.date === date);
  if (!today) {
    const next = itinerary.days.find((d) => d.date > date) ?? last;
    return { day: next.day, visit: next.visits[0] ?? null, note: `Next stop is on day ${next.day}.` };
  }
  const now = toMinutes(time);
  const visit = today.visits.find((v) => toMinutes(v.departure) > now) ?? null;
  if (visit) return { day: today.day, visit, note: null };
  const tomorrow = itinerary.days.find((d) => d.day === today.day + 1);
  return tomorrow
    ? { day: tomorrow.day, visit: tomorrow.visits[0] ?? null, note: `Done for today. Day ${tomorrow.day} starts with:` }
    : { day: today.day, visit: null, note: "All stops are done. Have a safe trip home." };
}

export function findVisit(itinerary: Itinerary, poiId: string | null): { day: number; visit: Visit } | null {
  if (!poiId) return null;
  for (const d of itinerary.days) {
    const visit = d.visits.find((v) => v.poi_id === poiId);
    if (visit) return { day: d.day, visit };
  }
  return null;
}

/** "2026-12-19T09:30:00" -> { date, time }. A missing or malformed clock (a server whose /api/mode does not follow
 * API_V2 section 3) falls back to the device clock instead of crashing the Trip screen. */
export function splitClock(clock: unknown): { date: string; time: string } {
  if (typeof clock !== "string" || !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/.test(clock)) return deviceClock();
  return { date: clock.slice(0, 10), time: clock.slice(11, 16) };
}

const MODE_FIELDS = ["mode", "clock", "weather", "traffic", "ai", "ai_wanted", "gps"] as const;

/** Fields of API_V2 section 3 that a GET /api/mode answer lacks (empty when it follows the contract). */
export function modeGaps(state: unknown): string[] {
  const obj = (state && typeof state === "object" ? state : {}) as Record<string, unknown>;
  return MODE_FIELDS.filter((f) => obj[f] === undefined || obj[f] === null);
}

export function deviceClock(): { date: string; time: string } {
  const t = new Date();
  const pad = (n: number) => String(n).padStart(2, "0");
  return { date: `${t.getFullYear()}-${pad(t.getMonth() + 1)}-${pad(t.getDate())}`, time: `${pad(t.getHours())}:${pad(t.getMinutes())}` };
}

/** Running this far behind (minutes) makes "Replan from here" the main action on the Trip screen. */
export const LATE_REPLAN_MINUTES = 15;

export interface ReplanOffer {
  day: number;
  /** Planned stops whose slot has already passed (hard rule 0: they must not be shown as upcoming). */
  overdue: Visit[];
  late: boolean;
}

/** "Replan from here" is offered on a trip day with planned stops left. `late` when the traveller is behind or a
 * planned stop's slot has passed. Null on other days. `time` HH:MM from the app clock. */
export function replanOffer(itinerary: Itinerary, date: string, time: string, minutesBehind = 0): ReplanOffer | null {
  const today = itinerary.days.find((d) => d.date === date);
  if (!today) return null;
  const planned = today.visits.filter((v) => (v.status ?? "planned") === "planned");
  if (planned.length === 0) return null;
  const now = toMinutes(time);
  const overdue = planned.filter((v) => toMinutes(v.arrival) < now);
  return { day: today.day, overdue, late: minutesBehind >= LATE_REPLAN_MINUTES || overdue.length > 0 };
}
