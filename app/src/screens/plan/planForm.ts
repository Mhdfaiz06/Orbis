// Plan form logic without React (easy to port): defaults, applying a plain-language parse, validation, and building
// the POST /api/plan body. Field names follow Preferences in shared/types.ts exactly.
import type { NlParseResult, PlanRequest, Preferences } from "@shared/types";

export interface Destination {
  region: string;
  label: string;
}

/** Regions the backend has place data for. */
export const DESTINATIONS: Destination[] = [{ region: "munnar", label: "Munnar" }];

/** Interest chips. `category` maps to the recommender's preferred_categories; words without one match place text. */
export const INTERESTS: { key: string; label: string; category?: string }[] = [
  { key: "nature", label: "Nature", category: "nature" },
  { key: "tea", label: "Tea" },
  { key: "viewpoint", label: "Viewpoints", category: "viewpoint" },
  { key: "waterfalls", label: "Waterfalls" },
  { key: "heritage", label: "Heritage", category: "historical" },
  { key: "wildlife", label: "Wildlife", category: "wildlife" },
  { key: "adventure", label: "Adventure", category: "adventure" },
  { key: "religious", label: "Religious", category: "religious" },
  { key: "museum", label: "Museums", category: "museum" },
];

export const TRAVEL_MODES = [
  { value: "driving", label: "Car" },
  { value: "transit", label: "Bus and train" },
  { value: "cycling", label: "Bicycle" },
  { value: "walking", label: "Walking" },
];

export const WEATHER = [
  { value: "clear", label: "Usual weather" },
  { value: "rain", label: "Expect rain" },
];

export const MAX_DAYS = 7;

export interface FormValues {
  region: string;
  start_date: string;
  number_of_days: number;
  budget: number;
  currency: string;
  daily_start_time: string;
  daily_end_time: string;
  travel_mode: string;
  interests: string[];
  must_visit: string[];
  group_size: number;
  accessibility_required: boolean;
  weather_condition: string;
  include_lunch: boolean;
}

export type FieldName = keyof FormValues;

function addDays(isoDate: string, days: number): string {
  const [y, m, d] = isoDate.split("-").map(Number);
  const t = new Date(Date.UTC(y, m - 1, d + days));
  return t.toISOString().slice(0, 10);
}

/** `today` is the device's local date, YYYY-MM-DD. */
export function defaultValues(today: string): FormValues {
  return {
    region: DESTINATIONS[0].region,
    start_date: addDays(today, 1),
    number_of_days: 2,
    budget: 15000,
    currency: "INR",
    daily_start_time: "09:00",
    daily_end_time: "18:00",
    travel_mode: "driving",
    interests: ["nature", "tea"],
    must_visit: [],
    group_size: 2,
    accessibility_required: false,
    weather_condition: "clear",
    include_lunch: true,
  };
}

export function localToday(): string {
  const t = new Date();
  return `${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, "0")}-${String(t.getDate()).padStart(2, "0")}`;
}

/** Preferences field -> form field (destination is the region select). */
const FIELD_OF: Partial<Record<keyof Preferences, FieldName>> = {
  destination: "region",
  start_date: "start_date",
  number_of_days: "number_of_days",
  budget: "budget",
  group_size: "group_size",
  daily_start_time: "daily_start_time",
  daily_end_time: "daily_end_time",
  travel_mode: "travel_mode",
  interests: "interests",
};

export interface ParseApplied {
  values: FormValues;
  /** Fields to highlight: what the sentence did not give, or gave in a way the form cannot use. */
  attention: FieldName[];
  /** Plain notes for the person, e.g. a destination without data. */
  notes: string[];
}

