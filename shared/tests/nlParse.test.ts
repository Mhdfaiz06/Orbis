import { MOCK_PLAN, MockBackend } from "../mock";
import { MockRuntime } from "../mockRuntime";
import { MAX_TEXT, parseTripText } from "../nlParse";
import { ApiError } from "../runtimeApi";
import { equal, ok, rejects, test } from "./harness";

const TODAY = "2026-12-02";
const CONTRACT_SENTENCE = "3 days in Munnar from 19 December, we love tea and waterfalls, budget 20000, no long drives";

test("contract example sentence (API_V2.md section 7)", () => {
  const result = parseTripText(CONTRACT_SENTENCE, TODAY);
  equal(result.preferences, {
    destination: "Munnar",
    start_date: "2026-12-19",
    number_of_days: 3,
    budget: 20000,
    interests: ["tea", "waterfalls"],
  }, "preferences");
  equal(result.missing, ["group_size"], "missing");
  equal(result.assumptions, ["Year taken as 2026", "Budget taken as rupees"], "assumptions");
  equal(result.source, "rules", "source");
});

test("contract acceptance check: destination, days and interests from the short sentence", () => {
  const result = parseTripText("3 days in Munnar, tea and waterfalls", TODAY);
  equal(result.preferences.destination, "Munnar", "destination");
  equal(result.preferences.number_of_days, 3, "days");
  equal(result.preferences.interests, ["tea", "waterfalls"], "interests");
  equal(result.missing, ["start_date", "budget", "group_size"], "missing");
});

test("nothing is invented: an empty-ish sentence fills nothing and lists every required field", () => {
  const result = parseTripText("somewhere nice please", TODAY);
  equal(result.preferences, {}, "no preferences");
  equal(result.missing, ["destination", "start_date", "number_of_days", "budget", "group_size"], "all missing");
  equal(result.assumptions, [], "no assumptions");
});

test("a date that has passed this year rolls to next year, and says so", () => {
  const result = parseTripText("Munnar on 5 March", TODAY);
  equal(result.preferences.start_date, "2027-03-05", "next year");
  ok(result.assumptions.includes("Year taken as 2027"), "assumption listed");
});

test("explicit year, ISO date and impossible dates", () => {
  equal(parseTripText("from December 20, 2026", TODAY).preferences.start_date, "2026-12-20", "month first with year");
  equal(parseTripText("start 2026-12-24", TODAY).preferences.start_date, "2026-12-24", "ISO");
  equal(parseTripText("on 31 February", TODAY).preferences.start_date, undefined, "no 31 Feb");
});

test("nights, weekend, people, friends, currency and hours", () => {
  const a = parseTripText("2 nights in Kochi for 4 people with ₹15,000, 8am to 6pm, wheelchair access", TODAY);
  equal(a.preferences.number_of_days, 3, "2 nights -> 3 days");
  ok(a.assumptions.includes("2 nights taken as 3 days"), "nights assumption");
  equal(a.preferences.destination, "Kochi", "destination");
  equal(a.preferences.group_size, 4, "people");
  equal(a.preferences.budget, 15000, "budget with symbol and comma");
  equal(a.preferences.currency, "INR", "currency from the symbol");
  ok(!a.assumptions.includes("Budget taken as rupees"), "no rupee assumption when stated");
  equal(a.preferences.daily_start_time, "08:00", "start");
  equal(a.preferences.daily_end_time, "18:00", "end");
  equal(a.preferences.accessibility_required, true, "accessibility");

  const b = parseTripText("a weekend in Alleppey with 3 friends, budget 20k", TODAY);
  equal(b.preferences.number_of_days, 2, "weekend");
  equal(b.preferences.destination, "Alappuzha", "alias");
  equal(b.preferences.group_size, 4, "friends plus you");
  equal(b.preferences.budget, 20000, "20k");
});

test("text over 600 characters is cut, and that is listed", () => {
  const long = `3 days in Munnar ${"x".repeat(MAX_TEXT)} budget 5000`;
  const result = parseTripText(long, TODAY);
  equal(result.preferences.budget, undefined, "budget beyond the cut is not read");
  ok(result.assumptions.some((a) => a.includes(String(MAX_TEXT))), "cut is listed");
});

test("mock nlParse: same answer as the rules, and an empty text is a 422", async () => {
  const runtime = new MockRuntime(() => new MockBackend(MOCK_PLAN.itinerary), { today: TODAY, latencyMs: 0 });
  const result = await runtime.nlParse(CONTRACT_SENTENCE);
  equal(result, parseTripText(CONTRACT_SENTENCE, TODAY), "same as parseTripText");
  await rejects(runtime.nlParse("   "), (e) => {
    equal((e as ApiError).code, "validation", "code");
    equal((e as ApiError).status, 422, "status");
  }, "empty text");
});
