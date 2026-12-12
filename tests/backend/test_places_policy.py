"""Spec 11 phases 2-3: only missing/expired groups are asked for, single flight, negative cache, stale facts shown and
ranked below free sources, purge after the terms maximum, no review text, TTL limits, location mismatch flag, the
triggers (plan commit, cached sheets), planning facts (closed, hours margin, rating smoothing), the plan snapshot.
A fake Google transport only: no real calls."""

import inspect
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from backend.app.places import policy
from backend.app.places.budget import Budget, MemoryLedger
from backend.app.places.facts import FieldFact, PlaceFacts, unify_place
from backend.app.places.fields import FORBIDDEN, GROUPS
from backend.app.places.planning_facts import (apply_to_pois, planning_facts, rating_bonuses, smoothed_rating,
                                               stricter, with_margin)
from backend.app.places.service import PlaceDetailsService
from backend.app.places.store import InMemoryPlaceStore

FIX = Path(__file__).resolve().parents[1] / "fixtures" / "places"
GOOGLE = {k: v for k, v in json.loads((FIX / "athirappilly_google.json").read_text(encoding="utf-8")).items()
          if not k.startswith("_")}
STORED = {"poi_id": "thrissur_007", "name": "Athirappilly Waterfalls", "category": "nature",
          "latitude": 10.28500, "longitude": 76.56940, "opening_windows": [["08:00", "18:00"]]}


class Google:
    """Fake transport at the client level: answers only the fields in the mask, records every call."""

    def __init__(self, payload=None, found=True, delay=0.0, echo=False):
        self.payload = dict(payload or GOOGLE)
        self.found = found
        self.delay = delay
        self.echo = echo  # answer with the searched place's own name and point (a plan over many places)
        self.searches, self.masks = 0, []
        self.places: dict[str, tuple] = {}
        self.gate = threading.Event()

    def find_id(self, name, lat, lon):
        self.searches += 1
        if not self.found:
            return None
        if not self.echo:
            return self.payload["id"]
        pid = f"ChIJ{len(self.places):04d}"
        self.places[pid] = (name, lat, lon)
        return pid

    def details(self, place_id, fields=None):
        if self.delay:
            self.gate.wait(self.delay)
        self.masks.append(tuple(fields))
        assert not FORBIDDEN.intersection(fields), "never reviews, photos or atmosphere"
        payload = dict(self.payload)
        if self.echo:
            name, lat, lon = self.places[place_id]
            payload.update(id=place_id, displayName={"text": name}, location={"latitude": lat, "longitude": lon})
        return {k: v for k, v in payload.items() if k in fields or k == "id"}


class Clock:
    def __init__(self):
        self.now = datetime(2026, 12, 10, 9, 0)

    def __call__(self):
        return self.now


def make(google=None, cap=700, clock=None, pois=None):
    clock = clock or Clock()
    pois = {p["poi_id"]: p for p in (pois or [STORED])}

    def lookup(poi_id):
        if poi_id not in pois:
            raise KeyError(poi_id)
        return dict(pois[poi_id])

    budget = Budget(MemoryLedger(), clock=clock, caps={"high": cap, "mid": 3500, "low": 8000}, tight_pct=100)
    return PlaceDetailsService(lookup, InMemoryPlaceStore(), google=google, budget=budget, clock=clock, budget_s=5), clock


def fields_of(groups):
    return {f for g in groups for f in GROUPS[g]}


# ---------------------------------------------------------------- what is asked for

def test_only_missing_or_expired_groups_are_requested():
    g = Google()
    svc, clock = make(g)
    svc.get("thrissur_007")
    assert set(g.masks[0]) == {"id"} | fields_of(["G1", "G2", "G3", "G4"]) and g.searches == 1
    clock.now += timedelta(days=8)  # status and hours (7 days) expired; rating and contact (30 days) still fresh
    svc.get("thrissur_007")
    assert set(g.masks[1]) == {"id"} | fields_of(["G1", "G2"]), "a fresh group is never asked for again"
    assert g.searches == 1, "the place id is kept: no second search"


def test_plan_commit_asks_for_status_hours_and_rating_only():
    g = Google()
    svc, _ = make(g)
    assert svc.prefetch(["thrissur_007", "thrissur_007"], "plan_commit") == ["thrissur_007"], "deduplicated"
    svc.wait_idle()
    assert len(g.masks) == 1 and set(g.masks[0]) == {"id"} | fields_of(["G1", "G2", "G3"])
    assert svc.prefetch(["thrissur_007"], "plan_commit") == [], "nothing missing: no run"


