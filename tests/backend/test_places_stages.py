"""Curated place details: the normalisers (stage 2), taxonomy (stage 3) and stages 4-6, plus the fixture end-to-end
"Athirappilly Waterfalls": three source records -> one curated record with provenance. No network."""

import json
from pathlib import Path

import pytest

from backend.app.places.models import CONF_LLM, SourceRecord
from backend.app.places.normalize import (google_hours, hours_today, normalise_address, normalise_phone,
                                          normalise_url, osm_hours)
from backend.app.places.pipeline import (compare_name, match_score, run_pipeline, stage4_match, stage5_unify,
                                         stage6_verify)
from backend.app.places.sources import bbox_search, google_record, stored_record, wikidata_record
from backend.app.places.taxonomy import map_taxonomy, parse_llm

FIX = Path(__file__).resolve().parents[1] / "fixtures" / "places"
T = "2026-12-10T09:00:00"


def _google():
    return json.loads((FIX / "athirappilly_google.json").read_text(encoding="utf-8"))


def _wikidata():
    data = json.loads((FIX / "athirappilly_wikidata.json").read_text(encoding="utf-8"))
    return data["entities"]["Q_fixture_athirappilly"]


STORED = {"poi_id": "thrissur_007", "name": "Athirappilly Waterfalls", "category": "nature", "subcategory": None,
          "wikidata_id": "Q_fixture_athirappilly", "latitude": 10.28500, "longitude": 76.56940,
          "description": "Waterfall on the Chalakudy river."}


def rec(**kw):
    base = dict(source="osm", source_id="x", name="Place", lat=10.0, lon=76.5, fetched_at=T)
    base.update(kw)
    return SourceRecord(**base)


# ------------------------------------------------------------------ stage 2: normalisers

@pytest.mark.parametrize("raw,want", [
    ("+91 480 276 9888", "+914802769888"),
    ("0480 276 9888", "+914802769888"),
    ("9447012345", "+919447012345"),
    ("919447012345", "+919447012345"),
    ("0091 94470 12345", "+919447012345"),
    ("04802769888 / 04802769889", "+914802769888"),
    ("12345", None),
    ("", None),
    (None, None),
    ("call us", None),
])
def test_phone_e164_india_default(raw, want):
    assert normalise_phone(raw) == want


@pytest.mark.parametrize("raw,want", [
    ("http://WWW.Example.IN/?utm_source=x&id=3#top", "https://www.example.in?id=3"),
    ("keralatourism.org/destination/", "https://keralatourism.org/destination/"),
    ("https://example.in/", "https://example.in"),
    ("ftp://example.in", None),
    ("not a url", None),
    (None, None),
])
def test_url_https_lower_host_no_tracking(raw, want):
    assert normalise_url(raw) == want


def test_address_parts_only_when_recognisable():
    a = normalise_address("Athirappilly, Kerala 680721, India")
    assert a["line"] == "Athirappilly, Kerala 680721, India"
    assert a["parts"] == {"postal_code": "680721", "state": "Kerala", "country": "IN", "locality": "Athirappilly"}
    assert normalise_address("  ") is None


def test_google_hours_periods_open_now_and_24h():
    h = google_hours(_google()["regularOpeningHours"], {"openNow": False, "specialDays": [{"date": {"year": 2026, "month": 12, "day": 25}}]})
    assert {"day": "mon", "open": "08:00", "close": "17:00"} in h["periods"] and len(h["periods"]) == 7
    assert h["open_now"] is False and h["special_days"] == ["2026-12-25"]
    all_day = google_hours({"periods": [{"open": {"day": 0, "hour": 0, "minute": 0}}]})
    assert all_day["periods"] == [{"day": "sun", "open": "00:00", "close": "24:00"}]
    assert google_hours(None) is None and google_hours({"periods": []}) is None


def test_osm_hours_common_forms_only():
    h = osm_hours("Mo-Fr 09:00-17:00; Sa 10:00-13:00")
    assert hours_today(h, 0) == [{"day": "mon", "open": "09:00", "close": "17:00"}]
    assert hours_today(h, 5) == [{"day": "sat", "open": "10:00", "close": "13:00"}]
    assert hours_today(h, 6) == []
    assert len(osm_hours("24/7")["periods"]) == 7
    assert osm_hours("sunrise-sunset") is None  # unparseable: None, the raw text stays in the source record


