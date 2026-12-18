"""Spec 16: the profile and what each input changes (interests, pace, crowds, members, day windows, step-free),
reasons from real facts, the interest catalogue, regions and paged places, set_stay / set_arrival. Offline: the
fixture data, the canned recommender and the test router."""

import json
import re
from datetime import date, time
from pathlib import Path

import pytest

from backend.app.scheduling import interests as cat
from backend.app.scheduling import profile as prof
from tests.backend.conftest import make_preferences

ROOT = Path(__file__).resolve().parents[2]
START = "2026-11-03"


def plan(client, profile=None, **prefs):
    body = {"preferences": make_preferences(**prefs), "region": "munnar"}
    if profile is not None:
        body["profile"] = profile
    r = client.post("/api/plan", json=body)
    assert r.status_code == 200, r.text
    return r.json()["itinerary"]


def visits(it):
    return [v for d in it["days"] for v in d["visits"]]


def hm(s):
    h, m = s.split(":")
    return int(h) * 60 + int(m)


# interest weights (2.2)

def test_allocation_rules():
    assert prof.allocate({"nature": 70, "historic": 30}, 10) == {"nature": 7, "historic": 3}
    assert prof.allocate({"nature": 95, "museums": 5}, 10) == {"nature": 10, "museums": 0}  # under 30: no minimum
    assert prof.allocate({"nature": 90, "devotional": 30}, 4) == {"nature": 3, "devotional": 1}
    assert sum(prof.allocate({"tea": 33, "waterfalls": 33, "beaches": 34}, 7).values()) == 7
    assert prof.allocate({}, 5) == {}


def test_allocation_vectors_shared_with_the_app():
    for v in json.loads((ROOT / "tests" / "fixtures" / "interest_vectors.json").read_text(encoding="utf-8")):
        assert prof.allocate(v["weights"], v["n"]) == v["expected"], v


def test_hard_filter_at_100_and_union_of_two():
    museum = {"name": "Tea Museum", "category": "museum", "description": ""}
    lake = {"name": "Lake", "category": "nature", "description": ""}
    church = {"name": "St Mary Church", "category": "religious", "description": ""}
    assert prof.passes_filter(museum, {"museums": 100, "nature": 40})
    assert not prof.passes_filter(lake, {"museums": 100, "nature": 40})
    assert prof.passes_filter(lake, {"museums": 100, "nature": 100}) and not prof.passes_filter(church, {"museums": 100,
                                                                                                       "nature": 100})
    assert prof.passes_filter(church, {"nature": 99})  # below 100 nothing is filtered


def test_quota_pool_follows_shares_and_keeps_must_visit():
    rows = [{"poi_id": f"n{i}", "name": f"Lake {i}", "category": "nature", "description": ""} for i in range(20)]
    rows += [{"poi_id": f"h{i}", "name": f"Fort {i}", "category": "historical", "description": ""} for i in range(20)]
    rows += [{"poi_id": "m", "name": "Must", "category": "shopping", "description": ""}]
    pool, quotas, warnings = prof.quota_pool(rows, {"nature": 70, "historic": 30}, 10, lambda r: 0, {"m"})
    assert quotas == {"nature": 7, "historic": 3} and warnings == []
    ids = {p["poi_id"] for p in pool}
    assert "m" in ids
    # the biggest share gets the slack; a smaller one gets exactly its quota
    assert sum(1 for i in ids if i.startswith("n")) == 7 + 4 and sum(1 for i in ids if i.startswith("h")) == 3


def test_no_candidate_for_an_interest_is_a_warning_not_padding():
    rows = [{"poi_id": "n1", "name": "Lake", "category": "nature", "description": ""}]
    pool, _, warnings = prof.quota_pool(rows, {"nature": 50, "museums": 50}, 4, lambda r: 0, set())
    assert [p["poi_id"] for p in pool] == ["n1"] and "museums" in warnings[0]


def test_profile_plan_mix_is_the_real_split(client):
    it = plan(client, {"interests": [{"key": "nature", "weight": 70}, {"key": "museums", "weight": 30}]})
    s = {"nature": 0.7, "museums": 0.3}
    counted: dict[str, int] = {}
    for v in visits(it):
        k = prof.primary_interest({"name": v["name"], "category": v["category"], "description": ""}, s) or "other"
        counted[k] = counted.get(k, 0) + 1
    assert {m["key"]: m["stops"] for m in it["mix"]} == counted
    assert it["profile"]["interests"] == [{"key": "nature", "weight": 70}, {"key": "museums", "weight": 30}]


