import vectors from "../../tests/fixtures/interest_vectors.json";
import { allocate, allocationMix, INTERESTS, mixSentence, onlyKeys, shares } from "../interests";
import { equal, ok, test } from "./harness";

test("interests: allocation equals the backend's on the shared vectors", () => {
  for (const v of vectors as { weights: Record<string, number>; n: number; expected: Record<string, number> }[]) {
    equal(allocate(v.weights, v.n), v.expected, JSON.stringify(v.weights) + " n=" + v.n);
  }
});

test("interests: shares, only-this and the mix sentence", () => {
  const s = shares({ nature: 70, historic: 30 });
  ok(Math.abs(s.nature - 0.7) < 1e-9 && Math.abs(s.historic - 0.3) < 1e-9, "shares");
  equal(onlyKeys({ nature: 100, tea: 100, historic: 30 }), ["nature", "tea"], "several at 100 = union");
  equal(mixSentence(allocationMix({ nature: 70, historic: 30 }, 10)), "About 7 of 10 stops will be nature, 3 historic & heritage.", "sentence");
  equal(mixSentence([]), "No stops yet.", "empty");
});

test("interests: festivals is listed but not offered (no data yet)", () => {
  const f = INTERESTS.find((i) => i.key === "festivals")!;
  ok(f && !f.available, "festivals unavailable");
});