# ------------------------------------------------------------------ stage 3: taxonomy

def test_taxonomy_google_type_wins_and_sets_subcategory():
    t = map_taxonomy([rec(source="google", types=["hindu_temple", "place_of_worship"], name="Sree Krishna Temple")])
    assert (t.category, t.subcategory, t.confidence, t.reason) == ("worship_site", "temple", "rule", None)


def test_taxonomy_stored_category_maps_back_to_the_taxonomy():
    t = map_taxonomy([rec(hints=["category=shopping"])])
    assert t.category == "local_market" and t.source == "osm"


def test_taxonomy_unknown_is_flagged_not_guessed():
    t = map_taxonomy([rec(name="Kumar Associates", types=["establishment"])])
    assert t.category is None and t.reason == "taxonomy_unmapped"


def test_llm_answer_outside_the_enum_is_rejected():
    t = map_taxonomy([rec(name="Kumar Associates")], llm=lambda prompt: json.dumps(
        {"category": "restaurant", "accessibility": "maybe", "monsoon_risk": "high", "safety": "Watch the steps."}))
    assert t.category is None and t.reason == "taxonomy_unmapped"
    assert any("rejected: restaurant" in line for line in t.log)
    assert t.accessibility is None and t.monsoon_risk == "high" and t.safety == "Watch the steps."


def test_llm_fills_a_leftover_with_confidence_llm_and_never_overrides_a_rule():
    leftover = map_taxonomy([rec(name="Lakkam")], llm=lambda p: json.dumps({"category": "natural_landscape"}))
    assert (leftover.category, leftover.confidence, leftover.source) == ("natural_landscape", CONF_LLM, "llm")
    ruled = map_taxonomy([rec(hints=["category=museum"])], llm=lambda p: json.dumps({"category": "viewpoint"}))
    assert ruled.category == "museum_gallery" and ruled.confidence == "rule"


def test_llm_failure_or_garbage_leaves_rules_only():
    def boom(prompt):
        raise TimeoutError("slow")
    assert map_taxonomy([rec(hints=["category=beach"])], llm=boom).category == "beach_waterfront"
    assert parse_llm("not json") == {} and parse_llm("[1, 2]") == {}


def test_trigram_match_is_strict():
    assert map_taxonomy([rec(name="Viewpoint")]).category == "viewpoint"           # exact words
    assert map_taxonomy([rec(name="View Point Cafe")]).category is None            # close is not enough


# ------------------------------------------------------------------ stage 4: matching

def test_match_by_exact_id():
    s = match_score(rec(google_place_id="g1"), rec(source="google", google_place_id="g1", lat=11.0))
    assert s["score"] == 1.0 and s["by"] == "id"


def test_match_accept_ambiguous_reject():
    base = rec(name="Athirappilly Waterfalls", lat=10.2850, lon=76.5694)
    near_same = rec(source="google", name="Athirappilly Falls", lat=10.2852, lon=76.5696)
    far_other = rec(source="google", name="Vazhachal Falls", lat=10.2990, lon=76.6280)
    mid = rec(source="google", name="Athirapilly Tourist Point", lat=10.2853, lon=76.5697)
    decisions = {d["source_id"]: d for d in stage4_match(base, [
        rec(**{**near_same.__dict__, "source_id": "near"}), rec(**{**far_other.__dict__, "source_id": "far"}),
        rec(**{**mid.__dict__, "source_id": "mid"})])}
    assert decisions["near"]["decision"] == "accept"
    assert decisions["far"]["decision"] == "reject" and decisions["far"]["by"] == "too_far"
    assert decisions["mid"]["decision"] in ("ambiguous", "reject")


def test_missing_features_are_marked_not_imputed():
    s = match_score(rec(name="Mattupetty Dam", lat=None, lon=None), rec(source="google", name="Mattupetty Dam"))
    assert s["distance_m"] is None and s["name_sim"] == 1.0 and s["score"] == 1.0
    s = match_score(rec(name=None), rec(source="google", name=None))
    assert s["name_sim"] is None


