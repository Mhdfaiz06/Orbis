from __future__ import annotations

import time as clock
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from backend.app.services.poi_repository import load_region_pois
from recommender.service import Selection
from recommender.shortlist import build_shortlist, haversine_km
from recommender.suggest import (
    SUGGEST_MAX_EXTRA_MINUTES,
    NeutralConditions,
    Slot,
    SuggestContext,
    estimates,
    normalise_ranking,
    suggest_replacements,
    validate_suggestions,
)

ROOT = Path(__file__).resolve().parents[2]
DAY = datetime(2026, 11, 3)
TOWN = (10.0889, 77.0595)
KMH = 30


def munnar():
    return load_region_pois("munnar", ROOT / "data")


def prefs(**overrides):
    base = {
        "destination": "Munnar",
        "start_date": "2026-11-03",
        "number_of_days": 2,
        "budget": 5000,
        "currency": "INR",
        "daily_start_time": "09:00",
        "daily_end_time": "18:00",
        "travel_mode": "car",
        "interests": ["temple", "spiritual", "nature"],
        "preferred_categories": ["religious", "nature"],
        "must_visit": [],
        "group_size": 2,
        "accessibility_required": False,
        "weather_condition": "clear",
    }
    base.update(overrides)
    return base


def drive_minutes(a, b):
    return haversine_km(a, b) / KMH * 60


def point(poi):
    return poi["latitude"], poi["longitude"]


class FakeFeasibility:
    """Detour from the slot's neighbours by straight-line time; checks opening windows and the slot end."""

    def __init__(self, pois, group=2, blocked=()):
        self.by_id = {p["poi_id"]: p for p in pois}
        self.group = group
        self.blocked = set(blocked)
        self.calls = 0

    def __call__(self, slot, poi):
        self.calls += 1

        if poi["poi_id"] in self.blocked:
            return None

        prev = point(self.by_id[slot.prev_poi_id]) if slot.prev_poi_id else TOWN
        nxt = point(self.by_id[slot.next_poi_id]) if slot.next_poi_id else prev
        here = point(poi)
        extra = drive_minutes(prev, here) + drive_minutes(here, nxt) - drive_minutes(prev, nxt)
        arrival = slot.earliest + timedelta(minutes=round(drive_minutes(prev, here)))
        departure = arrival + timedelta(minutes=poi["visit_duration_minutes"])

        if departure > slot.latest_end:
            return None

        for start, end in poi.get("opening_windows") or [("09:00", "18:00")]:
            opens = datetime.combine(DAY, datetime.strptime(start, "%H:%M").time())
            closes = datetime.combine(DAY, datetime.strptime(end, "%H:%M").time())

            if opens <= arrival and departure <= closes:
                return {
                    "arrival": arrival,
                    "departure": departure,
                    "extra_minutes": round(extra),
                    "extra_km": haversine_km(prev, here),
                    "extra_cost": poi["entry_cost"] * self.group,
                }

        return None


def slot(prev=None, nxt=None, start="10:00", end="17:30"):
    return Slot(
        day=1,
        index=1,
        earliest=datetime.combine(DAY, datetime.strptime(start, "%H:%M").time()),
        latest_end=datetime.combine(DAY, datetime.strptime(end, "%H:%M").time()),
        prev_poi_id=prev,
        next_poi_id=nxt,
    )


def nearest(pois, where, n, **match):
    rows = [p for p in pois if all(p.get(k) == v for k, v in match.items())]
    return sorted(rows, key=lambda p: (haversine_km(where, point(p)), p["poi_id"]))[:n]


def context(pois, *, in_itinerary=(), removed=None, ranking=None, feasibility=None, conditions=None,
            shortlist_ids=None, rain_windows=(), preferences=None):
    return SuggestContext(
        candidates=pois,
        ranking=ranking or {},
        preferences=preferences or prefs(),
        in_itinerary=set(in_itinerary),
        rejected=set(),
        session_prefs={},
        feasibility=feasibility or FakeFeasibility(pois),
        conditions=conditions,
        shortlist_ids=shortlist_ids,
        removed=removed,
        rain_windows=list(rain_windows),
    )


