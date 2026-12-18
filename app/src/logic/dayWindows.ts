// Spec 15 step 3 / spec 16 2.1: availability windows per day. 1 to 3 windows inside 05:00-23:00, each at least 60
// minutes, at least 30 minutes apart. Every change goes through `normalise`, which corrects what it can and says why.
import type { TimeWindow } from "../../../shared/types";

export const DAY_MIN = 5 * 60;
export const DAY_MAX = 23 * 60;
export const MIN_WINDOW = 60;
export const MIN_GAP = 30;
export const MAX_WINDOWS = 3;

export const toMin = (hhmm: string): number => Number(hhmm.slice(0, 2)) * 60 + Number(hhmm.slice(3, 5));
export const fromMin = (m: number): string => `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
const snap5 = (m: number): number => Math.round(m / 5) * 5;

export type Preset = "full" | "morning" | "afternoon" | "evening";

export const PRESETS: Record<Preset, { label: string; windows: TimeWindow[] }> = {
  full: { label: "Full day", windows: [{ start: "09:00", end: "18:00" }] },
  morning: { label: "Morning", windows: [{ start: "07:00", end: "12:30" }] },
  afternoon: { label: "Afternoon", windows: [{ start: "13:00", end: "18:00" }] },
  evening: { label: "Evening", windows: [{ start: "16:00", end: "21:00" }] },
};

export function presetOf(windows: TimeWindow[]): Preset | "custom" {
  for (const [k, p] of Object.entries(PRESETS) as [Preset, (typeof PRESETS)[Preset]][]) {
    if (p.windows.length === windows.length && p.windows.every((w, i) => w.start === windows[i].start && w.end === windows[i].end)) return k;
  }
  return "custom";
}

export interface Normalised {
  windows: TimeWindow[];
  /** One line saying what was corrected, or null. */
  note: string | null;
}

/** Sort, clamp to the day, snap to 5 minutes, merge windows closer than the minimum gap, widen short ones. */
export function normalise(input: TimeWindow[]): Normalised {
  const notes: string[] = [];
  let ws = input
    .map((w) => ({ a: snap5(Math.max(DAY_MIN, Math.min(DAY_MAX, toMin(w.start)))), b: snap5(Math.max(DAY_MIN, Math.min(DAY_MAX, toMin(w.end)))) }))
    .map((w) => (w.b < w.a ? { a: w.b, b: w.a } : w))
    .sort((x, y) => x.a - y.a);
  if (input.some((w) => toMin(w.start) < DAY_MIN || toMin(w.end) > DAY_MAX)) notes.push("Times stay between 05:00 and 23:00.");
  // widen windows shorter than the minimum
  ws = ws.map((w) => {
    if (w.b - w.a >= MIN_WINDOW) return w;
    notes.push(`A window is at least ${MIN_WINDOW} minutes.`);
    const b = Math.min(DAY_MAX, w.a + MIN_WINDOW);
    return { a: b - MIN_WINDOW, b };
  });
  // merge overlaps and gaps under the minimum
  const merged: { a: number; b: number }[] = [];
  for (const w of ws) {
    const last = merged[merged.length - 1];
    if (last && w.a - last.b < MIN_GAP) {
      notes.push(`Windows less than ${MIN_GAP} minutes apart were joined.`);
      last.b = Math.max(last.b, w.b);
    } else merged.push({ ...w });
  }
  if (merged.length > MAX_WINDOWS) {
    notes.push(`A day has at most ${MAX_WINDOWS} windows.`);
    merged.length = MAX_WINDOWS;
  }
  if (merged.length === 0) merged.push({ a: toMin("09:00"), b: toMin("18:00") });
  return { windows: merged.map((w) => ({ start: fromMin(w.a), end: fromMin(w.b) })), note: notes.length ? [...new Set(notes)].join(" ") : null };
}

/** "Add a break": cut the longest window in two around its middle with a gap (spec 15 "Split"). Null when the day
 * already has 3 windows or no window is long enough to split. */
export function split(windows: TimeWindow[], gap = 120): TimeWindow[] | null {
  if (windows.length >= MAX_WINDOWS) return null;
  let best = -1;
  let len = 0;
  windows.forEach((w, i) => {
    const l = toMin(w.end) - toMin(w.start);
    if (l > len) {
      len = l;
      best = i;
    }
  });
  if (best < 0) return null;
  const w = windows[best];
  const g = Math.min(gap, len - 2 * MIN_WINDOW);
  if (g < MIN_GAP) return null;
  const mid = snap5((toMin(w.start) + toMin(w.end)) / 2);
  const a = { start: w.start, end: fromMin(snap5(mid - g / 2)) };
  const b = { start: fromMin(snap5(mid + g / 2)), end: w.end };
  const out = [...windows];
  out.splice(best, 1, a, b);
  return normalise(out).windows;
}

export function removeWindow(windows: TimeWindow[], index: number): TimeWindow[] {
  if (windows.length <= 1) return windows;
  return windows.filter((_, i) => i !== index);
}

export function setWindow(windows: TimeWindow[], index: number, w: TimeWindow): Normalised {
  const out = windows.map((x, i) => (i === index ? w : x));
  return normalise(out);
}

export function totalMinutes(windows: TimeWindow[]): number {
  return windows.reduce((s, w) => s + Math.max(0, toMin(w.end) - toMin(w.start)), 0);
}

/** Where a window sits on the 05:00-23:00 bar, as fractions (for drawing). */
export function barSpan(w: TimeWindow): { left: number; width: number } {
  const span = DAY_MAX - DAY_MIN;
  return { left: (toMin(w.start) - DAY_MIN) / span, width: (toMin(w.end) - toMin(w.start)) / span };
}

/** A position on the bar (0..1) as a time, snapped to 5 minutes (drag editing). */
export function timeAt(fraction: number): string {
  return fromMin(snap5(DAY_MIN + Math.max(0, Math.min(1, fraction)) * (DAY_MAX - DAY_MIN)));
}