def test_same_phone_is_a_strong_secondary_signal():
    base = rec(name="Sree Temple", phone="+914802769888", lat=10.0, lon=76.5)
    cand = rec(source="google", name="Siva Kshetram", phone="+914802769888", lat=10.0004, lon=76.5)
    s = match_score(base, cand)
    assert s["secondary"] is True and s["by"] == "secondary" and s["score"] >= 0.75
    too_far = rec(source="google", name="Siva Kshetram", phone="+914802769888", lat=10.01, lon=76.5)  # ~1.1 km
    assert match_score(base, too_far)["by"] == "too_far"


def test_compare_name_strips_generic_words_only_for_comparison():
    assert compare_name("Sree Padmanabhaswamy Temple") == "padmanabhaswamy"
    assert compare_name("The Temple") == "temple the"  # nothing left: the full words are kept


# ------------------------------------------------------------------ stage 5: unification

def test_unify_authority_and_conflicts():
    base = rec(name="Athirapilly", phone="+914802769999", opening_hours=osm_hours("Mo-Su 09:00-18:00"))
    g = rec(source="google", name="Athirappilly Waterfalls", phone="+914802769888",
            opening_hours=osm_hours("Mo-Fr 08:00-17:00"), rating=4.6, rating_count=100)
    place = stage5_unify("p1", base, [base, g], map_taxonomy([base, g]))
    assert place.name == "Athirappilly Waterfalls" and place.provenance["name"]["source"] == "google"
    assert place.phone == "+914802769888" and place.provenance["phone"]["source"] == "google"
    assert place.rating == 4.6 and place.entry_fee is None  # Google has no fee; nothing invented
    fields = {c["field"] for c in place.conflicts}
    assert {"name", "phone", "opening_hours"} <= fields
    assert "hours_conflict" in place.verification_reasons  # closed on weekends vs open daily: material
    assert place.names_alt == ["Athirapilly"]


def test_same_days_different_times_is_not_material():
    base = rec(opening_hours=osm_hours("Mo-Su 09:00-18:00"))
    g = rec(source="google", opening_hours=osm_hours("Mo-Su 08:00-17:00"))
    place = stage5_unify("p1", base, [base, g], map_taxonomy([base]))
    assert "hours_conflict" not in place.verification_reasons and place.conflicts


# ------------------------------------------------------------------ stage 6: verification

def test_verify_flags():
    far = rec(source="google", lat=12.9, lon=77.6)  # Bengaluru
    place = stage5_unify("p", rec(lat=12.9, lon=77.6), [rec(lat=12.9, lon=77.6), far], map_taxonomy([rec()]))
    assert "outside_kerala" in stage6_verify(place, [far]).verification_reasons

    temple = rec(source="google", types=["hindu_temple"], opening_hours=osm_hours("24/7"), status="CLOSED_PERMANENTLY")
    p = stage6_verify(stage5_unify("t", temple, [temple], map_taxonomy([temple])), [temple])
    assert {"hours_24h_worship", "closed_permanently"} <= set(p.verification_reasons) and p.requires_verification

    ok = rec(source="google", name="Museum", types=["museum"], phone="+914712345678", opening_hours=osm_hours("Mo-Sa 10:00-17:00"))
    good = stage6_verify(stage5_unify("m", ok, [ok], map_taxonomy([ok])), [ok], url_check=lambda u: True)
    assert good.requires_verification is False and 0 < good.completeness <= 1


def test_verify_website_check_failure_is_flagged():
    r = rec(source="google", name="Museum", types=["museum"], website="https://gone.example.in")
    p = stage6_verify(stage5_unify("m", r, [r], map_taxonomy([r])), [r], url_check=lambda u: False)
    assert "website_unreachable" in p.verification_reasons


# ------------------------------------------------------------------ end to end (fixture)

class FakeGoogle:
    def __init__(self, payload):
        self.payload, self.calls = payload, 0

    def find_id(self, name, lat, lon):
        self.calls += 1
        return self.payload["id"]

    def details(self, place_id, fields=None):
        self.calls += 1
        return self.payload


class FakeWikidata:
    def __init__(self, entity):
        self.entity, self.calls = entity, 0

    def record(self, wikidata_id, fetched_at):
        self.calls += 1
        return wikidata_record(self.entity, fetched_at)


