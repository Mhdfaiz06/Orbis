// Spec 16 profile helpers shared by the app and the offline mock: capacity per window (the same rule as
// scheduling/profile.py capacity_estimate), window minutes, and the mock's profile plan (reasons and mix from the
// example's real stops, never invented facts).
import calibration from "../data/pace_calibration.json";
import { INTEREST_BY_KEY, shares } from "./interests";
import type { Itinerary, MixShare, Pace, PaceInfo, PaceProfiles, Profile, TimeWindow, Visit, VisitReason } from "./types";

export const CALIBRATION_WINDOW_MINUTES = 480;

const MAX_STOPS: Record<Pace, number> = { fast: 8, moderate: 6, relaxed: 4 };
const STAY_SCALE: Record<Pace, number> = { fast: 0.75, moderate: 1, relaxed: 1.35 };
const BUFFER: Record<Pace, number> = { fast: 5, moderate: 10, relaxed: 15 };

type Calibration = { paces?: Partial<Record<Pace, { avg_stops_per_day: number; avg_stay_minutes: number; avg_travel_minutes_per_stop: number }>>; generated_at?: string };

/** The pace profiles from the bundled calibration (what GET /api/plan/pace-profiles serves), for offline use. */
export function bundledPaceProfiles(): PaceProfiles {
  const cal = calibration as Calibration;
  const paces: PaceInfo[] = (["fast", "moderate", "relaxed"] as Pace[]).map((key) => {
    const m = cal.paces?.[key];
    return {
      key,
      max_stops_per_day: MAX_STOPS[key],
      stay_scale: STAY_SCALE[key],
      buffer_minutes: BUFFER[key],
      avg_stops_per_day: m?.avg_stops_per_day ?? null,
      avg_stay_minutes: m?.avg_stay_minutes ?? null,
      avg_travel_minutes_per_stop: m?.avg_travel_minutes_per_stop ?? null,
      calibrated: !!m,
    };
  });
  return { paces, calibrated_at: cal.generated_at ?? null, calibration_window_minutes: CALIBRATION_WINDOW_MINUTES, interests: [] };
}

