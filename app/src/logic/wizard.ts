// Spec 15 section 4: one store for the whole wizard. A reducer (Back never wipes a step), the one-line reason Next
// is disabled, the group-type suggestions, and the POST /api/plan body with the spec 16 profile. Pure functions.
import type { CrowdPolicy, GroupType, Members, Pace, PlanRequest, Profile, RegionInfo, TimeWindow } from "../../../shared/types";
import { INTEREST_BY_KEY } from "../../../shared/interests";
import { normalise, PRESETS, totalMinutes } from "./dayWindows";
import { STEPS, type StepId } from "./appRoutes";

export const MAX_DAYS = 7;
export const MAX_PEOPLE = 30;

export interface WizardState {
  version: 1;
  step: StepId;
  /** Steps the person has passed with Next (the stepper marks them done and lets them jump back). */
  done: StepId[];
  where: { mode: "kerala" | "districts"; district: string | null; area: string | null };
  members: Members;
  group_type: GroupType | null;
  step_free: boolean;
  start_date: string;
  days: number;
  same_every_day: boolean;
  /** windows per day (index 0 = the first day); with same_every_day only [0] is edited and copied */
  windows: TimeWindow[][];
  interests: Record<string, number>;
  must_visit: string[];
  pace: Pace;
  crowd_policy: CrowdPolicy;
  budget: number;
  budget_per_person: boolean;
  travel_mode: string;
  start: { kind: "default" | "here" | "place"; label?: string; lat?: number; lon?: number };
  include_lunch: boolean;
  weather: "clear" | "rain";
  free_text: string;
  /** Chips the plain-language parse produced (removable). */
  parsed: { field: string; label: string }[];
  /** Suggestions from the group type, shown as chips and applied only when tapped. */
  suggestions_seen: GroupType | null;
}

export function addDays(iso: string, n: number): string {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d + n)).toISOString().slice(0, 10);
}

/** Default day end, and how much of today must be left for the trip to start today (as the old Plan form did). */
const DEFAULT_DAY_END = "18:00";
const MIN_DAY_LEFT_MINUTES = 120;
const minutesOf = (hhmm: string): number => Number(hhmm.slice(0, 2)) * 60 + Number(hhmm.slice(3, 5));

/** `earliest`: the next start slot today (shared/clock earliestStart), or null when today is over. The trip starts
 * today when at least two hours of the day are left, otherwise tomorrow. */
export function initialWizard(today: string, earliest: string | null = null): WizardState {
  const startToday = earliest !== null && minutesOf(DEFAULT_DAY_END) - minutesOf(earliest) >= MIN_DAY_LEFT_MINUTES;
  return {
    version: 1,
    step: "where",
    done: [],
    where: { mode: "districts", district: null, area: null },
    members: { adults: 2, elders: 0, children: 0, infants: 0 },
    group_type: null,
    step_free: false,
    start_date: startToday ? today : addDays(today, 1),
    days: 2,
    same_every_day: true,
    windows: [PRESETS.full.windows],
    interests: { nature: 50 },
    must_visit: [],
    pace: "moderate",
    crowd_policy: "quiet_times",
    budget: 15000,
    budget_per_person: false,
    travel_mode: "driving",
    start: { kind: "default" },
    include_lunch: true,
    weather: "clear",
    free_text: "",
    parsed: [],
    suggestions_seen: null,
  };
}

export type WizardAction =
  | { type: "go"; step: StepId }
  | { type: "next" }
  | { type: "back" }
  | { type: "patch"; patch: Partial<WizardState> }
  | { type: "member"; who: keyof Members; delta: number }
  | { type: "windows"; day: number; windows: TimeWindow[] }
  | { type: "copyToAll" }
  | { type: "days"; days: number }
  | { type: "interest"; key: string; weight: number }
  | { type: "balance" }
  | { type: "restore"; state: WizardState };

const MIN_MEMBER: Record<keyof Members, number> = { adults: 1, elders: 0, children: 0, infants: 0 };

export function groupSize(m: Members): number {
  return m.adults + m.elders + m.children + m.infants;
}

export function windowsForDay(s: WizardState, day: number): TimeWindow[] {
  return (s.same_every_day ? s.windows[0] : s.windows[day] ?? s.windows[0]) ?? PRESETS.full.windows;
}

