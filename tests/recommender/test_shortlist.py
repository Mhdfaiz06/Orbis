import random

import pytest

from recommender import shortlist as sl
from recommender.shortlist import build_shortlist, has_real_description, wants_worship


def poi(poi_id, category, name=None, **extra):
    row = {
        "poi_id": poi_id,
        "name": name or f"Place {poi_id}",
        "category": category,
        "description": f"{name or f'Place {poi_id}'} (label).",
        # Spread around Munnar town so distance does not decide the tests.
        "latitude": 10.0889 + int(poi_id[-3:]) * 0.001,
        "longitude": 77.0595,
        "visit_duration_minutes": 60,
        "entry_cost": 0,
        "indoor": category in {"museum", "shopping", "religious"},
        "outdoor": category not in {"museum", "shopping", "religious"},
    }
    row.update(extra)
    return row


def dataset():
    rows = [poi(f"n{i:03d}", "nature", f"Nature spot {i}") for i in range(30)]
    rows += [poi(f"v{i:03d}", "viewpoint", f"View {i}") for i in range(20)]
    rows += [poi(f"r{i:03d}", "religious", f"St Church {i}") for i in range(25)]
    rows += [poi("m001", "museum", "Tea Museum"), poi("m002", "museum", "Heritage Museum")]
    rows += [poi("s001", "shopping", "Spice Market"), poi("s002", "shopping", "Covered Bazaar")]
    return rows


def prefs(**overrides):
    base = {
        "destination": "Munnar",
        "start_date": "2026-11-03",  # Tuesday
        "number_of_days": 2,
        "budget": 5000,
        "currency": "INR",
        "daily_start_time": "09:00",
        "daily_end_time": "18:00",
        "travel_mode": "driving",
        "interests": ["nature", "photography"],
        "preferred_categories": ["nature", "viewpoint"],
        "must_visit": [],
        "group_size": 2,
        "accessibility_required": False,
        "weather_condition": "clear",
    }
    base.update(overrides)
    return base


def ids(result):
    return [p["poi_id"] for p in result.pois]


def test_shortlist_is_deterministic_and_order_independent():
    rows = dataset()
    first = build_shortlist(prefs(), rows)
    second = build_shortlist(prefs(), rows)
    shuffled = rows[:]
    random.Random(7).shuffle(shuffled)
    third = build_shortlist(prefs(), shuffled)

    assert ids(first) == ids(second)
    assert first.reserve_ids == second.reserve_ids
    assert set(ids(third)) == set(ids(first))
    assert first.stats == second.stats


def test_requested_categories_get_the_higher_cap():
    result = build_shortlist(prefs(), dataset())
    counts = result.stats["per_category"]

    assert len(result.pois) <= sl.SHORTLIST_MAX + sl.SHORTLIST_INDOOR_RESERVE
    # nature and viewpoint are preferred categories.
    assert sl.SHORTLIST_CATEGORY_CAP < counts["nature"] <= sl.SHORTLIST_REQUESTED_CATEGORY_CAP
    assert counts["viewpoint"] <= sl.SHORTLIST_REQUESTED_CATEGORY_CAP
    assert result.stats["input"] == len(dataset())
    assert result.stats["output"] == len(result.pois)
    # 45+ places match, so no unrelated filler is added.
    assert result.stats["topup"] == 0


def test_unrequested_categories_keep_the_normal_cap():
    # "photography" matches viewpoints by interest, but only nature is a preferred category.
    result = build_shortlist(prefs(interests=["photography"], preferred_categories=["nature"]), dataset())

    assert result.stats["per_category"]["viewpoint"] <= sl.SHORTLIST_CATEGORY_CAP


def test_filler_is_limited_and_only_used_when_few_places_match():
    popular = [poi(f"l{i:03d}", "leisure", f"Garden {i}", description="park in Kerala") for i in range(15)]
    rows = [poi(f"v{i:03d}", "viewpoint", f"View {i}") for i in range(10)] + popular
    result = build_shortlist(prefs(interests=[], preferred_categories=["viewpoint"]), rows)
    leisure = [p for p in result.pois if p["category"] == "leisure"]

    assert result.stats["matching"] == 10
    assert result.stats["topup"] == len(leisure) == sl.SHORTLIST_TOPUP_MAX


def test_budget_counts_the_whole_group():
    rows = dataset() + [poi("b001", "nature", "Ticketed Falls", entry_cost=800)]
    # Per-day budget 2500: 800 fits for 2 people, not for 4.
    assert build_shortlist(prefs(group_size=2), rows).stats["dropped"]["over_budget"] == 0
    assert build_shortlist(prefs(group_size=4), rows).stats["dropped"]["over_budget"] == 1


