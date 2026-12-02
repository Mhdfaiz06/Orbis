// Offline weather for mock mode: made-up hourly values for each trip day, shaped like the
// conditions route (V1_API_AND_DATA.md 2.5). "rain" adds the demo storm on the last day,
// 14:00-16:00, so the monitor has something to propose. Nothing here is a forecast.
import { toMinutes } from "@shared/format";
import type { DayConditions, HourWeather } from "@shared/types";

export type MockWeather = "usual" | "rain";

// Same rule of thumb as the backend (F2): rain when pop >= 60 % or >= 1 mm/h, fog under 1000 m.
export const RAIN_POP = 60;
export const RAIN_MM = 1.0;
export const HEAVY_MM = 5.0;
export const FOG_VISIBILITY_M = 1000;

const FIRST_HOUR = 6;
const LAST_HOUR = 20;
/** The demo storm: these hours on the last day ("Heavy rain 14:00-16:00"). */
const STORM_HOURS = [14, 15];

export const isRainHour = (h: HourWeather) => (h.pop ?? 0) >= RAIN_POP || (h.mm ?? 0) >= RAIN_MM;
export const isFogHour = (h: HourWeather) => h.visibility_m !== null && h.visibility_m < FOG_VISIBILITY_M;

function hourOf(dayIndex: number, hour: number, weather: MockWeather, stormDay: boolean): HourWeather {
  // A mild hill-station day: cool morning, warmest at 14:00.
  const temp = Math.round(14 + 8 * Math.max(0, 1 - Math.abs(hour - 14) / 8));
  const base: HourWeather = { hour, pop: 10 + dayIndex * 5, mm: 0, code: 1, visibility_m: 10000, temp_c: temp, wind_kmh: 8 };

  // Day 2: morning mist in the valleys.
  if (dayIndex === 1 && hour <= 8) return { ...base, code: 45, visibility_m: 700, pop: 15 };
  // Afternoons cloud over a little.
  if (hour >= 13) base.code = 3;

  if (stormDay && weather === "rain") {
    if (STORM_HOURS.includes(hour)) return { ...base, pop: 85, mm: hour === 14 ? 6.5 : 4.0, code: 65, visibility_m: 3000, temp_c: temp - 4, wind_kmh: 22 };
    if (hour === STORM_HOURS[0] - 1 || hour === STORM_HOURS[STORM_HOURS.length - 1] + 1) return { ...base, pop: 45, mm: 0.3, code: 61 };
  }
  return base;
}

/** Contiguous hour windows, e.g. [14, 15] -> [[14, 16]] (end is exclusive). */
export function windows(hours: number[]): [number, number][] {
  const out: [number, number][] = [];
  for (const h of [...hours].sort((a, b) => a - b)) {
    const last = out[out.length - 1];
    if (last && last[1] === h) last[1] = h + 1;
    else out.push([h, h + 1]);
  }
  return out;
}

export const hh = (h: number) => `${String(h).padStart(2, "0")}:00`;
export const windowText = ([a, b]: [number, number]) => `${hh(a)}–${hh(b)}`;

function summary(hours: HourWeather[]): string {
  const parts: string[] = [];
  const fog = windows(hours.filter(isFogHour).map((h) => h.hour));
  const rain = hours.filter(isRainHour);
  for (const w of fog) parts.push(w[0] <= FIRST_HOUR ? `Mist until ${hh(w[1])}` : `Mist ${windowText(w)}`);
  for (const w of windows(rain.map((h) => h.hour))) {
    const heavy = rain.some((h) => h.hour >= w[0] && h.hour < w[1] && (h.mm ?? 0) >= HEAVY_MM);
    parts.push(`${heavy ? "Heavy rain" : "Showers"} ${windowText(w)}`);
  }
  if (parts.length === 0) parts.push("Mostly dry");
  const temps = hours.map((h) => h.temp_c ?? 0);
  return `${parts.join(", ")}. ${Math.min(...temps)}–${Math.max(...temps)} °C`;
}

export function mockDays(days: { day: number; date: string }[], weather: MockWeather): DayConditions[] {
  return days.map((d, i) => {
    const hours: HourWeather[] = [];
    for (let h = FIRST_HOUR; h <= LAST_HOUR; h++) hours.push(hourOf(i, h, weather, i === days.length - 1));
    return { day: d.day, date: d.date, summary: summary(hours), source: "mock", hours };
  });
}

/** The hours of `hours` a visit from `arrival` to `departure` overlaps. */
export function overlapping(hours: HourWeather[], arrival: string, departure: string): HourWeather[] {
  const a = toMinutes(arrival);
  const b = toMinutes(departure);
  return hours.filter((h) => a < (h.hour + 1) * 60 && b > h.hour * 60);
}