FIXTURE_TEMPLES = [
    {
        "poi_id": "test_temple_001",
        "name": "Fixture Munnar Shiva Temple",
        "category": "religious",
        "subcategory": "temple",
        "description": "Synthetic test-only temple fixture near town centre.",
        "latitude": 10.0895,
        "longitude": 77.0602,
        "visit_duration_minutes": 45,
        "entry_cost": 0,
        "entry_cost_known": False,
        "indoor": True,
        "outdoor": False,
    },
    {
        "poi_id": "test_temple_002",
        "name": "Fixture Devikulam Subramanya Temple",
        "category": "religious",
        "subcategory": "temple",
        "description": "Synthetic test-only temple fixture for replacement suggestions.",
        "latitude": 10.0902,
        "longitude": 77.0612,
        "visit_duration_minutes": 45,
        "entry_cost": 0,
        "entry_cost_known": False,
        "indoor": True,
        "outdoor": False,
    },
]


@pytest.fixture(scope="module")
def pois():
    rows = munnar()
    temples = [p for p in rows if p.get("subcategory") == "temple"]
    if len(temples) < 2:
        existing_ids = {p["poi_id"] for p in rows}
        needed = 2 - len(temples)
        extras = [dict(t) for t in FIXTURE_TEMPLES if t["poi_id"] not in existing_ids][:needed]
        rows = [*rows, *extras]
    return rows


@pytest.fixture(scope="module")
def town_day(pois):
    temple = nearest(pois, TOWN, 1, subcategory="temple")[0]
    stops = nearest([p for p in pois if p["poi_id"] != temple["poi_id"]], TOWN, 2)
    return stops[0], temple, stops[1]


def ids(suggestions):
    return [s["poi_id"] for s in suggestions]


def test_returns_valid_feasible_suggestions(pois, town_day):
    before, removed, after = town_day
    ctx = context(pois, in_itinerary={before["poi_id"], after["poi_id"]}, removed=removed)

    result = suggest_replacements(ctx, slot(before["poi_id"], after["poi_id"]), None)

    assert 3 <= len(result) <= 5
    validate_suggestions(result)
    assert all(s["slot"]["day"] == 1 for s in result)
    assert [s["rank_score"] for s in result] == sorted((s["rank_score"] for s in result), reverse=True)


def test_never_repeats_itinerary_rejected_or_removed(pois, town_day):
    before, removed, after = town_day
    rejected = nearest(pois, TOWN, 6)[3:]
    ctx = context(pois, in_itinerary={before["poi_id"], after["poi_id"]}, removed=removed)
    ctx.rejected |= {p["poi_id"] for p in rejected}

    result = ids(suggest_replacements(ctx, slot(before["poi_id"], after["poi_id"]), None, limit=8))

    banned = {before["poi_id"], after["poi_id"], removed["poi_id"]} | {p["poi_id"] for p in rejected}
    assert not banned & set(result)
    assert len(result) == len(set(result))


def test_infeasible_candidates_never_appear(pois, town_day):
    before, removed, after = town_day
    base = context(pois, in_itinerary={before["poi_id"], after["poi_id"]}, removed=removed)
    top = ids(suggest_replacements(base, slot(before["poi_id"], after["poi_id"]), None, limit=8))
    feasibility = FakeFeasibility(pois, blocked=top[:4])
    ctx = context(pois, in_itinerary={before["poi_id"], after["poi_id"]}, removed=removed, feasibility=feasibility)

    result = ids(suggest_replacements(ctx, slot(before["poi_id"], after["poi_id"]), None, limit=8))

    assert not set(top[:4]) & set(result)
    assert len(result) >= 3


def test_not_interested_in_a_temple_removes_temples_from_the_top_3(pois, town_day):
    before, removed, after = town_day
    s = slot(before["poi_id"], after["poi_id"])
    by_id = {p["poi_id"]: p for p in pois}

    baseline = suggest_replacements(context(pois, in_itinerary={before["poi_id"], after["poi_id"]}, removed=removed), s, None)
    assert any(by_id[x].get("subcategory") == "temple" for x in ids(baseline)[:3])

    ctx = context(pois, in_itinerary={before["poi_id"], after["poi_id"]}, removed=removed)
    result = suggest_replacements(ctx, s, "not_interested")

    assert not any(by_id[x].get("subcategory") == "temple" for x in ids(result)[:3])
    assert ctx.session_prefs["excluded_subcategories"] == ["temple"]
    assert ctx.session_prefs["category_weights"] == {"religious": 0.5}
    assert removed["poi_id"] in ctx.rejected

    ctx.removed = None
    later = suggest_replacements(ctx, s, None)
    assert not any(by_id[x].get("subcategory") == "temple" for x in ids(later))


