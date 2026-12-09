// Offline group trips for `?mock=1`, answering like the real /api/trips endpoints (shared/groups.ts). The merge is a
// simplified copy of recommender/group.py: the plan is always the Munnar example, and "fits" uses the same rule
// (interest -> category, or the interest word in the place name). Codes and tokens are made up and reproducible.
import { PlannerError } from "./api";
import { MOCK_PLAN } from "./mock";
import type { GroupBlock, GroupPlanResponse, Member, MemberPrefs, Membership, Satisfaction, TripView } from "./groups";
import type { groupApi } from "./groups";
import type { Visit } from "./types";

export type GroupApi = typeof groupApi;

const CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789";
const CATEGORY: Record<string, string> = {
  nature: "nature",
  heritage: "historical",
  historical: "historical",
  adventure: "adventure",
  wildlife: "wildlife",
  religious: "religious",
  temple: "religious",
  museum: "museum",
  viewpoint: "viewpoint",
  shopping: "shopping",
  beach: "beach",
  leisure: "leisure",
};
const PACES: MemberPrefs["pace"][] = ["relaxed", "balanced", "packed"];
const PACE_HOURS: Record<MemberPrefs["pace"], [string, string]> = { relaxed: ["10:00", "17:00"], balanced: ["09:00", "18:00"], packed: ["08:00", "20:00"] };

interface StoredMember extends Member {
  token: string;
}

interface StoredTrip {
  view: TripView["trip"];
  members: StoredMember[];
  version: number | null;
}

export function fitsMember(visit: Pick<Visit, "category" | "name">, prefs: Pick<MemberPrefs, "interests">): boolean {
  const name = visit.name.toLowerCase();
  return prefs.interests.some((i) => CATEGORY[i] === visit.category || i === visit.category || (!(i in CATEGORY) && name.includes(i)));
}

const sleep = (ms: number) => new Promise((resolve) => globalThis.setTimeout(resolve, ms));

export class MockGroupApi implements GroupApi {
  private readonly trips = new Map<string, StoredTrip>();
  private seed = 7;
  private members = 0;

  constructor(private readonly latencyMs = 150) {}

  private nextCode(): string {
    let code = "";
    for (let i = 0; i < 6; i++) {
      this.seed = (this.seed * 1103515245 + 12345) % 2147483648;
      code += CODE_ALPHABET[this.seed % CODE_ALPHABET.length];
    }
    return code;
  }

  private trip(code: string): StoredTrip {
    const trip = this.trips.get(code.trim().toUpperCase());
    if (!trip) throw new PlannerError(`No trip has the code ${code.trim().toUpperCase()}. Check the code and try again.`, "data");
    return trip;
  }

  private check(prefs: MemberPrefs) {
    if (!prefs.interests.length) throw new PlannerError("Pick at least one interest.", "input");
    if (prefs.interests.length > 5) throw new PlannerError("Pick at most 5 interests.", "input");
    if (prefs.starred.length > 2) throw new PlannerError("Star at most 2 interests.", "input");
    if (!(prefs.budget_per_person > 0)) throw new PlannerError("budget_per_person must be greater than zero.", "input");
  }

  private addMember(trip: StoredTrip, display_name: string, preferences: MemberPrefs, role: Member["role"]): StoredMember {
    this.check(preferences);
    this.members += 1;
    const member: StoredMember = { member_id: `m${this.members}`, display_name, role, token: `mock-token-${this.members}`, ...preferences };
    trip.members.push(member);
    return member;
  }

  private auth(m: Membership): { trip: StoredTrip; member: StoredMember } {
    const trip = this.trip(m.code);
    const member = trip.members.find((x) => x.member_id === m.member_id);
    if (!member || member.token !== m.token) throw new PlannerError("This browser is not a member of the trip any more. Join again.", "input");
    return { trip, member };
  }

  private visits(): Visit[] {
    return MOCK_PLAN.itinerary.days.flatMap((d) => d.visits);
  }

  private satisfaction(trip: StoredTrip): { member_satisfaction: Satisfaction[]; fits: Record<string, string[]> } {
    const days = MOCK_PLAN.itinerary.days;
    const all = this.visits();
    const fits: Record<string, string[]> = {};
    const member_satisfaction = trip.members.map((m) => {
      const perDay = days.map((d) => d.visits.filter((v) => fitsMember(v, m)).length);
      const matching = perDay.reduce((a, b) => a + b, 0);
      return {
        member_id: m.member_id,
        name: m.display_name,
        matching_stops: matching,
        fit: all.length ? Math.round((matching / all.length) * 100) / 100 : 0,
        per_day: perDay,
        served: perDay.every((n) => n >= 1),
      };
    });
    if (trip.version !== null) {
      for (const v of all) fits[v.poi_id] = trip.members.filter((m) => fitsMember(v, m)).map((m) => m.display_name);
    }
    return { member_satisfaction, fits };
  }

