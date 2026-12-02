// Compare two versions of an itinerary: what the change list and the map diff show.
import { duration, rupees } from "@shared/format";
import type { Change, Itinerary, Visit } from "@shared/types";

interface Placed {
  visit: Visit;
  day: number;
  index: number;
}

function placed(itinerary: Itinerary): Map<string, Placed> {
  const out = new Map<string, Placed>();
  for (const day of itinerary.days) {
    day.visits.forEach((visit, index) => out.set(visit.poi_id, { visit, day: day.day, index }));
  }
  return out;
}

/** Removed, added, moved (other day or other neighbours) and re-timed stops, in day order. */
export function diffItineraries(before: Itinerary, after: Itinerary): Change[] {
  const a = placed(before);
  const b = placed(after);
  const changes: Change[] = [];

  for (const [id, old] of a) {
    if (!b.has(id)) {
      changes.push({ action: "removed", day: old.day, poi_id: id, name: old.visit.name, from: old.visit.arrival, to: null });
    }
  }

  for (const [id, now] of b) {
    const old = a.get(id);

    if (!old) {
      changes.push({ action: "added", day: now.day, poi_id: id, name: now.visit.name, from: null, to: now.visit.arrival });
      continue;
    }

    if (old.day !== now.day) {
      changes.push({
        action: "moved",
        day: now.day,
        poi_id: id,
        name: now.visit.name,
        from: `Day ${old.day}`,
        to: `Day ${now.day}`,
      });
    } else if (relativeIndex(before, old.day, id, after) !== relativeIndex(after, now.day, id, before)) {
      changes.push({
        action: "moved",
        day: now.day,
        poi_id: id,
        name: now.visit.name,
        from: `stop ${old.index + 1}`,
        to: `stop ${now.index + 1}`,
      });
    } else if (old.visit.stay_minutes !== now.visit.stay_minutes) {
      changes.push({
        action: "resized",
        day: now.day,
        poi_id: id,
        name: now.visit.name,
        from: duration(old.visit.stay_minutes),
        to: duration(now.visit.stay_minutes),
      });
    } else if (old.visit.arrival !== now.visit.arrival) {
      changes.push({ action: "retimed", day: now.day, poi_id: id, name: now.visit.name, from: old.visit.arrival, to: now.visit.arrival });
    }
  }

  return changes.sort((x, y) => x.day - y.day);
}

/**
 * Position of a stop among the stops its day has in both versions, so a removal or insertion
 * elsewhere in the day does not count as a move.
 */
function relativeIndex(itinerary: Itinerary, day: number, poiId: string, other: Itinerary): number {
  const otherIds = new Set((other.days.find((d) => d.day === day)?.visits ?? []).map((v) => v.poi_id));
  const ids = (itinerary.days.find((d) => d.day === day)?.visits ?? []).map((v) => v.poi_id).filter((id) => otherIds.has(id));
  return ids.indexOf(poiId);
}

/** The days whose stops or route differ (their old routes are drawn dashed). */
export function changedDays(before: Itinerary, after: Itinerary): Set<number> {
  const out = new Set<number>();
  for (const day of after.days) {
    const old = before.days.find((d) => d.day === day.day);
    const key = (vs: Visit[]) => vs.map((v) => `${v.poi_id}@${v.arrival}`).join(",");
    if (!old || key(old.visits) !== key(day.visits)) out.add(day.day);
  }
  return out;
}

function signed(n: number, unit: (v: number) => string): string {
  if (n === 0) return `±${unit(0)}`;
  return `${n > 0 ? "+" : "−"}${unit(Math.abs(n))}`;
}

/** "Removed Mattupetty Dam, added Echo point, +6 min driving" */
export function changeSummary(changes: Change[], before: Itinerary, after: Itinerary): string {
  const removed = changes.filter((c) => c.action === "removed").map((c) => c.name);
  const added = changes.filter((c) => c.action === "added").map((c) => c.name);
  const moved = changes.filter((c) => c.action === "moved").map((c) => c.name);
  const resized = changes.filter((c) => c.action === "resized").map((c) => c.name);
  const parts: string[] = [];

  if (removed.length) parts.push(`Removed ${removed.join(", ")}`);
  if (added.length) parts.push(`${parts.length ? "added" : "Added"} ${added.join(", ")}`);
  if (moved.length) parts.push(`${parts.length ? "moved" : "Moved"} ${moved.join(", ")}`);
  if (resized.length) parts.push(`${parts.length ? "changed the stay at" : "Changed the stay at"} ${resized.join(", ")}`);

  const minutes = after.totals.travel_minutes - before.totals.travel_minutes;
  const cost = after.totals.cost - before.totals.cost;
  parts.push(`${signed(minutes, (v) => duration(v))} driving`);
  if (cost !== 0) parts.push(`${signed(cost, rupees)} entry`);

  return parts.join(", ");
}

export function changeLine(c: Change): string {
  switch (c.action) {
    case "removed":
      return `Removed ${c.name} from day ${c.day}`;
    case "added":
      return `Added ${c.name} to day ${c.day} at ${c.to}`;
    case "moved":
      return `Moved ${c.name}: ${c.from} to ${c.to}`;
    case "resized":
      return `${c.name}: stay ${c.from} to ${c.to}`;
    case "retimed":
      return `${c.name} now at ${c.to} (was ${c.from})`;
    case "locked":
      return `${c.name} ${c.detail ?? "locked"}`;
    case "status":
      return `${c.name}: ${c.detail ?? c.to ?? ""}`;
    case "noted":
      return `Note on ${c.name}${c.detail ? `: ${c.detail}` : ""}`;
  }
}