export const toMin = (hhmm: string): number => Number(hhmm.slice(0, 2)) * 60 + Number(hhmm.slice(3, 5));
export const fromMin = (m: number): string => `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;

export function windowMinutes(windows: TimeWindow[]): number {
  return windows.reduce((s, w) => s + Math.max(0, toMin(w.end) - toMin(w.start)), 0);
}

/** About how many stops fit in `minutes` at `pace` (same rule as the backend). */
export function capacityEstimate(minutes: number, pace: Pace, profiles: PaceProfiles = bundledPaceProfiles()): number {
  const p = profiles.paces.find((x) => x.key === pace);
  const max = p?.max_stops_per_day ?? MAX_STOPS[pace];
  if (minutes <= 0) return 0;
  const stops = p?.avg_stops_per_day
    ? Math.round((p.avg_stops_per_day * minutes) / (profiles.calibration_window_minutes ?? CALIBRATION_WINDOW_MINUTES))
    : Math.floor(minutes / (60 * STAY_SCALE[pace] + 25 + BUFFER[pace]));
  return Math.max(0, Math.min(max, stops));
}

/** "About 6 stops a day, about 50 minutes at each" from the measured averages; null without a calibration. */
export function paceLine(p: PaceInfo): string | null {
  if (!p.avg_stops_per_day || !p.avg_stay_minutes) return null;
  return `About ${Math.round(p.avg_stops_per_day)} stops a day, about ${Math.round(p.avg_stay_minutes / 5) * 5} minutes at each`;
}

// ---------- the offline mock's profile plan ----------

/** The recommender category -> interest key, as in backend/app/scheduling/interests.py. */
const CATEGORY_INTEREST: Record<string, string> = {
  nature: "nature", viewpoint: "viewpoints", historical: "historic", religious: "devotional", wildlife: "wildlife",
  adventure: "adventure", museum: "museums", shopping: "food_markets", leisure: "nature",
};

const KEYWORDS: Record<string, string[]> = {
  tea: ["tea", "estate", "plantation"], waterfalls: ["waterfall", "falls"], beaches: ["beach"],
  backwaters: ["backwater", "houseboat", "kayal", "canal"], spices: ["spice", "cardamom", "pepper"],
  viewpoints: ["viewpoint", "view point", "peak", "top"], nature: ["forest", "hill", "lake", "park", "garden"],
};

function interestsOf(v: Pick<Visit, "name" | "category">): string[] {
  const text = v.name.toLowerCase();
  const out = new Set<string>();
  const byCat = CATEGORY_INTEREST[v.category];
  if (byCat) out.add(byCat);
  for (const [k, words] of Object.entries(KEYWORDS)) if (words.some((w) => text.includes(w))) out.add(k);
  return [...out];
}

function primary(v: Visit, s: Record<string, number>): string | null {
  let best: string | null = null;
  for (const k of Object.keys(INTEREST_BY_KEY)) {
    if (s[k] !== undefined && interestsOf(v).includes(k) && (best === null || s[k] > s[best])) best = k;
  }
  return best;
}

export function mixOf(itinerary: Itinerary, weights: Record<string, number>): MixShare[] {
  const s = shares(weights);
  const counts: Record<string, number> = {};
  const visits = itinerary.days.flatMap((d) => d.visits);
  for (const v of visits) {
    const k = primary(v, s) ?? "other";
    counts[k] = (counts[k] ?? 0) + 1;
  }
  const order = [...Object.keys(INTEREST_BY_KEY).filter((k) => counts[k]), ...(counts.other ? ["other"] : [])];
  return order.map((k) => ({
    key: k,
    label: INTEREST_BY_KEY[k]?.label ?? "Other",
    stops: counts[k],
    share: visits.length ? Math.round((counts[k] / visits.length) * 1000) / 1000 : 0,
    estimated: INTEREST_BY_KEY[k]?.estimated ?? false,
  }));
}

/** Reasons for the example's stops, from the same templates as backend/app/scheduling/reasons.py. */
export function reasonsOf(itinerary: Itinerary, profile: Profile): Itinerary {
  const weights = Object.fromEntries((profile.interests ?? []).map((i) => [i.key, i.weight]));
  const s = shares(weights);
  const m = profile.members;
  const who = m && (m.children || m.infants) ? "children" : m && m.elders ? "elders" : null;
  for (const day of itinerary.days) {
    day.visits.forEach((v, i) => {
      const out: VisitReason[] = [];
      if (v.mandatory) out.push({ kind: "must_visit", text: "You asked for this place" });
      const k = primary(v, s);
      if (k) {
        const def = INTEREST_BY_KEY[k];
        const pct = Math.round(s[k] * 100);
        out.push({ kind: "interest", text: def.estimated ? `Since you like ${def.label.toLowerCase()} (${pct}%, matched by name)` : `Since you like ${def.label.toLowerCase()} (${pct}%)`, weight: pct });
      }
      const win = (day.windows ?? []).find((w) => toMin(w.start) <= toMin(v.arrival) && toMin(v.departure) <= toMin(w.end));
      if (win && (profile.day_windows?.length ?? 0) > 0) out.push({ kind: "window", text: `Fits your ${win.start}-${win.end} window` });
      if (who && v.travel_minutes > 0 && v.travel_minutes <= 35) out.push({ kind: "members", text: `Short drive (${v.travel_minutes} min) for the ${who}` });
      if (profile.pace === "relaxed") out.push({ kind: "pace", text: `Relaxed pace: longer stay (${v.stay_minutes} min)` });
      if (profile.pace === "fast") out.push({ kind: "pace", text: `Fast pace: shorter stay (${v.stay_minutes} min)` });
      if (i > 0 && v.travel_minutes > 0 && v.travel_minutes <= 10) out.push({ kind: "on_the_way", text: `On the way: ${v.travel_minutes} min from the last stop` });
      if (v.entry_cost_known && v.entry_cost === 0) out.push({ kind: "budget", text: "Free entry" });
      if (out.length === 0) out.push({ kind: "recommended", text: "Ranked for your trip by the recommender" });
      v.reasons = out.slice(0, 4);
    });
  }
  return itinerary;
}

/** The mock plan for a profile: the example's stops (trimmed to the pace's daily maximum), the chosen windows shown
 * per day, the reasons and the real mix of what is left. */
export function mockProfilePlan(itinerary: Itinerary, profile: Profile | null | undefined): Itinerary {
  if (!profile) return reasonsOf(itinerary, {});
  const pace = profile.pace ?? "moderate";
  for (const day of itinerary.days) {
    if (day.visits.length > MAX_STOPS[pace]) day.visits = day.visits.slice(0, MAX_STOPS[pace]);
    const own = profile.day_windows?.find((w) => w.date === day.date);
    day.windows = own?.windows ?? [{ start: "09:00", end: "18:00" }];
  }
  itinerary.profile = { ...profile };
  reasonsOf(itinerary, profile);
  itinerary.mix = mixOf(itinerary, Object.fromEntries((profile.interests ?? []).map((i) => [i.key, i.weight])));
  return itinerary;
}