def test_twenty_concurrent_opens_make_one_call():
    g = Google(delay=1.0)
    svc, _ = make(g)
    with ThreadPoolExecutor(max_workers=20) as pool:
        futures = [pool.submit(svc.get, "thrissur_007") for _ in range(20)]
        g.gate.set()
        results = [f.result() for f in futures]
    assert len(g.masks) == 1 and g.searches == 1
    assert all(r["place"]["name"] for r in results)


def test_reopening_cached_places_calls_nothing():
    g = Google()
    pois = [dict(STORED, poi_id=f"thrissur_{i:03d}") for i in range(10)]
    svc, clock = make(g, pois=pois)
    for p in pois:
        svc.get(p["poi_id"])
    calls = len(g.masks)
    clock.now += timedelta(hours=6)
    for p in pois:
        assert svc.get(p["poi_id"])["cache"] == "hit"
    assert len(g.masks) == calls == 10 and g.searches == 10


def test_no_match_is_remembered_for_30_days():
    g = Google(found=False)
    svc, clock = make(g)
    assert svc.get("thrissur_007")["enrichment"] == "no_match"
    clock.now += timedelta(days=10)
    svc.get("thrissur_007")
    assert g.searches == 1 and g.masks == [], "no search, no details while the no-match is remembered"
    clock.now += timedelta(days=21)
    svc.get("thrissur_007")
    assert g.searches == 2


def test_over_budget_old_google_data_is_shown_as_stale_and_ranked_below_free_sources():
    g = Google()
    svc, clock = make(g, cap=1)
    svc.get("thrissur_007")
    clock.now += timedelta(days=8)
    out = svc.get("thrissur_007")
    assert out["enrichment"] == "budget_paused" and out["stale"] is True
    hours = out["place"]["provenance"]["opening_hours"]
    assert hours["source"] == "google" and hours["stale"] is True, "kept, marked may be out of date"
    assert out["place"]["provenance"]["rating"].get("stale") is not True, "rating (30 days) is still fresh"
    facts = svc.facts("thrissur_007")
    assert facts.fields["opening_hours"].stale and facts.fields["opening_hours"].source == "google"


def test_google_content_is_deleted_after_the_maximum_and_the_place_id_kept():
    g = Google()
    svc, clock = make(g, cap=1)
    svc.get("thrissur_007")
    clock.now += timedelta(days=31)
    assert svc.sweep() >= 1
    state = svc.store.get("thrissur_007")["payload"]["_google"]
    assert state["fields"] == {} and state["groups"] == {} and state["place_id"] == GOOGLE["id"]


def test_review_text_is_never_stored():
    g = Google(payload={**GOOGLE, "reviews": [{"text": {"text": "Lovely falls"}}]})
    svc, _ = make(g)
    svc.get("thrissur_007")
    stored = json.dumps(svc.store.get("thrissur_007")) + json.dumps(svc.store.raw("thrissur_007"))
    assert "Lovely falls" not in stored and "reviews" not in svc.store.get("thrissur_007")["payload"]["_google"]["fields"]


def test_ttls_never_exceed_the_terms_maximum(monkeypatch):
    monkeypatch.setenv("PLACES_TTL_RATING_DAYS", "90")
    monkeypatch.setenv("PLACES_GOOGLE_MAX_DAYS", "365")
    assert policy.max_days() == 30 and policy.ttl("G3") == timedelta(days=30)
    assert policy.ttl("G1", today=True) == timedelta(days=1)


def test_without_a_key_every_path_works_from_free_sources():
    svc, _ = make(None)
    assert svc.get("thrissur_007")["enrichment"] == "base_only"
    assert svc.prefetch(["thrissur_007"], "plan_commit") == []
    assert svc.refresh("thrissur_007")["refused"] == "no_key"
    assert svc.facts("thrissur_007").fields["opening_hours"].source == "data_file"


def test_refresh_is_rate_limited_per_place():
    g = Google()
    svc, clock = make(g)
    first = svc.refresh("thrissur_007")
    assert first["refused"] is None and len(g.masks) == 1
    again = svc.refresh("thrissur_007")
    assert again["refused"] == "rate_limited" and len(g.masks) == 1
    assert svc.refresh_state("thrissur_007")["state"] == "rate_limited"
    clock.now += timedelta(minutes=61)
    assert svc.refresh_state("thrissur_007")["state"] == "ready"


