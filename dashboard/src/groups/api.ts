// Group trips (F4): POST /api/trips, join, preferences, GET trip, POST plan. Live backend only.
import { API_URL, PlannerError } from "@shared/api";
import type { PlanResponse } from "@shared/types";

export type Pace = "relaxed" | "balanced" | "packed";

export interface MemberPrefs {
  interests: string[];
  starred: string[];
  pace: Pace;
  budget_per_person: number;
  must_visit: string[];
  avoid: string[];
  mobility?: string;
}

export interface Member extends MemberPrefs {
  member_id: string;
  display_name: string;
  role: "owner" | "member";
}

export interface Satisfaction {
  member_id: string;
  name: string;
  matching_stops: number;
  fit: number;
  per_day: number[];
  served: boolean;
}

export interface TripView {
  trip: { trip_code: string; name: string; region: string; start_date: string; days: number; head_itinerary_id: string | null };
  members: Member[];
  head_itinerary_id: string | null;
  head_version: number | null;
  member_satisfaction: Satisfaction[];
  fits: Record<string, string[]>;
  warnings?: string[];
}

export interface GroupBlock {
  party_size: number;
  member_satisfaction: Satisfaction[];
  fits: Record<string, string[]>;
  warnings: string[];
  merged_preferences: Record<string, unknown> & { daily_start_time: string; daily_end_time: string; budget: number };
}

export type GroupPlanResponse = PlanResponse & { group: GroupBlock };

/** Who I am in a trip. Kept in this browser only. */
export interface Membership {
  code: string;
  member_id: string;
  token: string;
}

async function request<T>(path: string, init: RequestInit = {}, token?: string): Promise<T> {
  let response: Response;
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (token) headers.Authorization = `Bearer ${token}`;

  try {
    response = await fetch(`${API_URL}${path}`, { ...init, headers });
  } catch {
    throw new PlannerError("Could not reach the planner. Check that the backend is running.", "network");
  }

  if (response.ok) return (await response.json()) as T;

  let message = response.statusText;
  try {
    const body = await response.json();
    message = body.error?.message ?? (typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail));
  } catch {
    // keep the status text
  }

  if (response.status === 404) throw new PlannerError(message, "data");
  if (response.status === 401) throw new PlannerError("This browser is not a member of the trip any more. Join again.", "input", message);
  if (response.status === 422) throw new PlannerError(message, "input");
  throw new PlannerError("The planner failed while building the group trip.", "server", message);
}

const enc = encodeURIComponent;

export const groupApi = {
  create: (body: { name: string; region: string; start_date: string; days: number; creator: { display_name: string; preferences: MemberPrefs } }) =>
    request<{ trip_code: string; member_id: string; member_token: string; trip: TripView }>("/api/trips", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  join: (code: string, display_name: string, preferences: MemberPrefs) =>
    request<{ member_id: string; member_token: string }>(`/api/trips/${enc(code)}/join`, {
      method: "POST",
      body: JSON.stringify({ display_name, preferences }),
    }),
  update: (m: Membership, preferences: MemberPrefs) =>
    request<Member>(`/api/trips/${enc(m.code)}/members/${enc(m.member_id)}/preferences`, { method: "PUT", body: JSON.stringify(preferences) }, m.token),
  view: (code: string) => request<TripView>(`/api/trips/${enc(code)}`),
  plan: (m: Membership) => request<GroupPlanResponse>(`/api/trips/${enc(m.code)}/plan`, { method: "POST", body: "{}" }, m.token),
};

const KEY = (code: string) => `orbis.trip.${code}`;

export function savedMembership(code: string): Membership | null {
  try {
    const raw = window.localStorage.getItem(KEY(code));
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Membership;
    return parsed.token && parsed.member_id ? { ...parsed, code } : null;
  } catch {
    return null;
  }
}

export function saveMembership(m: Membership): void {
  try {
    window.localStorage.setItem(KEY(m.code), JSON.stringify(m));
  } catch {
    // private window or blocked storage: membership lasts for this page only
  }
}

export function inviteLink(code: string): string {
  const url = new URL(window.location.href);
  url.search = "";
  url.hash = "";
  url.searchParams.set("trip", code);
  return url.toString();
}