def test_athirappilly_three_sources_become_one_curated_record():
    place, records, notes = run_pipeline("thrissur_007", stored_record(STORED, T), FakeGoogle(_google()), T,
                                         wikidata=FakeWikidata(_wikidata()))
    assert [r.source for r in records] == ["osm", "google", "wikidata"] and notes == []
    assert [d["decision"] for d in place.match_log] == ["accept", "accept"]
    assert place.name == "Athirappilly Waterfalls"
    assert place.category == "natural_landscape" and place.provenance["category"]["source"] == "google"
    assert place.phone == "+914802769888" and place.provenance["phone"]["source"] == "google"
    assert place.website == "https://www.athirappillyfalls.example.in"
    assert place.provenance["website"]["source"] == "google"
    assert any(c["field"] == "website" and c["other_source"] == "wikidata" for c in place.conflicts)
    assert place.rating == 4.6 and place.rating_count == 31000
    assert hours_today(place.opening_hours, 0) == [{"day": "mon", "open": "08:00", "close": "17:00"}]
    assert place.source_ids == {"google": "ChIJ_fixture_athirappilly", "wikidata": "Q_fixture_athirappilly"}
    assert set(place.names_alt) == {"Athirappilly Falls"}
    assert 10.284 < place.lat < 10.286 and place.provenance["location"]["source"] == "osm"  # spec 11: our point, not an average
    assert place.entry_fee is None and place.booking is None  # no source with a URL gave one (P4)
    assert place.requires_verification is False and place.completeness >= 0.7
    for field in ("name", "phone", "website", "opening_hours", "rating", "category"):
        assert place.provenance[field]["fetched_at"] == T


def test_a_failing_source_is_a_note_not_a_crash():
    class Down(FakeGoogle):
        def find_id(self, *a):
            raise ConnectionError("no network")
    place, records, notes = run_pipeline("p", stored_record(STORED, T), Down(_google()), T)
    assert [r.source for r in records] == ["osm"] and notes == ["google: ConnectionError"]
    assert place.name == "Athirappilly Waterfalls" and place.category == "natural_landscape"


def test_google_record_has_no_fee_and_normalises_fields():
    g = google_record(_google(), T)
    assert g.phone == "+914802769888" and g.website == "https://www.athirappillyfalls.example.in"
    assert g.address["parts"]["postal_code"] == "680721" and g.entry_fee is None and g.status == "OPERATIONAL"


def test_bbox_recursion_splits_full_boxes_and_stops_small():
    calls = []

    def fetch(box):
        calls.append(box)
        s, w, n, e = box
        return [{"id": f"{s:.4f},{w:.4f},{n:.4f},{e:.4f},{i}"} for i in range(20)] if (n - s) > 0.03 else [{"id": "leaf"}]

    out = bbox_search(fetch, (10.0, 76.0, 10.08, 76.08), cap=20)
    assert len(calls) == 1 + 4 + 16 and len(out) == 1 + 20 * 5
    assert bbox_search(lambda b: [{"id": "a"}] * 20, (10.0, 76.0, 10.0001, 76.0001), cap=20) == [{"id": "a"}]


def test_wikidata_sends_a_named_user_agent_with_the_library(monkeypatch):
    """Wikimedia answers 403 to bare client names; the header names the project and httpx, and can be replaced."""
    from backend.app.places.sources import Wikidata, wikidata_headers

    monkeypatch.delenv("WIKIDATA_USER_AGENT", raising=False)
    monkeypatch.delenv("FETCH_USER_AGENT", raising=False)
    seen = {}
    Wikidata(get=lambda url, headers: seen.update(headers) or {"entities": {}}).record("Q1", "2026-12-11T10:00:00")
    assert seen["User-Agent"].startswith("OrbisTripPlanner/1.0 (") and " httpx/" in seen["User-Agent"]
    assert seen["Accept"] == "application/json"
    monkeypatch.setenv("WIKIDATA_USER_AGENT", "Mine/2.0 (https://example.org)")
    assert wikidata_headers()["User-Agent"].startswith("Mine/2.0 (https://example.org) httpx/")
