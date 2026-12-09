// Group tab rules without React. Uses the existing group client (shared/groups.ts): POST /api/trips, /join,
// PUT /members/{id}/preferences, GET /api/trips/{code}, POST /api/trips/{code}/plan, Bearer token per member.
import type { MemberPrefs } from "@shared/groups";

/** The group this device looked at last (each membership itself is stored by shared/groups.ts saveMembership). */
export const CURRENT_GROUP_KEY = "orbis.group.current";
export const GROUP_POLL_MS = 10_000;
export const MAX_STARRED = 2;
export const MAX_INTERESTS = 5;

export const PACES: { value: MemberPrefs["pace"]; label: string }[] = [
  { value: "relaxed", label: "Relaxed" },
  { value: "balanced", label: "Balanced" },
  { value: "packed", label: "Packed" },
];

export function defaultPrefs(): MemberPrefs {
  return { interests: ["nature"], starred: [], pace: "balanced", budget_per_person: 4000, must_visit: [], avoid: [] };
}

export function prefsProblem(p: MemberPrefs): string | null {
  if (p.interests.length === 0) return "Pick at least one interest.";
  if (p.interests.length > MAX_INTERESTS) return `Pick at most ${MAX_INTERESTS} interests.`;
  if (p.starred.length > MAX_STARRED) return `Star at most ${MAX_STARRED} interests.`;
  if (!(p.budget_per_person > 0)) return "Enter a budget per person above zero.";
  return null;
}

/** Toggle an interest; removing it also removes its star. */
export function toggleInterest(p: MemberPrefs, key: string): MemberPrefs {
  return p.interests.includes(key)
    ? { ...p, interests: p.interests.filter((i) => i !== key), starred: p.starred.filter((s) => s !== key) }
    : { ...p, interests: [...p.interests, key] };
}

/** Star an interest (at most two). */
export function toggleStar(p: MemberPrefs, key: string): MemberPrefs {
  if (p.starred.includes(key)) return { ...p, starred: p.starred.filter((s) => s !== key) };
  if (p.starred.length >= MAX_STARRED || !p.interests.includes(key)) return p;
  return { ...p, starred: [...p.starred, key] };
}

/** Codes are 6 characters; people type them in any case and with spaces. */
export function normaliseCode(input: string): string {
  return input.replace(/\s+/g, "").toUpperCase();
}

/** The link to send: this app with ?trip=CODE (keeps ?mock=1 in demo mode so the link works offline too). */
export function shareLink(code: string, location: Pick<Location, "origin" | "pathname" | "search">): string {
  const params = new URLSearchParams();
  if (new URLSearchParams(location.search).get("mock") === "1") params.set("mock", "1");
  params.set("trip", code);
  return `${location.origin}${location.pathname}?${params}`;
}

/** ?trip=CODE from the address, normalised, or null. */
export function tripCodeFromUrl(search: string): string | null {
  const code = new URLSearchParams(search).get("trip");
  return code ? normaliseCode(code) : null;
}

export function readCurrentGroup(): string | null {
  try {
    return window.localStorage.getItem(CURRENT_GROUP_KEY);
  } catch {
    return null;
  }
}

export function writeCurrentGroup(code: string | null): void {
  try {
    if (code) window.localStorage.setItem(CURRENT_GROUP_KEY, code);
    else window.localStorage.removeItem(CURRENT_GROUP_KEY);
  } catch {
    // blocked storage: the group is remembered for this visit only
  }
}
