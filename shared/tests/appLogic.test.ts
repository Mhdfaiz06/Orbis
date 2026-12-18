// Spec 15 section 10: the app's pure logic (routes and Back, day windows, trip status, trash, drafts, the wizard
// reducer and its reasons, the plan request with the profile, the dock state, the mini-map clamp and corners).
import { parentHash, parseRoute, showsDock, stepHash } from "../../app/src/logic/appRoutes";
import { normalise, presetOf, removeWindow, split, totalMinutes } from "../../app/src/logic/dayWindows";
import { clampPip, cornerPos, dockVisible, PIP_SIZE, scrollDirection } from "../../app/src/logic/dockPip";
import { DRAFT_KEY, dayOfTrip, fromTrash, groupTrips, readDraft, readTrash, toTrash, tripStatus, writeDraft } from "../../app/src/logic/tripLists";
import { blockReason, groupSize, initialWizard, membersText, suggestionsFor, toPlanRequest, wizardReducer, type WizardState } from "../../app/src/logic/wizard";
import { equal, ok, test } from "./harness";

class MemStore {
  data = new Map<string, string>();
  getItem(k: string) {
    return this.data.get(k) ?? null;
  }
  setItem(k: string, v: string) {
    this.data.set(k, v);
  }
  removeItem(k: string) {
    this.data.delete(k);
  }
}

test("routes: screens and Back one level up", () => {
  equal(parseRoute(""), { kind: "launch" }, "empty is Launch");
  equal(parseRoute("#/"), { kind: "launch" }, "#/ is Launch");
  equal(parseRoute("#/plan"), { kind: "wizard", step: "where" }, "plan starts at Where");
  equal(parseRoute("#/plan/days"), { kind: "wizard", step: "days" }, "a step");
  equal(parseRoute("#/plan/nope"), { kind: "wizard", step: "where" }, "unknown step");
  equal(parseRoute("#/preview"), { kind: "preview" }, "preview");
  equal(parseRoute("#/trip/abc%20d"), { kind: "open", id: "abc d" }, "open a trip");
  equal(parseRoute("#/trip"), { kind: "map", section: "trip" }, "old section");
  equal(parseRoute("#/map"), { kind: "map", section: null }, "map home");
  equal(parseRoute("#/nav"), { kind: "nav" }, "navigation");
  equal(parentHash({ kind: "nav" }), "#/map", "nav -> trip map");
  equal(parentHash({ kind: "map", section: null }), "#/", "map -> Launch");
  equal(parentHash({ kind: "wizard", step: "who" }), stepHash("where"), "who -> where");
  equal(parentHash({ kind: "wizard", step: "where" }), "#/", "where -> Launch");
  equal(parentHash({ kind: "preview" }), stepHash("extras"), "preview -> last step");
  ok(!showsDock({ kind: "launch" }) && !showsDock({ kind: "wizard", step: "where" }) && showsDock({ kind: "map", section: null }), "dock only inside a trip");
});

test("day windows: split, minimum sizes, overlaps, presets", () => {
  const full = [{ start: "09:00", end: "18:00" }];
  equal(presetOf(full), "full", "full day preset");
  const two = split(full)!;
  equal(two.length, 2, "split makes two windows");
  ok(two[1].start > two[0].end, "with a gap");
  equal(totalMinutes(two), 540 - 120, "a two-hour break");
  const three = split(two)!;
  equal(three.length, 3, "a third window");
  equal(split(three), null, "never more than 3");
  equal(normalise([{ start: "09:00", end: "09:30" }]).windows, [{ start: "09:00", end: "10:00" }], "widened to 60 minutes");
  const merged = normalise([{ start: "09:00", end: "12:00" }, { start: "12:10", end: "15:00" }]);
  equal(merged.windows, [{ start: "09:00", end: "15:00" }], "a gap under 30 minutes joins them");
  ok(!!merged.note, "and says so");
  equal(normalise([{ start: "03:00", end: "23:59" }]).windows, [{ start: "05:00", end: "23:00" }], "clamped to 05:00-23:00");
  equal(removeWindow([{ start: "09:00", end: "10:00" }], 0).length, 1, "the last window stays");
});

test("trip lists: status, day N of M, trash for 30 days, drafts", () => {
  const t = { itinerary_id: "a", title: "T", created_at: "2026-12-01", kind: "solo" as const, start_date: "2026-12-18", end_date: "2026-12-20" };
  equal(tripStatus(t, "2026-12-17"), "upcoming", "before");
  equal(tripStatus(t, "2026-12-19"), "current", "during");
  equal(tripStatus(t, "2026-12-21"), "past", "after");
  equal(tripStatus({}, "2026-12-21"), "upcoming", "no dates");
  equal(dayOfTrip(t, "2026-12-19"), { day: 2, of: 3 }, "day 2 of 3");
  const g = groupTrips([t, { ...t, itinerary_id: "b", start_date: "2026-11-01", end_date: "2026-11-02" }], "2026-12-19");
  equal([g.current.length, g.upcoming.length, g.past.length], [1, 0, 1], "grouped");
  const store = new MemStore();
  const now = new Date("2026-12-18T10:00:00Z");
  toTrash(t, store, now);
  equal(readTrash(store, now).length, 1, "in the trash");
  equal(readTrash(store, new Date("2027-01-20T10:00:00Z")).length, 0, "gone after 30 days");
  const back = fromTrash("a", store, now);
  equal(back.entry?.itinerary_id, "a", "restored");
  equal(readTrash(store, now).length, 0, "and out of the trash");
  writeDraft(store, { x: 1 });
  equal(readDraft<{ x: number }>(store), { x: 1 }, "draft saved");
  ok(store.data.has(DRAFT_KEY), "under orbis.draft.v1");
  writeDraft(store, null);
  equal(readDraft(store), null, "draft cleared");
});

