"""recommender/group.py: merge rules, fits, satisfaction and fairness boosts (F4)."""

import pytest

from recommender.group import (
    GroupError,
    check_member_prefs,
    fairness_boosts,
    fits,
    member_satisfaction,
    merge_preferences,
)

TRIP = {"name": "Munnar Dec", "region": "munnar", "start_date": "2026-12-20", "days": 2}
NAMES = {"p1": "Tea Museum", "p2": "Temple", "p3": "Peak"}


def member(mid, name, **prefs):
    base = {"interests": ["nature"], "budget_per_person": 3000}
    return {"member_id": mid, "display_name": name, "preferences": check_member_prefs({**base, **prefs})}


def test_weights_star_counts_double_and_are_normalised():
    merged = merge_preferences([member("a", "Anna", interests=["nature", "tea"], starred=["nature"]),
                                member("b", "Ravi", interests=["religious"])], TRIP, NAMES)

    assert merged["weights"] == {"nature": 0.5, "religious": 0.25, "tea": 0.25}
    assert merged["interests"][0] == "nature"
    assert merged["preferred_categories"] == ["nature", "religious"]


def test_slowest_pace_lowest_budget_and_party_size():
    merged = merge_preferences([member("a", "Anna", pace="packed", budget_per_person=5000),
                                member("b", "Ravi", pace="relaxed", budget_per_person=2000),
                                member("c", "Mia", pace="balanced", budget_per_person=3000)], TRIP, NAMES)

    assert merged["pace"] == "relaxed" and (merged["daily_start_time"], merged["daily_end_time"]) == ("10:00", "17:00")
    assert merged["budget_per_person"] == 2000 and merged["budget"] == 6000 and merged["group_size"] == 3


def test_must_visits_union_avoid_wins_with_warnings():
    merged = merge_preferences([member("a", "Anna", must_visit=["p1", "p2", "p3"]),
                                member("b", "Ravi", must_visit=["p1"], avoid=["p2"])], TRIP, NAMES)

    assert merged["must_visit_ids"] == ["p1", "p3"] and merged["must_visit"] == ["Tea Museum", "Peak"]
    assert merged["avoid_ids"] == ["p2"]
    assert any("Temple" in w and "avoid" in w for w in merged["warnings"])
    assert any("Anna has 3 must-sees for 2 day(s)" in w for w in merged["warnings"])


def test_unknown_places_are_refused():
    with pytest.raises(GroupError):
        merge_preferences([member("a", "Anna", avoid=["nowhere"])], TRIP, NAMES)


@pytest.mark.parametrize("prefs, message", [
    ({"interests": [], "budget_per_person": 1}, "at least one"),
    ({"interests": list("abcdef"), "budget_per_person": 1}, "at most 5"),
    ({"interests": ["a", "b", "c"], "starred": ["a", "b", "c"], "budget_per_person": 1}, "at most 2"),
    ({"interests": ["a"], "starred": ["b"], "budget_per_person": 1}, "one of your interests"),
    ({"interests": ["a"], "pace": "fast", "budget_per_person": 1}, "Pace"),
    ({"interests": ["a"], "budget_per_person": 0}, "greater than zero"),
])
def test_member_prefs_are_checked(prefs, message):
    with pytest.raises(GroupError, match=message):
        check_member_prefs(prefs)


def test_fits_by_category_or_word():
    prefs = check_member_prefs({"interests": ["heritage", "tea"], "budget_per_person": 1})

    assert fits({"category": "historical", "name": "Fort"}, prefs)
    assert fits({"category": "museum", "name": "Lockhart Tea Museum"}, prefs)
    assert not fits({"category": "nature", "name": "Peak"}, prefs)


def test_satisfaction_per_day_and_boosts_only_for_the_unserved():
    a = member("a", "Anna", interests=["nature"])
    r = member("b", "Ravi", interests=["religious"])
    visits = [{"day": 1, "poi_id": "n1", "category": "nature", "name": "Peak"},
              {"day": 2, "poi_id": "n2", "category": "nature", "name": "Lake"},
              {"day": 2, "poi_id": "t1", "category": "religious", "name": "Temple"}]

    sat = member_satisfaction(visits, [a, r], [1, 2])
    assert sat[0] == {"member_id": "a", "name": "Anna", "matching_stops": 2, "fit": 0.67, "per_day": [1, 1], "served": True}
    assert sat[1]["per_day"] == [0, 1] and not sat[1]["served"]

    pool = [{"poi_id": "t2", "category": "religious", "name": "Church"},
            {"poi_id": "n3", "category": "nature", "name": "Falls"},
            {"poi_id": "t3", "category": "religious", "name": "Mosque"}]
    assert fairness_boosts(sat, pool, members=[a, r], exclude=["t3"]) == {"t2": 0.3}