def test_a_google_point_far_from_ours_is_flagged_not_used():
    far = {**GOOGLE, "location": {"latitude": 10.2868, "longitude": 76.5694}}  # ~180 m north
    svc, _ = make(Google(payload=far))
    place = svc.get("thrissur_007")["place"]
    assert (place["lat"], place["lon"]) == (10.285, 76.5694) and place["provenance"]["location"]["source"] == "osm"
    assert "location_mismatch" in place["verification_reasons"]


def test_fetch_engine_never_asks_google_for_details():
    from fetch_engine import config as fe_config
    from fetch_engine import pipeline as fe_pipeline
    from fetch_engine.sources import google_source

    src = inspect.getsource(google_source)
    assert "places/{" not in src and "v1/places/" not in src, "Nearby Search only, never Place Details"
    assert "searchNearby" in fe_config.GOOGLE_NEARBY_URL
    assert inspect.signature(fe_pipeline.run).parameters["use_google"].default is False, "off by default"


# ---------------------------------------------------------------- planning facts

def _facts(poi_id, **fields):
    pf = PlaceFacts(poi_id=poi_id, name=poi_id, google_place_id=None)
    for k, (value, source, stale) in fields.items():
        pf.fields[k] = FieldFact(value, source, "2026-12-09T09:00:00", None, stale)
    return pf


WEEK = {"periods": [{"day": d, "open": "09:00", "close": "17:00"} for d in ("tue", "wed", "thu", "fri", "sat", "sun")]}


def test_fresh_google_hours_drive_the_window_and_unverified_hours_close_early():
    base = {"poi_id": "a", "opening_windows": [["08:00", "18:00"]]}
    fresh = planning_facts(_facts("a", opening_hours=(WEEK, "google", False)), base, margin_min=30)
    assert fresh.windows == [["09:00", "17:00"]] and fresh.closed_weekdays == [0] and fresh.hours_verified
    stale = planning_facts(_facts("a", opening_hours=(WEEK, "google", True)), base, margin_min=30)
    assert stale.windows == [["09:00", "16:30"]] and "unverified" in stale.tags
    osm = planning_facts(_facts("a", opening_hours=(WEEK, "osm", False)), {"poi_id": "a"}, margin_min=30)
    assert osm.windows == [["09:00", "16:30"]] and not osm.hours_verified


def test_conflicting_hours_use_the_stricter_window():
    assert stricter([["09:00", "17:00"]], [["10:00", "18:00"]]) == [["10:00", "17:00"]]
    pf = planning_facts(_facts("a", opening_hours=(WEEK, "google", False)), {"poi_id": "a", "opening_windows": [["10:00", "16:00"]]})
    assert pf.windows == [["10:00", "16:00"]] and pf.conflicts
    assert with_margin([["09:00", "09:45"]], 30) == [["09:00", "09:45"]], "never shorter than an hour"


def test_closed_places_are_excluded_and_rating_is_smoothed():
    gone = planning_facts(_facts("gone", status=("CLOSED_PERMANENTLY", "google", False)), {"poi_id": "gone"})
    assert gone.excluded == "closed_permanently"
    assert smoothed_rating(5.0, 10, 4.0, 50) == pytest.approx((10 * 5 + 50 * 4) / 60)
    a = planning_facts(_facts("a", rating=(4.8, "google", False), rating_count=(2000, "google", False)), {"poi_id": "a"})
    b = planning_facts(_facts("b", rating=(5.0, "google", False), rating_count=(3, "google", False)), {"poi_id": "b"})
    c = planning_facts(_facts("c"), {"poi_id": "c"})
    d = planning_facts(_facts("d", rating=(3.5, "google", False), rating_count=(500, "google", False)), {"poi_id": "d"})
    bonus = rating_bonuses([a, b, c, d], m=50, weight=0.5)
    assert bonus["a"] > bonus["b"] > 0 > bonus["d"], "many good ratings beat three perfect ones; a poor one loses"
    assert "c" not in bonus, "no rating: no bonus, no penalty"
    pois, excluded = apply_to_pois([{"poi_id": "gone"}, {"poi_id": "a"}, {"poi_id": "c"}], {"gone": gone, "a": a, "c": c})
    assert excluded == {"gone": "closed_permanently"} and [p["poi_id"] for p in pois] == ["a", "c"]
    assert "rating_bonus" in pois[0] and "rating_bonus" not in pois[1]