test("wizard: Back keeps values, reasons for Next, group size, suggestions", () => {
  let s: WizardState = initialWizard("2026-12-18");
  equal(s.start_date, "2026-12-19", "starts tomorrow");
  equal(initialWizard("2026-12-18", "07:05").start_date, "2026-12-18", "starts today with the day ahead (as the old Plan form)");
  equal(initialWizard("2026-12-18", "16:00").start_date, "2026-12-18", "two hours left: still today");
  equal(initialWizard("2026-12-18", "16:05").start_date, "2026-12-19", "less than two hours left: tomorrow");
  equal(blockReason(s, "where", "2026-12-18"), "Pick a district or a place.", "where needs a place");
  s = wizardReducer(s, { type: "patch", patch: { where: { mode: "districts", district: "idukki", area: "munnar" } } });
  equal(blockReason(s, "where", "2026-12-18"), null, "now fine");
  s = wizardReducer(s, { type: "next" });
  s = wizardReducer(s, { type: "member", who: "children", delta: 1 });
  s = wizardReducer(s, { type: "member", who: "adults", delta: -5 });
  equal(s.members.adults, 1, "at least one adult");
  s = wizardReducer(s, { type: "back" });
  equal(s.step, "where", "back one step");
  equal(s.members.children, 1, "Back kept the children");
  equal(groupSize(s.members), 2, "group size is the sum");
  equal(membersText({ adults: 2, elders: 1, children: 1, infants: 0 }), "2 adults, 1 elder, 1 child", "text equivalent");
  s = wizardReducer(s, { type: "patch", patch: { group_type: "family" } });
  ok(suggestionsFor(s).some((x) => x.label === "Relaxed pace"), "family with a child suggests Relaxed");
  equal(s.pace, "moderate", "nothing applied silently");
  s = wizardReducer(s, { type: "interest", key: "nature", weight: 0 });
  equal(blockReason(s, "interests", "2026-12-18"), "Pick at least one interest.", "0 unselects");
  s = wizardReducer(s, { type: "patch", patch: { start_date: "2026-12-01" } });
  equal(blockReason(s, "days", "2026-12-18"), "The trip cannot start in the past.", "past date");
});

test("wizard: the plan request carries the profile", () => {
  let s = initialWizard("2026-12-18");
  s = wizardReducer(s, { type: "patch", patch: { where: { mode: "districts", district: "idukki", area: "munnar" }, days: 2, pace: "relaxed", step_free: true } });
  s = wizardReducer(s, { type: "interest", key: "historic", weight: 30 });
  s = wizardReducer(s, { type: "windows", day: 0, windows: [{ start: "09:00", end: "12:30" }, { start: "16:00", end: "20:00" }] });
  const r = toPlanRequest(s, []);
  equal(r.region, "munnar", "the chosen area");
  equal(r.preferences.daily_start_time, "09:00", "earliest window");
  equal(r.preferences.daily_end_time, "20:00", "latest window");
  equal(r.preferences.accessibility_required, true, "step-free");
  equal(r.profile?.day_windows?.length, 2, "a window entry per day");
  equal(r.profile?.day_windows?.[1].windows.length, 2, "same hours every day");
  equal(r.profile?.interests, [{ key: "nature", weight: 50 }, { key: "historic", weight: 30 }], "weights");
  equal(r.profile?.pace, "relaxed", "pace");
  const today = toPlanRequest({ ...s, start_date: "2026-12-18" }, [], "13:10");
  equal(today.profile?.day_windows?.[0].windows, [{ start: "16:00", end: "20:00" }], "a trip today drops windows already over");
});

test("dock: hides after 3 s on the full map and while scrolling down, never when pinned", () => {
  ok(dockVisible({ autoHide: true, idleMs: 1000, scrolledDown: false, pinned: false }), "shown at first");
  ok(!dockVisible({ autoHide: true, idleMs: 3000, scrolledDown: false, pinned: false }), "hidden after 3 s");
  ok(dockVisible({ autoHide: false, idleMs: 99999, scrolledDown: false, pinned: false }), "no auto-hide on the sheet");
  ok(!dockVisible({ autoHide: false, idleMs: 0, scrolledDown: true, pinned: false }), "hidden while scrolling down");
  ok(dockVisible({ autoHide: true, idleMs: 99999, scrolledDown: true, pinned: true }), "a field or menu pins it");
  equal(scrollDirection(100, 140, "up"), "down", "down");
  equal(scrollDirection(140, 100, "down"), "up", "up");
  equal(scrollDirection(100, 104, "down"), "down", "small moves keep the direction");
  equal(scrollDirection(50, 0, "down"), "up", "at the top");
});

test("mini-map: clamped inside the free area; corners", () => {
  const vp = { width: 375, height: 812 };
  const insets = { top: 116, bottom: 406, left: 0, right: 0 };
  equal(clampPip({ x: -50, y: -50 }, PIP_SIZE, vp, insets), { x: 16, y: 132 }, "top-left limit");
  const far = clampPip({ x: 9999, y: 9999 }, PIP_SIZE, vp, insets);
  equal(far, { x: 375 - 16 - 132, y: 812 - 406 - 16 - 176 }, "bottom-right limit above the sheet");
  equal(cornerPos("top-right", PIP_SIZE, vp, insets), { x: 227, y: 132 }, "top-right corner");
  equal(cornerPos("bottom-left", PIP_SIZE, vp, insets), { x: 16, y: 214 }, "bottom-left corner");
});
