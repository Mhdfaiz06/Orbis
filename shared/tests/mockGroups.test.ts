import { PlannerError } from "../api";
import { MockGroupApi } from "../mockGroups";
import type { MemberPrefs } from "../groups";
import { equal, ok, rejects, test } from "./harness";

const prefs = (interests: string[]): MemberPrefs => ({ interests, starred: [], pace: "balanced", budget_per_person: 3000, must_visit: [], avoid: [] });

test("mock groups: create, join, view, plan with fits; tokens never in the view", async () => {
  const api = new MockGroupApi(0);
  const created = await api.create({ name: "Friends", region: "munnar", start_date: "2026-12-19", days: 3, creator: { display_name: "Anna", preferences: prefs(["tea"]) } });
  ok(/^[A-Z2-9]{6}$/.test(created.trip_code), "six-character code");
  const ravi = await api.join(created.trip_code.toLowerCase(), "Ravi", prefs(["viewpoint", "nature"]));

  const view = await api.view(created.trip_code);
  equal(view.members.map((m) => m.display_name), ["Anna", "Ravi"], "members");
  ok(!JSON.stringify(view).includes("mock-token"), "no token in the view");

  const plan = await api.plan({ code: created.trip_code, member_id: ravi.member_id, token: ravi.member_token });
  equal(plan.itinerary.trip_code, created.trip_code, "plan carries the trip code");
  equal(plan.group.party_size, 2, "party size");
  ok(Object.values(plan.group.fits).some((names) => names.includes("Ravi")), "Ravi fits some stop");
});

test("mock groups: wrong code and wrong token are plain errors", async () => {
  const api = new MockGroupApi(0);
  await rejects(api.view("ZZZZZZ"), (e) => ok(e instanceof PlannerError && e.message.startsWith("No trip has the code ZZZZZZ"), "message"), "wrong code");
  const created = await api.create({ name: "T", region: "munnar", start_date: "2026-12-19", days: 2, creator: { display_name: "A", preferences: prefs(["tea"]) } });
  await rejects(api.plan({ code: created.trip_code, member_id: created.member_id, token: "nope" }), (e) => ok(e instanceof PlannerError, "PlannerError"), "bad token");
  await rejects(api.join(created.trip_code, "B", prefs([])), (e) => equal((e as PlannerError).message, "Pick at least one interest.", "message"), "no interests");
});