export function wizardReducer(s: WizardState, a: WizardAction): WizardState {
  switch (a.type) {
    case "go":
      return { ...s, step: a.step };
    case "next": {
      const i = STEPS.indexOf(s.step);
      const done = s.done.includes(s.step) ? s.done : [...s.done, s.step];
      return { ...s, done, step: STEPS[Math.min(STEPS.length - 1, i + 1)] };
    }
    case "back": {
      const i = STEPS.indexOf(s.step);
      return { ...s, step: STEPS[Math.max(0, i - 1)] };
    }
    case "patch":
      return { ...s, ...a.patch };
    case "member": {
      const next = Math.max(MIN_MEMBER[a.who], s.members[a.who] + a.delta);
      const members = { ...s.members, [a.who]: next };
      if (groupSize(members) > MAX_PEOPLE) return s;
      return { ...s, members };
    }
    case "windows": {
      const ws = normalise(a.windows).windows;
      if (s.same_every_day) return { ...s, windows: [ws] };
      const all = Array.from({ length: s.days }, (_, i) => s.windows[i] ?? s.windows[0]);
      all[a.day] = ws;
      return { ...s, windows: all };
    }
    case "copyToAll": {
      const first = s.windows[0];
      return { ...s, windows: Array.from({ length: s.days }, () => first.map((w) => ({ ...w }))) };
    }
    case "days": {
      const days = Math.max(1, Math.min(MAX_DAYS, a.days));
      return { ...s, days, windows: s.same_every_day ? s.windows : Array.from({ length: days }, (_, i) => s.windows[i] ?? s.windows[0]) };
    }
    case "interest": {
      const interests = { ...s.interests };
      const w = Math.max(0, Math.min(100, Math.round(a.weight)));
      if (w === 0) delete interests[a.key];
      else interests[a.key] = w;
      return { ...s, interests };
    }
    case "balance": {
      const keys = Object.keys(s.interests);
      return { ...s, interests: Object.fromEntries(keys.map((k) => [k, 50])) };
    }
    case "restore":
      return a.state;
  }
}

/** The region the backend plans: the chosen area (e.g. Munnar) or the district. */
export function planRegion(s: WizardState): string | null {
  return s.where.area ?? s.where.district;
}

/** Why Next is disabled on this step, or null. `today` is the app clock's date. */
export function blockReason(s: WizardState, step: StepId, today: string, regions: RegionInfo[] = []): string | null {
  switch (step) {
    case "where": {
      const key = planRegion(s);
      if (!key) return "Pick a district or a place.";
      const r = regions.find((x) => x.key === key);
      if (r && r.place_count === 0) return `${r.label} has no place data yet. Pick another district.`;
      return null;
    }
    case "who":
      return s.members.adults < 1 ? "At least one adult travels." : null;
    case "days":
      if (!/^\d{4}-\d{2}-\d{2}$/.test(s.start_date)) return "Pick a start date.";
      if (s.start_date < today) return "The trip cannot start in the past.";
      return null;
    case "interests":
      return Object.keys(s.interests).length === 0 ? "Pick at least one interest." : null;
    case "pace":
      return null;
    case "extras":
      return s.budget > 0 ? null : "Enter a budget above zero.";
  }
}

/** The first step that still blocks planning (for Proceed from the last step), or null. */
export function firstBlocked(s: WizardState, today: string, regions: RegionInfo[] = []): StepId | null {
  return STEPS.find((st) => blockReason(s, st, today, regions) !== null) ?? null;
}

/** Group type -> suggestions shown as chips (never applied silently). */
export function suggestionsFor(s: WizardState): { label: string; patch: Partial<WizardState> }[] {
  const kids = s.members.children + s.members.infants > 0;
  switch (s.group_type) {
    case "family":
      return [
        ...(kids || s.members.elders > 0 ? [{ label: "Relaxed pace", patch: { pace: "relaxed" as Pace } }] : []),
        { label: "Avoid crowded places", patch: { crowd_policy: "avoid" as CrowdPolicy } },
      ];
    case "seniors":
      return [
        { label: "Relaxed pace", patch: { pace: "relaxed" as Pace } },
        { label: "Step-free access", patch: { step_free: true } },
      ];
    case "friends":
      return [{ label: "Fast pace", patch: { pace: "fast" as Pace } }];
    case "couple":
      return [{ label: "Visit at quiet times", patch: { crowd_policy: "quiet_times" as CrowdPolicy } }];
    default:
      return [];
  }
}