def test_too_far_halves_the_allowed_detour(pois, town_day):
    before, removed, after = town_day
    s = slot(before["poi_id"], after["poi_id"])
    wide = suggest_replacements(context(pois, in_itinerary={before["poi_id"]}, removed=removed), s, None, limit=8)
    assert any(x["slot"]["extra_minutes"] > SUGGEST_MAX_EXTRA_MINUTES / 2 for x in wide) or len(wide) == 8

    ctx = context(pois, in_itinerary={before["poi_id"]}, removed=removed)
    near = suggest_replacements(ctx, s, "too_far", limit=8)

    assert near
    assert all(x["slot"]["extra_minutes"] <= SUGGEST_MAX_EXTRA_MINUTES / 2 for x in near)
    assert ctx.session_prefs["max_extra_minutes"] == SUGGEST_MAX_EXTRA_MINUTES / 2


def test_too_expensive_keeps_only_cheaper_or_equal(pois, town_day):
    before, removed, after = town_day
    priced = [dict(p, entry_cost=(i % 4) * 100, entry_cost_known=True) for i, p in enumerate(pois)]
    by_id = {p["poi_id"]: p for p in priced}
    pricey = dict(by_id[removed["poi_id"]], entry_cost=100)
    s = slot(before["poi_id"], after["poi_id"])

    baseline = suggest_replacements(context(priced, removed=pricey), s, None, limit=8)
    assert any(by_id[x]["entry_cost"] > 100 for x in ids(baseline))

    result = suggest_replacements(context(priced, removed=pricey), s, "too_expensive", limit=8)

    assert result
    assert all(by_id[x]["entry_cost"] <= 100 for x in ids(result))


def test_been_there_excludes_that_place_for_the_lineage(pois, town_day):
    before, removed, after = town_day
    ctx = context(pois, removed=removed)
    s = slot(before["poi_id"], after["poi_id"])

    suggest_replacements(ctx, s, "been_there")
    ctx.removed = None
    later = suggest_replacements(ctx, s, None, limit=8)

    assert removed["poi_id"] in ctx.rejected
    assert removed["poi_id"] not in ids(later)


def test_too_crowded_prefers_quiet_places(pois, town_day):
    before, removed, after = town_day
    s = slot(before["poi_id"], after["poi_id"])
    base = ids(suggest_replacements(context(pois, removed=removed), s, None, limit=8))
    peak, quiet = set(base[:3]), set(base[3:])

    def crowds(poi, start, end):
        if poi["poi_id"] in peak:
            return NeutralConditions(flags=[{"code": "peak", "level": "high", "source": "estimate"}])
        if poi["poi_id"] in quiet:
            return NeutralConditions(flags=[{"code": "quiet", "level": "low", "source": "estimate"}])
        return NeutralConditions()

    plain = ids(suggest_replacements(context(pois, removed=removed, conditions=crowds), s, None, limit=8))
    ctx = context(pois, removed=removed, conditions=crowds)
    crowded = suggest_replacements(ctx, s, "too_crowded", limit=8)

    assert set(plain[:3]) == peak
    assert not set(ids(crowded)[:3]) & peak
    assert all({"code": "quiet", "source": "estimate"} in x["flags"] for x in crowded[:3])
    assert ctx.session_prefs["prefer_quiet"] is True


def test_other_and_no_reason_give_the_same_result(pois, town_day):
    before, removed, after = town_day
    s = slot(before["poi_id"], after["poi_id"])

    assert suggest_replacements(context(pois, removed=removed), s, "other") == suggest_replacements(
        context(pois, removed=removed), s, None
    )


def test_unknown_reason_is_rejected(pois, town_day):
    with pytest.raises(ValueError):
        suggest_replacements(context(pois), slot(), "boring")


def test_ties_break_by_poi_id():
    twins = [
        {"poi_id": pid, "name": "Twin view", "category": "viewpoint", "subcategory": None, "description": "",
         "latitude": 10.0889, "longitude": 77.0595, "visit_duration_minutes": 30, "entry_cost": 0,
         "indoor": False, "outdoor": True}
        for pid in ("z_view", "a_view", "m_view")
    ]
    result = suggest_replacements(context(twins, preferences={"interests": []}), slot(), None)

    assert ids(result) == ["a_view", "m_view", "z_view"]
    assert len({s["rank_score"] for s in result}) == 1


def test_widens_to_region_pool_when_the_shortlist_is_thin(pois, town_day):
    before, removed, after = town_day
    shortlist = nearest(pois, TOWN, 3)
    s = slot(shortlist[0]["poi_id"], None)
    ctx = context(pois, in_itinerary={shortlist[0]["poi_id"]}, shortlist_ids={p["poi_id"] for p in shortlist})

    result = suggest_replacements(ctx, s, None)

    sources = {x["poi_id"]: x["source"] for x in result}
    assert len(result) >= 3
    assert "region" in sources.values()
    assert "shortlist" in sources.values()