# ---------------------------------------------------------------- through the API

def test_plan_uses_stored_facts_calls_google_only_for_its_stops_and_keeps_a_snapshot(client):
    places = client.app.state.places
    pois = places.base_lookup  # the app's lookup over the fixture region
    g = Google(echo=True)
    places.google = g
    from .conftest import plan as do_plan
    body = do_plan(client, number_of_days=3)
    places.wait_idle()
    stops = [v["poi_id"] for d in body["itinerary"]["days"] for v in d["visits"]]
    assert len(g.masks) == len(set(stops)), "one details call per stop, none for unplanned candidates"
    assert all(set(m) == {"id"} | fields_of(["G1", "G2", "G3"]) for m in g.masks)
    calls = len(g.masks)
    for s in stops:  # re-opening the plan's stops the same day: nothing
        places.get(s, trigger="plan_commit")
    assert len(g.masks) == calls
    assert pois(stops[0])["poi_id"] == stops[0]


def test_a_permanently_closed_place_is_left_out_of_new_plans(client):
    places = client.app.state.places
    from .conftest import plan as do_plan
    first = do_plan(client, number_of_days=1)
    stop = first["itinerary"]["days"][0]["visits"][0]
    places.google = Google(payload={**GOOGLE, "businessStatus": "CLOSED_PERMANENTLY",
                                    "displayName": {"text": stop["name"]},
                                    "location": {"latitude": stop["lat"], "longitude": stop["lon"]}})
    places.get(stop["poi_id"])
    places.wait_idle()
    closures = client.app.state.monitor.store.list_closures()
    assert any(c["poi_id"] == stop["poi_id"] and c["source"] == "google_places" for c in closures), \
        "the monitor gets a closure, so existing plans get a removal proposal"
    second = do_plan(client, number_of_days=1)
    places.wait_idle()
    assert stop["poi_id"] not in [v["poi_id"] for d in second["itinerary"]["days"] for v in d["visits"]]


def test_google_hours_shape_the_next_plan_and_a_replan_reports_the_change(client):
    """G9 + G11: the plan stores the facts it used; after the plan-commit lookup brings Google hours, a replan lists
    the change and the next plan keeps every visit inside Google's window."""
    places = client.app.state.places
    from .conftest import plan as do_plan
    places.google = Google(echo=True, payload={**GOOGLE, "regularOpeningHours": {"periods": [
        {"open": {"day": d, "hour": 10, "minute": 0}, "close": {"day": d, "hour": 16, "minute": 0}} for d in range(7)]}})
    first = do_plan(client, number_of_days=1)
    places.wait_idle()
    stops = first["itinerary"]["days"][0]["visits"]
    assert all(v["place_data"] is None for v in stops), "nothing was stored before this plan"

    r = client.post("/api/replan", json={"itinerary_id": first["itinerary"]["itinerary_id"], "day": 1, "consent": True,
                                         "disruption": {"type": "weather", "start": "09:00", "end": "18:00", "weather": "rain"}})
    assert r.status_code == 200, r.text
    after = r.json()["itinerary"]
    assert any("opening hours are now 10:00-16:00" in w for w in after["warnings"]), after["warnings"]
    kept = [v for v in after["days"][0]["visits"] if v["place_data"]]
    assert kept and all(v["place_data"]["hours_source"] == "google" and v["place_data"]["hours_verified"] for v in kept)

    second = do_plan(client, number_of_days=1)
    places.wait_idle()
    for v in second["itinerary"]["days"][0]["visits"]:
        if v["place_data"] and v["place_data"]["hours_source"] == "google":
            assert "10:00" <= v["arrival"] and v["departure"] <= "16:00", v


def test_a_plan_for_today_fetches_todays_hours_once_so_start_makes_no_second_call(client):
    """The plan-time lookup for today's stops includes today's hours; Start (day of travel) then finds them fresh."""
    places = client.app.state.places
    g = Google(echo=True)
    places.google = g
    from .conftest import plan as do_plan
    body = do_plan(client, number_of_days=2, start_date="2026-10-01")  # the tests' plan clock: 2026-10-01 06:00
    places.wait_idle()
    days = {d["day"]: [v["poi_id"] for v in d["visits"]] for d in body["itinerary"]["days"]}
    with_today = sum("currentOpeningHours" in m for m in g.masks)
    assert with_today == len(set(days[1])), "today's stops: today's hours in the same call"
    assert len(g.masks) == len(set(days[1]) | set(days[2])), "still one call per stop"
    calls = len(g.masks)
    assert places.prefetch(days[1], "day_of_travel", today=True) == [], "Start: nothing left to fetch"
    places.wait_idle()
    assert len(g.masks) == calls



