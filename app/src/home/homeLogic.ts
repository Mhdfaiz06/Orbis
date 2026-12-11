// The map home's summary (peek) and the map's stops for one day. Pure functions.
import { duration, longDate, toMinutes } from "@shared/format";
import type { Day, Itinerary } from "@shared/types";
import type { MapStop } from "../map/types";

export function stopsOf(day: Day, activeId: string | null = null, changed: string[] = []): MapStop[] {
  return day.visits.map((v, i) => ({
    id: v.poi_id,
    lat: v.lat,
    lon: v.lon,
    label: String(i + 1),
    title: `${i + 1}. ${v.name}, ${v.arrival} to ${v.departure}`,
    done: (v.status ?? "planned") !== "planned",
    active: v.poi_id === activeId,
    changed: changed.includes(v.poi_id),
  }));
}

export interface Summary {
  title: string;
  line: string;
  /** "Next: Mattupetty Dam at 11:20" (the day being shown is today), or null. */
  next: string | null;
}

/** Peek line: "Day 1 · Thu 19 Dec", "5 stops from 09:00 to 17:10, 2 h 10 min driving", next stop by the app clock. */
export function summaryOf(itinerary: Itinerary, day: Day, nowDate: string, nowTime: string): Summary {
  const first = day.visits[0];
  const last = day.visits[day.visits.length - 1];
  const span = first && last ? ` from ${first.arrival} to ${last.departure}` : "";
  const stops = `${day.visits.length} ${day.visits.length === 1 ? "stop" : "stops"}`;
  const driving = day.totals.travel_minutes > 0 ? `, ${duration(day.totals.travel_minutes)} driving` : "";
  let next: string | null = null;
  if (day.date === nowDate) {
    const upcoming = day.visits.find((v) => (v.status ?? "planned") === "planned" && toMinutes(v.arrival) >= toMinutes(nowTime));
    if (upcoming) {
      const mins = toMinutes(upcoming.arrival) - toMinutes(nowTime);
      next = `Next: ${upcoming.name} at ${upcoming.arrival}${mins <= 180 ? ` (in ${duration(mins)})` : ""}`;
    } else if (day.visits.length) next = "All of today's stops are behind you.";
  }
  return {
    title: `${itinerary.days.length > 1 ? `Day ${day.day} · ` : ""}${longDate(day.date)}`,
    line: `${stops}${span}${driving}`,
    next,
  };
}
