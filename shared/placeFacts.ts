// How the app states where a place fact came from and how old it is (spec 11, section 7): a source badge, "updated N
// days ago", "may be out of date" for stale Google data, "unverified" for hours that are not fresh Google hours, and
// the plan chips ("Opens 09:00–17:00 (Google, 2 days ago)", "Rated 4.3 by 1.2k people", "Closed permanently").
import type { CuratedPlace, Provenance } from "./types";

export const SOURCE_TEXT: Record<string, string> = {
  google: "Google", osm: "OpenStreetMap", wikidata: "Wikidata", wikipedia: "Wikipedia", data_file: "Our data",
  website: "Official site", web: "Web", review: "Checked", demo: "Example", llm: "AI-tagged", rules: "Our data",
};

export const REFUSAL_TEXT: Record<string, string> = {
  rate_limited: "Refreshed recently. Try again later.",
  budget_paused: "Live Google details are paused for this month. Showing saved details.",
  daily_cap: "Today's Google lookups are used up. Showing saved details.",
  budget_tight: "Google lookups are saved for trips in progress this month. Showing saved details.",
  no_key: "Live Google details are not set up on this server.",
  no_match: "Google has no listing for this place. Showing other sources.",
};

/** "today", "yesterday", "3 days ago" between a fetched_at and now (both "YYYY-MM-DDTHH:MM..."); null when unknown. */
export function ageText(fetchedAt: string | null | undefined, nowIso: string): string | null {
  if (!fetchedAt || !/^\d{4}-\d{2}-\d{2}/.test(fetchedAt)) return null;
  const day = (s: string) => Date.UTC(+s.slice(0, 4), +s.slice(5, 7) - 1, +s.slice(8, 10));
  const days = Math.round((day(nowIso) - day(fetchedAt)) / 86400000);
  if (days <= 0) return "today";
  if (days === 1) return "yesterday";
  return `${days} days ago`;
}

export function sourceLabel(prov: Provenance | undefined): string | null {
  if (!prov) return null;
  const first = prov.source.split("+")[0];
  if (prov.confidence === "llm") return "AI-tagged";
  if (prov.confidence === "verified") return "Checked";
  return SOURCE_TEXT[first] ?? first;
}

/** Hours count as verified only when they are fresh Google hours. */
export function hoursVerified(prov: Provenance | undefined): boolean {
  return !!prov && prov.source.split("+")[0] === "google" && !prov.stale;
}

/** "1.2k" style counts for chips. */
export function compactCount(n: number): string {
  if (n >= 1000) return `${(n / 1000).toFixed(n >= 10000 ? 0 : 1).replace(/\.0$/, "")}k`;
  return String(n);
}

export interface FactChip {
  kind: "hours" | "rating" | "closed";
  text: string;
  warn?: boolean;
}

/** The chips for a stop: hours of the day with source and age, rating with count, and a closed status. */
export function factChips(place: CuratedPlace, hoursText: string | null, nowIso: string): FactChip[] {
  const chips: FactChip[] = [];
  const prov = place.provenance ?? {};
  if (place.status === "CLOSED_PERMANENTLY") chips.push({ kind: "closed", text: "Closed permanently: left out of new plans", warn: true });
  else if (place.status === "CLOSED_TEMPORARILY") chips.push({ kind: "closed", text: "Closed for now", warn: true });
  if (hoursText) {
    const src = sourceLabel(prov.opening_hours);
    const age = ageText(prov.opening_hours?.fetched_at, nowIso);
    const tail = [src, age].filter(Boolean).join(", ");
    chips.push({ kind: "hours", text: `${hoursText}${tail ? ` (${tail})` : ""}`, warn: !hoursVerified(prov.opening_hours) });
  }
  if (place.rating !== null && place.rating !== undefined) {
    chips.push({ kind: "rating", text: `Rated ${place.rating.toFixed(1)}${place.rating_count ? ` by ${compactCount(place.rating_count)} people` : ""}` });
  }
  return chips;
}