# ---------------------------------------------------------------- the store keeps what it learns

def _sqlite_service(path, google=None, clock=None, wikidata=None):
    from backend.app.places.store import SqlitePlaceStore
    clock = clock or Clock()
    budget = Budget(MemoryLedger(), clock=clock, caps={"high": 700, "mid": 3500, "low": 8000}, tight_pct=100)
    return PlaceDetailsService(lambda pid: dict(STORED) if pid == "thrissur_007" else (_ for _ in ()).throw(KeyError(pid)),
                               SqlitePlaceStore(path), google=google, budget=budget, clock=clock, budget_s=5,
                               wikidata=wikidata), clock


def test_details_survive_a_restart_so_nothing_is_looked_up_again(tmp_path):
    g = Google()
    first, clock = _sqlite_service(tmp_path / "places.sqlite3", g)
    first.get("thrissur_007")
    calls = (g.searches, len(g.masks))
    again, _ = _sqlite_service(tmp_path / "places.sqlite3", g, clock)  # a new process, same file
    out = again.get("thrissur_007")
    assert out["cache"] == "hit" and out["place"]["rating"] == 4.6 and (g.searches, len(g.masks)) == calls


class FlakyWikidata:
    """Answers the first time, fails after (as Wikidata's 403 did)."""

    def __init__(self):
        self.calls = 0

    def record(self, wikidata_id, fetched_at):
        from backend.app.places.models import SourceRecord
        self.calls += 1
        if self.calls > 1:
            raise RuntimeError("403 Forbidden")
        return SourceRecord(source="wikidata", source_id=wikidata_id, name="Athirappilly Waterfalls", lat=10.285,
                            lon=76.5694, fetched_at=fetched_at, website="https://athirappilly.example.org")


def test_facts_learned_earlier_fill_gaps_and_google_rows_expire(tmp_path):
    stored = {**STORED, "wikidata_id": "Q1"}
    from backend.app.places.store import SqlitePlaceStore
    store, clock = SqlitePlaceStore(tmp_path / "p.sqlite3"), Clock()
    budget = Budget(MemoryLedger(), clock=clock, caps={"high": 700, "mid": 3500, "low": 8000}, tight_pct=100)
    wd = FlakyWikidata()
    svc = PlaceDetailsService(lambda pid: dict(stored), store, google=None, budget=budget, clock=clock, budget_s=5, wikidata=wd)
    assert svc.get("thrissur_007")["place"]["website"] == "https://athirappilly.example.org"
    clock.now += timedelta(days=8)  # the week is over: free sources are read again, and Wikidata now fails
    out = svc.get("thrissur_007")["place"]
    assert wd.calls == 2 and out["website"] == "https://athirappilly.example.org", "kept from what was learned"
    assert out["provenance"]["website"]["source"] == "wikidata" and out["provenance"]["website"]["history"] is True
    history = store.fact_history("thrissur_007")
    assert any(r["field"] == "website" and r["source"] == "wikidata" and r["expires_at"] is None for r in history)

    g = Google()
    with_google = PlaceDetailsService(lambda pid: dict(stored), store, google=g, budget=budget, clock=clock, budget_s=5)
    with_google.get("thrissur_007")
    rows = [r for r in store.fact_history("thrissur_007") if r["source"] == "google"]
    assert rows and all(r["expires_at"] for r in rows), "Google facts carry the 30-day limit"
    clock.now += timedelta(days=31)
    with_google.sweep()
    assert not [r for r in store.fact_history("thrissur_007") if r["source"] == "google"], "deleted after 30 days"
    assert any(r["source"] == "wikidata" for r in store.fact_history("thrissur_007")), "free facts stay"


def test_a_checked_edit_is_kept_in_the_history(tmp_path):
    svc, _ = _sqlite_service(tmp_path / "places.sqlite3")
    svc.get("thrissur_007")
    svc.review("thrissur_007", "edit", {"entry_fee": {"amount": 50, "currency": "INR"}}, note="ticket counter")
    rows = [r for r in svc.store.fact_history("thrissur_007") if r["field"] == "entry_fee"]
    assert rows and rows[0]["source"] == "review" and rows[0]["value"]["amount"] == 50 and rows[0]["expires_at"] is None