/** "2 adults, 1 elder, 1 child": the person row's text equivalent. */
export function membersText(m: Members): string {
  const part = (n: number, one: string, many: string) => (n > 0 ? `${n} ${n === 1 ? one : many}` : null);
  return [part(m.adults, "adult", "adults"), part(m.elders, "elder", "elders"), part(m.children, "child", "children"), part(m.infants, "infant", "infants")]
    .filter(Boolean)
    .join(", ");
}

export function profileOf(s: WizardState): Profile {
  const dates = Array.from({ length: s.days }, (_, i) => addDays(s.start_date, i));
  return {
    members: s.members,
    group_type: s.group_type,
    districts: s.where.district ? [s.where.district] : [],
    day_windows: dates.map((date, i) => ({ date, windows: windowsForDay(s, i) })),
    interests: Object.entries(s.interests).map(([key, weight]) => ({ key, weight })),
    pace: s.pace,
    crowd_policy: s.crowd_policy,
    needs: { step_free: s.step_free },
  };
}

/** The POST /api/plan body. `earliest`: the next 5-minute slot today when the trip starts today (hard rule 0). */
export function toPlanRequest(s: WizardState, regions: RegionInfo[], earliest: string | null = null): PlanRequest {
  const region = planRegion(s) ?? "munnar";
  const label = regions.find((r) => r.key === region)?.label ?? region.charAt(0).toUpperCase() + region.slice(1);
  const all = Array.from({ length: s.days }, (_, i) => windowsForDay(s, i));
  const first = all.map((w) => w[0].start).sort()[0];
  const last = all.map((w) => w[w.length - 1].end).sort().reverse()[0];
  const size = groupSize(s.members);
  const budget = s.budget_per_person ? s.budget * size : s.budget;
  const profile = profileOf(s);
  if (earliest) {
    // the first day cannot start before now: its windows start at `earliest` at the soonest
    const d0 = profile.day_windows![0];
    d0.windows = normalise(d0.windows.filter((w) => w.end > earliest).map((w) => (w.start < earliest ? { ...w, start: earliest } : w))).windows;
  }
  return {
    region,
    include_lunch: s.include_lunch,
    ...(s.start.kind !== "default" && s.start.lat !== undefined && s.start.lon !== undefined ? { start: { lat: s.start.lat, lon: s.start.lon } } : {}),
    preferences: {
      destination: label,
      start_date: s.start_date,
      number_of_days: s.days,
      budget,
      currency: "INR",
      daily_start_time: earliest && earliest > first ? earliest : first,
      daily_end_time: last,
      travel_mode: s.travel_mode,
      interests: Object.keys(s.interests),
      preferred_categories: [],
      must_visit: s.must_visit,
      group_size: size,
      accessibility_required: s.step_free,
      weather_condition: s.weather,
    },
    profile,
  };
}

/** The summary under the preview title and on the Review: what the plan was asked for. */
export function wizardSummary(s: WizardState, regions: RegionInfo[]): string[] {
  const region = planRegion(s);
  const label = regions.find((r) => r.key === region)?.label ?? region ?? "";
  const interests = Object.entries(s.interests)
    .sort((a, b) => b[1] - a[1])
    .map(([k, w]) => `${INTEREST_BY_KEY[k]?.label ?? k} ${w}`)
    .join(", ");
  return [
    label,
    `${s.days} day${s.days === 1 ? "" : "s"} from ${s.start_date}`,
    membersText(s.members),
    interests,
    `${s.pace} pace`,
  ];
}

export function dayMinutes(s: WizardState, day: number): number {
  return totalMinutes(windowsForDay(s, day));
}

export function isWizardState(v: unknown): v is WizardState {
  const s = v as Partial<WizardState> | null;
  return !!s && s.version === 1 && typeof s.start_date === "string" && !!s.members && Array.isArray(s.windows) && !!s.where;
}