def test_only_this_keeps_only_matching_places_and_must_visit(client):
    it = plan(client, {"interests": [{"key": "museums", "weight": 100}]}, must_visit=["Fixture Hill Viewpoint"])
    cats = {v["category"] for v in visits(it) if v["name"] != "Fixture Hill Viewpoint"}
    assert cats <= {"museum"} and visits(it)
    assert any(v["name"] == "Fixture Hill Viewpoint" for v in visits(it))


def test_unknown_or_unavailable_interest_is_rejected(client):
    for key in ("cricket", "festivals"):
        r = client.post("/api/plan", json={"preferences": make_preferences(), "region": "munnar",
                                           "profile": {"interests": [{"key": key, "weight": 50}]}})
        assert r.status_code in (400, 422), r.text


# pace (3)

def test_pace_changes_stays_and_stops(client):
    out = {}
    for pace in ("fast", "moderate", "relaxed"):
        it = plan(client, {"pace": pace}, must_visit=[])
        vs = visits(it)
        out[pace] = (len(vs) / len(it["days"]), sum(v["stay_minutes"] for v in vs) / max(1, len(vs)))
        assert all(len(d["visits"]) <= prof.PACE_PROFILES[pace].max_stops_per_day for d in it["days"])
    assert out["fast"][1] < out["moderate"][1] < out["relaxed"][1]  # stay
    assert out["fast"][0] >= out["moderate"][0] >= out["relaxed"][0]  # stops a day


def test_calibrated_pace_ordering_and_capacity():
    cal = json.loads((ROOT / "data" / "pace_calibration.json").read_text(encoding="utf-8"))
    p = cal["paces"]
    assert p["fast"]["avg_stops_per_day"] > p["moderate"]["avg_stops_per_day"] > p["relaxed"]["avg_stops_per_day"]
    assert p["fast"]["avg_stay_minutes"] < p["moderate"]["avg_stay_minutes"] < p["relaxed"]["avg_stay_minutes"]
    # capacity_estimate agrees with the sample plans within one stop on average per pace
    for pace in prof.PACES:
        days = [n for t in cal["trips"] if t["pace"] == pace and "stops_per_day" in t for n in t["stops_per_day"]]
        estimate = prof.capacity_estimate(540 - 60, pace, cal)  # 09:00-18:00 minus lunch
        assert abs(estimate - sum(days) / len(days)) <= 1.0 + 1e-9, (pace, estimate, days)


def test_pace_profiles_endpoint(client):
    body = client.get("/api/plan/pace-profiles").json()
    assert [p["key"] for p in body["paces"]] == ["fast", "moderate", "relaxed"]
    assert {i["key"] for i in body["interests"]} == {i.key for i in cat.CATALOGUE}
    assert client.get("/api/plan/capacity", params={"minutes": 0, "pace": "fast"}).json()["stops"] == 0


# day windows (2.1)

def test_check_windows_rules():
    assert prof.check_windows([(time(9), time(12, 30)), (time(16), time(20))]) is None
    assert "60 minutes" in prof.check_windows([(time(9), time(9, 30))])
    assert "gap" in prof.check_windows([(time(9), time(12)), (time(12, 10), time(14))])
    assert prof.check_windows([(time(6), time(8)), (time(9), time(11)), (time(12), time(14)), (time(15), time(17))])


def test_split_day_has_no_visit_in_the_gap(client):
    windows = [{"start": "09:00", "end": "12:00"}, {"start": "15:00", "end": "18:00"}]
    it = plan(client, {"day_windows": [{"date": START, "windows": windows}]})
    day1 = it["days"][0]
    assert day1["windows"] == windows
    assert day1["visits"]
    for v in day1["visits"]:
        a, d = hm(v["arrival"]), hm(v["departure"])
        assert (540 <= a and d <= 720) or (900 <= a and d <= 1080), v