/** Fill the form from a parse. Only fields the sentence gave are changed; nothing is planned. */
export function applyParse(values: FormValues, result: NlParseResult): ParseApplied {
  const p = result.preferences;
  const next: FormValues = { ...values };
  const attention = new Set<FieldName>();
  const notes: string[] = [];

  if (p.destination) {
    const match = DESTINATIONS.find((d) => d.label.toLowerCase() === p.destination?.toLowerCase());
    if (match) next.region = match.region;
    else {
      attention.add("region");
      notes.push(`Orbis has places for ${DESTINATIONS.map((d) => d.label).join(", ")} only so far; ${p.destination} is not available yet.`);
    }
  }
  if (p.start_date) next.start_date = p.start_date;
  if (p.number_of_days !== undefined) next.number_of_days = Math.min(MAX_DAYS, Math.max(1, p.number_of_days));
  if (p.number_of_days !== undefined && p.number_of_days > MAX_DAYS) {
    attention.add("number_of_days");
    notes.push(`Trips can be up to ${MAX_DAYS} days here, so ${p.number_of_days} became ${MAX_DAYS}.`);
  }
  if (p.budget !== undefined) next.budget = p.budget;
  if (p.currency) next.currency = p.currency;
  if (p.group_size !== undefined) next.group_size = p.group_size;
  if (p.daily_start_time) next.daily_start_time = p.daily_start_time;
  if (p.daily_end_time) next.daily_end_time = p.daily_end_time;
  if (p.travel_mode && TRAVEL_MODES.some((m) => m.value === p.travel_mode)) next.travel_mode = p.travel_mode;
  if (p.interests?.length) next.interests = [...new Set(p.interests.map((i) => i.toLowerCase()))];
  if (p.must_visit?.length) next.must_visit = [...new Set([...next.must_visit, ...p.must_visit])];
  if (p.accessibility_required !== undefined) next.accessibility_required = p.accessibility_required;

  for (const missing of result.missing) {
    const field = FIELD_OF[missing];
    if (field) attention.add(field);
  }

  return { values: next, attention: [...attention], notes };
}

export type FormErrors = Partial<Record<FieldName, string>>;

export function validate(v: FormValues, today: string): FormErrors {
  const errors: FormErrors = {};
  if (!DESTINATIONS.some((d) => d.region === v.region)) errors.region = "Choose a destination.";
  if (!/^\d{4}-\d{2}-\d{2}$/.test(v.start_date)) errors.start_date = "Choose a start date.";
  else if (v.start_date < today) errors.start_date = "The trip cannot start in the past.";
  if (!Number.isInteger(v.number_of_days) || v.number_of_days < 1 || v.number_of_days > MAX_DAYS) {
    errors.number_of_days = `Choose 1 to ${MAX_DAYS} days.`;
  }
  if (!(v.budget > 0)) errors.budget = "Enter a budget above zero.";
  if (!Number.isInteger(v.group_size) || v.group_size < 1 || v.group_size > 30) errors.group_size = "Enter 1 to 30 people.";
  if (!/^\d{2}:\d{2}$/.test(v.daily_start_time) || !/^\d{2}:\d{2}$/.test(v.daily_end_time)) {
    errors.daily_end_time = "Enter both times.";
  } else if (v.daily_start_time >= v.daily_end_time) {
    errors.daily_end_time = "The day has to end after it starts.";
  }
  if (v.interests.length === 0) errors.interests = "Choose at least one interest.";
  return errors;
}

export function toRequest(v: FormValues): PlanRequest {
  const destination = DESTINATIONS.find((d) => d.region === v.region)?.label ?? v.region;
  return {
    region: v.region,
    include_lunch: v.include_lunch,
    preferences: {
      destination,
      start_date: v.start_date,
      number_of_days: v.number_of_days,
      budget: v.budget,
      currency: v.currency,
      daily_start_time: v.daily_start_time,
      daily_end_time: v.daily_end_time,
      travel_mode: v.travel_mode,
      interests: v.interests,
      preferred_categories: [...new Set(INTERESTS.filter((i) => v.interests.includes(i.key) && i.category).map((i) => i.category as string))],
      must_visit: v.must_visit,
      group_size: v.group_size,
      accessibility_required: v.accessibility_required,
      weather_condition: v.weather_condition,
    },
  };
}

/** Time-based hints while the planner works (it reports no progress): [seconds, text]. */
export const PLANNING_STAGES: [number, string][] = [
  [0, "Finding places"],
  [4, "Checking weather"],
  [9, "Ranking places for you"],
  [16, "Building your route"],
  [24, "Optimising the day order"],
  [35, "Still working. Planning can take up to a minute."],
];

export function stageAt(seconds: number): string {
  return [...PLANNING_STAGES].reverse().find(([at]) => seconds >= at)?.[1] ?? PLANNING_STAGES[0][1];
}
