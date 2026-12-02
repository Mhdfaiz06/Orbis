import { MOCK_PLAN, MockBackend } from "../mock";
import { equal, ok, test } from "./harness";

test("mock reportDelay: a long delay proposes dropping late stops; a short one changes nothing", async () => {
  const backend = new MockBackend(MOCK_PLAN.itinerary);
  const id = MOCK_PLAN.itinerary.itinerary_id;

  const small = await backend.reportDelay(id, { day: 1, minutes: 1, from_time: "09:00" });
  equal(small.status, "unchanged", "one minute fits");

  // Day 1 of the example ends at 15:00; four hours late runs past the 18:00 day end.
  const big = await backend.reportDelay(id, { day: 1, minutes: 240, from_time: "09:00" });
  equal(big.status, "proposal", "four hours does not fit");
  ok(big.proposal !== null && big.proposal.source === "user_delay", "user_delay proposal");
  ok((big.proposal?.changes ?? []).some((c) => c.action === "removed"), "drops at least one stop");

  const pending = await backend.proposals();
  equal(pending.map((p) => p.id), [big.proposal?.id], "in the normal pending list");
});