def test_three_windows_and_overlap_rejected(client):
    three = [{"start": "08:00", "end": "10:00"}, {"start": "11:00", "end": "13:00"}, {"start": "15:00", "end": "18:00"}]
    it = plan(client, {"day_windows": [{"date": START, "windows": three}]}, daily_start_time="08:00")
    for v in it["days"][0]["visits"]:
        a, d = hm(v["arrival"]), hm(v["departure"])
        assert any(hm(w["start"]) <= a and d <= hm(w["end"]) for w in three), v
    bad = [{"start": "09:00", "end": "12:00"}, {"start": "11:00", "end": "14:00"}]
    r = client.post("/api/plan", json={"preferences": make_preferences(), "region": "munnar",
                                       "profile": {"day_windows": [{"date": START, "windows": bad}]}})
    assert r.status_code in (400, 422)


# members, step-free, crowds

def test_members_set_the_party_size_and_short_legs(client):
    it = plan(client, {"members": {"adults": 2, "elders": 1, "children": 1, "infants": 0}})
    stored_cost = sum(v["entry_cost"] for v in visits(it))
    assert it["totals"]["cost"] == pytest.approx(stored_cost * 4)
    assert it["profile"]["members"] == {"adults": 2, "elders": 1, "children": 1, "infants": 0}


def test_crowd_policy_avoid_drops_places_crowded_at_every_hour(client, monkeypatch):
    from backend.app.services import profile_plan
    monkeypatch.setattr(profile_plan, "busiest_and_quietest",
                        lambda row, day, windows: ("high", "high") if row["name"] == "Fixture Lake" else None)
    avoided = plan(client, {"crowd_policy": "avoid"}, must_visit=[])
    assert all(v["name"] != "Fixture Lake" for v in visits(avoided))
    kept = plan(client, {"crowd_policy": "avoid"}, must_visit=["Fixture Lake"])
    assert any(v["name"] == "Fixture Lake" for v in visits(kept))


def test_crowd_policy_ignore_uses_no_time_multiplier():
    from backend.app.scheduling.models import TripRequest
    from backend.app.services.profile_plan import tune
    request = TripRequest(destination="x", start_date=date(2026, 11, 3))
    for policy, has_hook in (("ignore", False), ("quiet_times", True)):
        _, _, _, config = tune([], request, prof.Profile(crowd_policy=policy), crowd_hook=lambda p, at: 0.5)
        assert (config.time_multiplier is not None) is has_hook


def test_step_free_drops_places_flagged_not_step_free():
    from backend.app.services.profile_plan import filter_rows
    rows = [{"poi_id": "a", "name": "Steps Fort", "category": "historical", "wheelchair_accessible": False},
            {"poi_id": "b", "name": "Flat Park", "category": "nature", "wheelchair_accessible": True}]
    kept, notes = filter_rows(rows, prof.Profile(step_free=True), set(), date(2026, 11, 3), [(time(9), time(18))])
    assert [r["poi_id"] for r in kept] == ["b"] and "step-free" in notes[0]


# reasons (2.3)

def test_every_reason_is_true_to_its_data(client):
    windows = [{"start": "09:00", "end": "12:00"}, {"start": "14:00", "end": "18:00"}]
    it = plan(client, {"interests": [{"key": "nature", "weight": 60}, {"key": "museums", "weight": 40}],
                       "day_windows": [{"date": START, "windows": windows}],
                       "members": {"adults": 2, "children": 1}, "pace": "relaxed"},
              must_visit=["Fixture Hill Viewpoint"])
    s = {"nature": 0.6, "museums": 0.4}
    for day in it["days"]:
        prev = None
        for v in day["visits"]:
            assert 1 <= len(v["reasons"]) <= 4
            for r in v["reasons"]:
                if r["kind"] == "must_visit":
                    assert v["name"] == "Fixture Hill Viewpoint"
                elif r["kind"] == "interest":
                    key = prof.primary_interest({"name": v["name"], "category": v["category"], "description": ""}, s)
                    assert cat.BY_KEY[key].label.lower() in r["text"] and f"{round(s[key] * 100)}%" in r["text"]
                elif r["kind"] == "window":
                    a, b = re.findall(r"\d\d:\d\d", r["text"])
                    assert {"start": a, "end": b} in day["windows"]
                    assert hm(a) <= hm(v["arrival"]) and hm(v["departure"]) <= hm(b)
                elif r["kind"] == "members":
                    assert f"({v['travel_minutes']} min)" in r["text"] and v["travel_minutes"] <= 35
                elif r["kind"] == "pace":
                    assert f"({v['stay_minutes']} min)" in r["text"]
                elif r["kind"] == "on_the_way":
                    assert prev is not None and f"{v['travel_minutes']} min" in r["text"]
                elif r["kind"] == "budget":
                    assert v["entry_cost"] == 0 and v["entry_cost_known"]
            prev = v
        kinds = [r["kind"] for v in day["visits"] for r in v["reasons"]]
        assert "interest" in kinds