  private viewOf(trip: StoredTrip): TripView {
    const public_members: Member[] = trip.members.map(({ token: _token, ...m }) => m);
    const { member_satisfaction, fits } = this.satisfaction(trip);
    return {
      trip: { ...trip.view },
      members: public_members,
      head_itinerary_id: trip.view.head_itinerary_id,
      head_version: trip.version,
      member_satisfaction: trip.version === null ? [] : member_satisfaction,
      fits,
      warnings: [],
    };
  }

  /** Demo: a trip already organised by "Anna", so joining with a code works in a fresh page (each page has its own
   * in-memory mock). Returns the code; the same on every load. */
  seedDemoTrip(startDate: string): string {
    const code = this.nextCode();
    const trip: StoredTrip = {
      view: { trip_code: code, name: "Munnar with Anna", region: "munnar", start_date: startDate, days: 3, head_itinerary_id: null },
      members: [],
      version: null,
    };
    this.trips.set(code, trip);
    this.addMember(trip, "Anna", { interests: ["tea", "viewpoint"], starred: ["tea"], pace: "relaxed", budget_per_person: 5000, must_visit: [], avoid: [] }, "owner");
    return code;
  }

  create: GroupApi["create"] = async (body) => {
    await sleep(this.latencyMs);
    const code = this.nextCode();
    const trip: StoredTrip = {
      view: { trip_code: code, name: body.name, region: body.region, start_date: body.start_date, days: body.days, head_itinerary_id: null },
      members: [],
      version: null,
    };
    this.trips.set(code, trip);
    const member = this.addMember(trip, body.creator.display_name, body.creator.preferences, "owner");
    return { trip_code: code, member_id: member.member_id, member_token: member.token, trip: this.viewOf(trip) };
  };

  join: GroupApi["join"] = async (code, display_name, preferences) => {
    await sleep(this.latencyMs);
    const trip = this.trip(code);
    const member = this.addMember(trip, display_name, preferences, "member");
    return { member_id: member.member_id, member_token: member.token };
  };

  update: GroupApi["update"] = async (m, preferences) => {
    await sleep(this.latencyMs);
    const { member } = this.auth(m);
    this.check(preferences);
    Object.assign(member, preferences);
    const { token: _token, ...rest } = member;
    return rest;
  };

  view: GroupApi["view"] = async (code) => {
    await sleep(this.latencyMs);
    return this.viewOf(this.trip(code));
  };

  plan: GroupApi["plan"] = async (m) => {
    await sleep(this.latencyMs * 4);
    const { trip } = this.auth(m);
    trip.version = (trip.version ?? 0) + 1;
    trip.view.head_itinerary_id = MOCK_PLAN.itinerary.itinerary_id;
    const pace = trip.members.map((x) => x.pace).sort((a, b) => PACES.indexOf(a) - PACES.indexOf(b))[0] ?? "balanced";
    const perPerson = Math.min(...trip.members.map((x) => x.budget_per_person));
    const { member_satisfaction, fits } = this.satisfaction(trip);
    const group: GroupBlock = {
      party_size: trip.members.length,
      member_satisfaction,
      fits,
      warnings: member_satisfaction
        .filter((s) => !s.served)
        .map((s) => `${s.name} has a day with no stop matching their interests.`),
      merged_preferences: {
        daily_start_time: PACE_HOURS[pace][0],
        daily_end_time: PACE_HOURS[pace][1],
        budget: perPerson * trip.members.length,
        pace,
      },
    };
    // The example is dated November 2026; it is moved to the group trip's own start date.
    const [y, mo, d] = trip.view.start_date.split("-").map(Number);
    const days = MOCK_PLAN.itinerary.days.map((day, i) => ({ ...day, date: new Date(Date.UTC(y, mo - 1, d + i)).toISOString().slice(0, 10) }));
    const response: GroupPlanResponse = {
      ...MOCK_PLAN,
      itinerary: { ...MOCK_PLAN.itinerary, days, trip_code: trip.view.trip_code },
      group,
    };
    return JSON.parse(JSON.stringify(response)) as GroupPlanResponse;
  };
}
