import { ageText, compactCount, factChips, hoursVerified, sourceLabel } from "../placeFacts";
import type { CuratedPlace } from "../types";
import { equal, ok, test } from "./harness";

const prov = (source: string, fetched_at: string, stale = false) => ({ source, fetched_at, confidence: "source", stale });

test("place facts: ages, source labels, verified hours", () => {
  equal([ageText("2026-12-11T08:00:00", "2026-12-11T20:00"), ageText("2026-12-10T08:00:00", "2026-12-11T09:00"), ageText("2026-12-08T08:00:00", "2026-12-11T09:00")], ["today", "yesterday", "3 days ago"], "ages");
  equal(ageText(null, "2026-12-11T09:00"), null, "unknown age");
  equal([sourceLabel(prov("google", "x")), sourceLabel(prov("data_file", "x")), sourceLabel(prov("osm", "x"))], ["Google", "Our data", "OpenStreetMap"], "labels");
  ok(hoursVerified(prov("google", "x")) && !hoursVerified(prov("google", "x", true)) && !hoursVerified(prov("osm", "x")), "only fresh Google hours are verified");
  equal([compactCount(950), compactCount(1234), compactCount(31000)], ["950", "1.2k", "31k"], "counts");
});

test("place facts: plan chips name the source and age, never call other data Google's", () => {
  const place = { status: "OPERATIONAL", rating: 4.3, rating_count: 1234, provenance: { opening_hours: prov("google", "2026-12-09T10:00:00") } } as unknown as CuratedPlace;
  const chips = factChips(place, "Open 09:00–17:00", "2026-12-11T09:00");
  equal(chips.map((c) => c.text), ["Open 09:00–17:00 (Google, 2 days ago)", "Rated 4.3 by 1.2k people"], "chips");
  ok(!chips[0].warn, "fresh Google hours: no warning");
  const osm = factChips({ ...place, provenance: { opening_hours: prov("osm", "2026-12-01T10:00:00") } } as unknown as CuratedPlace, "Open 09:00–17:00", "2026-12-11T09:00");
  ok(osm[0].text.includes("OpenStreetMap") && !osm[0].text.includes("Google") && osm[0].warn === true, "OSM hours say so and are flagged");
  const gone = factChips({ ...place, status: "CLOSED_PERMANENTLY" } as unknown as CuratedPlace, null, "2026-12-11T09:00");
  equal(gone[0], { kind: "closed", text: "Closed permanently: left out of new plans", warn: true }, "closed");
});