def test_a_plan_without_profile_still_explains_its_stops(client):
    it = plan(client)
    assert all(v["reasons"] for v in visits(it))


# catalogue agreement (2.4)

def test_catalogue_agrees_with_shared_interests_ts():
    ts = (ROOT / "shared" / "interests.ts").read_text(encoding="utf-8")
    rows = re.findall(r'\{ key: "(\w+)", label: "([^"]+)", icon: "(\w+)", estimated: (true|false), available: '
                      r'(true|false) \}', ts)
    assert [(k, label, icon, est == "true", av == "true") for k, label, icon, est, av in rows] == [
        (i.key, i.label, i.icon, i.estimated, i.available) for i in cat.CATALOGUE]


# regions and places (4.4)

def test_regions_lists_14_districts_and_the_areas(client):
    rows = client.get("/api/regions").json()
    districts = [r for r in rows if r["kind"] == "district"]
    assert len(districts) == 14
    munnar = next(r for r in rows if r["key"] == "munnar")
    assert munnar["kind"] == "area" and munnar["district"] == "idukki" and munnar["place_count"] == 14
    assert munnar["data_status"] == "limited"  # 14 places < 40
    assert all(r["data_status"] == "none" for r in districts if r["place_count"] == 0)


def test_pois_paging_and_filters(client):
    r = client.get("/api/pois", params={"region": "munnar", "limit": 5, "offset": 0})
    assert r.status_code == 200 and len(r.json()) == 5 and r.headers["X-Total-Count"] == "14"
    page2 = client.get("/api/pois", params={"region": "munnar", "limit": 5, "offset": 5}).json()
    assert {p["poi_id"] for p in page2}.isdisjoint({p["poi_id"] for p in r.json()})
    assert {p["category"] for p in client.get("/api/pois", params={"region": "munnar", "class": "museum"}).json()} == {
        "museum"}
    assert [p["name"] for p in client.get("/api/pois", params={"region": "munnar", "q": "dam"}).json()] == ["Fixture Dam"]
    assert all(p["category"] == "religious" for p in
               client.get("/api/pois", params={"region": "munnar", "tag": "devotional"}).json())


# edit ops (5)

def _edit(client, it, **op):
    return client.post(f"/api/itineraries/{it['itinerary_id']}/edit", json={"base_version": it["version"], **op})


def test_set_stay_is_set_duration(client):
    it = plan(client)
    v = it["days"][0]["visits"][0]
    r = _edit(client, it, op="set_stay", day=1, poi_id=v["poi_id"], minutes=v["stay_minutes"] + 10)
    assert r.status_code == 200, r.text
    new = next(x for x in r.json()["itinerary"]["days"][0]["visits"] if x["poi_id"] == v["poi_id"])
    assert new["stay_minutes"] == v["stay_minutes"] + 10


def test_set_arrival_moves_and_pins_and_explains_the_nearest_fix(client):
    it = plan(client)
    v = it["days"][0]["visits"][-1]  # fx_003 16:53-17:53, the day ends 18:00
    later = "16:58"
    r = _edit(client, it, op="set_arrival", day=1, poi_id=v["poi_id"], arrival=later)
    assert r.status_code == 200, r.text
    new = next(x for x in r.json()["itinerary"]["days"][0]["visits"] if x["poi_id"] == v["poi_id"])
    assert new["arrival"] == later and new["locked"]

    it = r.json()["itinerary"]
    bad = _edit(client, it, op="set_arrival", day=1, poi_id=v["poi_id"], arrival="17:08").json()
    assert bad["status"] == "infeasible"
    viol = bad["violations"][0]
    assert viol["code"] == "arrival_not_possible" and viol["suggested_arrival"] == "16:58"
    assert "Nearest time that works: 16:58" in viol["message"]


def test_opening_hours_until_midnight_are_read():
    from backend.app.services.pipeline import parse_hhmm
    from recommender.shortlist import _minutes
    assert _minutes("24:00") == 1440 and parse_hhmm("24:00") == time(23, 59)
