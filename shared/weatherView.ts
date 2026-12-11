// How the app shows weather: one "sky" per hour (clear, cloudy, fog, rain, heavy rain, storm, hot), from either the
// backend's /api/weather rows (a condition string) or the conditions report's hours (WMO code, rain, visibility).
// Same thresholds as the backend (services/weather.py condition_from_wmo, mockWeather.ts F2 rules).
import { FOG_VISIBILITY_M, HEAVY_MM, RAIN_MM, RAIN_POP } from "./mockWeather";
import type { HourWeather } from "./types";

export type Sky = "clear" | "cloudy" | "fog" | "rain" | "heavy_rain" | "storm" | "hot" | "unknown";

/** One hour from GET /api/weather. */
export interface WeatherHour {
  at: string;
  condition: string;
  precipitation_mm: number | null;
  temp_c?: number | null;
}

/** GET /api/weather?lat&lon&day */
export interface WeatherReply {
  /** open-meteo | mock | sim */
  provider: string;
  condition: string;
  hourly: WeatherHour[];
}

export const SKY_LABEL: Record<Sky, string> = {
  clear: "Clear",
  cloudy: "Cloudy",
  fog: "Fog",
  rain: "Rain",
  heavy_rain: "Heavy rain",
  storm: "Thunderstorm",
  hot: "Hot",
  unknown: "Weather unknown",
};

/** Icon names in app/src/shell/icons.tsx. */
export const SKY_ICON: Record<Sky, string> = {
  clear: "sun",
  cloudy: "cloud",
  fog: "fog",
  rain: "rain",
  heavy_rain: "rain",
  storm: "storm",
  hot: "sun",
  unknown: "cloud",
};

/** Rain-like skies get the warning colour. */
export const isWet = (s: Sky) => s === "rain" || s === "heavy_rain" || s === "storm";

export function skyOfCondition(condition: string | null | undefined): Sky {
  switch ((condition ?? "").toLowerCase()) {
    case "clear":
    case "sunny":
      return "clear";
    case "cloudy":
    case "overcast":
      return "cloudy";
    case "fog":
    case "mist":
      return "fog";
    case "rain":
    case "drizzle":
      return "rain";
    case "heavy_rain":
      return "heavy_rain";
    case "storm":
    case "thunderstorm":
      return "storm";
    case "hot":
      return "hot";
    default:
      return "unknown";
  }
}

/** One hour of the conditions report (WMO code, chance and amount of rain, visibility). */
export function skyOfHour(h: HourWeather): Sky {
  const code = h.code;
  if (code !== null && code >= 95) return "storm";
  if ((code !== null && [65, 67, 82].includes(code)) || (h.mm ?? 0) >= HEAVY_MM) return "heavy_rain";
  if ((code !== null && ((code >= 51 && code <= 67) || (code >= 80 && code <= 82))) || (h.pop ?? 0) >= RAIN_POP || (h.mm ?? 0) >= RAIN_MM) return "rain";
  if ((code !== null && (code === 45 || code === 48)) || (h.visibility_m !== null && h.visibility_m < FOG_VISIBILITY_M)) return "fog";
  if (h.temp_c !== null && h.temp_c >= 35) return "hot";
  if (code === null) return "unknown";
  return code <= 1 ? "clear" : "cloudy";
}

/** The /api/weather row for the hour of `nowIso` ("YYYY-MM-DDTHH:MM..."), or null when the reply has no such hour. */
export function hourNow(reply: WeatherReply, nowIso: string): WeatherHour | null {
  const key = nowIso.slice(0, 13);
  const exact = reply.hourly.find((h) => h.at.slice(0, 13) === key);
  if (exact) return exact;
  // Some sources (the offline demo) give daytime hours only: take the nearest hour of the same day.
  const day = nowIso.slice(0, 10);
  const hour = Number(nowIso.slice(11, 13));
  const same = reply.hourly.filter((h) => h.at.slice(0, 10) === day);
  if (!same.length || !Number.isFinite(hour)) return null;
  return same.reduce((best, h) => (Math.abs(Number(h.at.slice(11, 13)) - hour) < Math.abs(Number(best.at.slice(11, 13)) - hour) ? h : best));
}

/** The report hour when a stop starts ("HH:MM" arrival), or null when the day has no row for that hour. */
export function hourAt(hours: HourWeather[], arrival: string): HourWeather | null {
  const hour = Number(arrival.slice(0, 2));
  if (!Number.isFinite(hour)) return null;
  return hours.find((h) => h.hour === hour) ?? null;
}

/** "Rain · 19°" / "Clear" */
export function skyText(sky: Sky, tempC: number | null | undefined): string {
  return tempC === null || tempC === undefined ? SKY_LABEL[sky] : `${SKY_LABEL[sky]} · ${Math.round(tempC)}°`;
}