def test_ranked_places_say_recommender_and_rank_high(pois, town_day):
    before, removed, after = town_day
    s = slot(before["poi_id"], after["poi_id"])
    plain = suggest_replacements(context(pois, removed=removed), s, None, limit=8)
    pick = plain[-1]["poi_id"]
    ranking = normalise_ranking({pick: 10})

    result = suggest_replacements(context(pois, removed=removed, ranking=ranking), s, None, limit=8)

    assert ids(result).index(pick) < ids(plain).index(pick)
    assert next(x for x in result if x["poi_id"] == pick)["source"] == "recommender"


def test_closed_or_rained_out_places_are_never_offered(pois, town_day):
    before, removed, after = town_day
    s = slot(before["poi_id"], after["poi_id"])
    base = ids(suggest_replacements(context(pois, removed=removed), s, None, limit=8))
    shut = set(base[:2])

    def closed(poi, start, end):
        return NeutralConditions(status="closed") if poi["poi_id"] in shut else NeutralConditions()

    assert not shut & set(ids(suggest_replacements(context(pois, removed=removed, conditions=closed), s, None, limit=8)))

    rain = [(s.earliest, s.latest_end)]
    wet = suggest_replacements(context(pois, removed=removed, rain_windows=rain), s, None, limit=8)
    by_id = {p["poi_id"]: p for p in pois}

    assert wet
    assert all(by_id[x["poi_id"]]["indoor"] for x in wet)
    assert all({"code": "rain_ok", "source": "forecast"} in x["flags"] for x in wet)
    assert "indoor, fits the rain window" in wet[0]["reason"]


def test_reason_text_comes_from_data_and_lists_estimates(pois, town_day):
    before, removed, after = town_day
    by_id = {p["poi_id"]: p for p in pois}
    result = suggest_replacements(context(pois, removed=removed), slot(before["poi_id"], after["poi_id"]), None)

    for s in result:
        assert ("min drive" in s["reason"]) or ("no extra driving" in s["reason"])
        assert "Open until" in s["reason"]
        assert s["estimates"] == estimates(by_id[s["poi_id"]])
    assert any("duration" in s["estimates"] and "entry_cost" in s["estimates"] for s in result)

    eravikulam = next(p for p in pois if p["name"] == "Eravikulam National Park")
    assert estimates(dict(eravikulam, override_source="estimate")) == ["entry_cost", "duration", "opening_hours"]
    assert estimates(eravikulam) == []
    assert estimates(dict(eravikulam, override_source="https://example.org/official")) == []


def test_selection_exposes_ranking_shortlist_and_reserve(pois):
    shortlist = build_shortlist(prefs(), pois)

    assert set(shortlist.relevance) == {p["poi_id"] for p in shortlist.pois}
    assert all(0 <= v <= 1 for v in shortlist.relevance.values())

    from recommender.models import Recommendation, RecommendResponse, ScoreBreakdown

    rec = Recommendation(
        poi_id=shortlist.pois[0]["poi_id"], name=shortlist.pois[0]["name"],
        score_breakdown=ScoreBreakdown(interest_match=3, category_match=2, must_visit=0, poi_relevance=1,
                                       budget_match=1, weather_suitability=1),
        recommendation_score=8, reason="", mandatory=False,
    )
    selection = Selection(response=RecommendResponse(recommended_places=[rec]), mode="canned", shortlist=shortlist,
                          attempts=1, min_results=1, max_results=1, visits_needed=1, capped_ids=[])

    assert selection.ranking == {rec.poi_id: 0.8}
    assert selection.shortlist_ids == [p["poi_id"] for p in shortlist.pois]
    assert selection.reserve_ids == shortlist.reserve_ids


def test_sixty_candidates_under_50_ms(pois):
    sixty = nearest(pois, TOWN, 60)
    ctx = context(sixty, in_itinerary={sixty[0]["poi_id"]})
    s = slot(sixty[0]["poi_id"], None)
    suggest_replacements(ctx, s, None)

    best = min(_timed(lambda: suggest_replacements(context(sixty, in_itinerary={sixty[0]["poi_id"]}), s, None)) for _ in range(5))

    assert best < 0.05


def _timed(fn):
    start = clock.perf_counter()
    fn()
    return clock.perf_counter() - start