def test_worship_sites_alternate_by_subcategory():
    rows = [poi(f"c{i:03d}", "religious", f"Church {i}", subcategory="church") for i in range(20)]
    rows += [poi(f"t{i:03d}", "religious", f"Temple {i}", subcategory="temple") for i in range(20)]
    rows += [poi(f"q{i:03d}", "religious", f"Masjid {i}", subcategory="mosque") for i in range(3)]
    result = build_shortlist(prefs(interests=["religious"], preferred_categories=["religious"]), rows)
    subs = [p["subcategory"] for p in result.pois]

    assert subs.count("mosque") == 3
    assert abs(subs.count("church") - subs.count("temple")) <= 1


def test_worship_cap_unless_requested():
    plain = build_shortlist(prefs(), dataset())
    worship = [p for p in plain.pois if p["category"] == "religious"]

    assert len(worship) <= sl.SHORTLIST_WORSHIP_CAP
    assert plain.stats["worship_cap"] == sl.SHORTLIST_WORSHIP_CAP

    asked = build_shortlist(prefs(interests=["religious"], preferred_categories=["religious"]), dataset())
    assert sum(p["category"] == "religious" for p in asked.pois) > sl.SHORTLIST_WORSHIP_CAP
    assert asked.stats["worship_cap"] == sl.SHORTLIST_REQUESTED_CATEGORY_CAP


def test_wants_worship_from_interests_or_categories():
    assert wants_worship(prefs(interests=["Temple visits"]))
    assert wants_worship(prefs(preferred_categories=["historical"]))
    assert not wants_worship(prefs())


def test_must_visit_is_always_included_even_if_filtered():
    rows = dataset() + [
        # Closed every trip day, above the per-day budget and 300 km away.
        poi("x001", "leisure", "Far Expensive Park", entry_cost=99999, latitude=12.8,
            closed_weekdays=[1, 2]),
    ]
    result = build_shortlist(prefs(must_visit=["Far Expensive Park"]), rows)

    assert "x001" in ids(result)
    assert result.stats["must_visit"] == 1


def test_indoor_reserve_is_present_and_prefers_museums():
    # Outdoor-only interests: the museums would not be shortlisted on relevance.
    result = build_shortlist(prefs(), dataset())

    assert len(result.reserve_ids) == sl.SHORTLIST_INDOOR_RESERVE
    assert set(result.reserve_ids[:2]) == {"m001", "m002"}
    by_id = {p["poi_id"]: p for p in result.pois}
    assert all(by_id[i]["indoor"] for i in result.reserve_ids)


def test_hard_filters_drop_closed_expensive_and_far_places():
    rows = dataset() + [
        poi("c001", "nature", "Closed Falls", closed_weekdays=[1, 2]),
        poi("c002", "nature", "Short Window Falls", opening_windows=[["17:30", "18:00"]]),
        poi("c003", "nature", "Pricey Falls", entry_cost=4000),
        poi("c004", "nature", "Distant Falls", latitude=11.5),
    ]
    result = build_shortlist(prefs(), rows)

    assert not {"c001", "c002", "c003", "c004"} & set(ids(result))
    assert result.stats["dropped"]["closed_or_too_short"] == 2
    assert result.stats["dropped"]["over_budget"] == 1
    assert result.stats["dropped"]["too_far"] == 1


def test_same_name_places_are_kept_once():
    rows = dataset() + [
        poi("d001", "viewpoint", "Photo Point"),
        poi("d002", "viewpoint", "Photo Point"),
        poi("d003", "nature", "Anamudi"),
        poi("d004", "nature", "Anamudi Peak"),
    ]
    result = build_shortlist(prefs(), rows)
    names = [p["name"] for p in result.pois]

    assert names.count("Photo Point") <= 1
    assert not {"Anamudi", "Anamudi Peak"} <= set(names)


def test_popularity_signals():
    assert not has_real_description(poi("p001", "nature", "Echo point"))
    assert has_real_description(poi("p002", "nature", "Echo", description="dam in Kerala, India"))
    assert sl.popularity(poi("p003", "nature", wikidata_id="Q1", override_source="estimate",
                             description="lake")) == 3


@pytest.mark.parametrize("days, expected", [(1, (14, 21)), (2, (28, 40))])
def test_result_limits_ask_for_two_to_three_times_the_visits(days, expected):
    from recommender.service import result_limits

    assert result_limits(prefs(number_of_days=days), 50) == expected
    # Never more than the shortlist holds.
    assert result_limits(prefs(number_of_days=days), 10) == (10, 10)
