"""Recommender test set: realistic traveller profiles and what a sensible
ranking must do for each.

Runs offline in canned mode on the sample places
(recommender/data/pois.json)."""
import copy
import json
from pathlib import Path

from recommender.service import recommend

DATA = Path(__file__).resolve().parents[2] / "recommender" / "data"
BASE = json.loads((DATA / "user_preferences.json").read_text(encoding="utf-8"))
POIS = json.loads((DATA / "pois.json").read_text(encoding="utf-8"))
COST_BY_NAME = {p["name"]: p["entry_cost"] for p in POIS}


def ranked(**changes):
    prefs = {**copy.deepcopy(BASE), **changes}
    return [p.name for p in recommend(prefs, copy.deepcopy(POIS), "canned").recommended_places]


# --- 6 baseline profile tests ---

def test_must_visit_is_always_included():
    assert "Tea Museum" in ranked(must_visit=["Tea Museum"])
    assert "Rose Garden" in ranked(
        must_visit=["Rose Garden"], interests=["tea"], preferred_categories=["museum"]
    )


def test_interest_shapes_the_top_of_the_list():
    top = ranked(interests=["history"], preferred_categories=["historical"], must_visit=[])[:3]
    assert "CSI Christ Church" in top
    top = ranked(interests=["nature"], preferred_categories=["nature"], must_visit=[])[:5]
    assert sum(
        n in top
        for n in [
            "Mattupetty Dam",
            "Echo Point",
            "Attukad Waterfalls",
            "Eravikulam National Park",
            "Kundala Lake",
        ]
    ) >= 3


def test_budget_prefers_cheaper_places():
    cheap = ranked(budget=300, must_visit=[], interests=["nature"], preferred_categories=["nature"])
    assert cheap.index("Attukad Waterfalls") < cheap.index("Eravikulam National Park")


def test_rain_lifts_indoor_places():
    dry = ranked(
        weather_condition="clear",
        must_visit=[],
        interests=["history", "tea"],
        preferred_categories=["museum", "historical"],
    )
    wet = ranked(
        weather_condition="rainy",
        must_visit=[],
        interests=["history", "tea"],
        preferred_categories=["museum", "historical"],
    )
    assert wet.index("Tea Museum") <= dry.index("Tea Museum")


def test_nothing_unknown_is_ever_returned():
    names = {p["name"] for p in POIS}
    for kw in ({}, {"interests": ["trekking"]}, {"group_size": 6}, {"number_of_days": 3}):
        assert set(ranked(**kw)) <= names


def test_same_input_same_output():
    assert ranked() == ranked()


# --- 10 extra realistic profile tests ---

def test_accessibility_required_avoids_strenuous_trek_first():
    # A traveller who needs step-free/easy access should not get high-altitude or trek-style viewpoints ranked first.
    order = ranked(
        accessibility_required=True,
        interests=["nature", "viewpoint", "tea"],
        preferred_categories=["nature", "viewpoint", "museum"],
        must_visit=[],
    )
    assert order
    assert order[0] not in {
        "Eravikulam National Park",
        "Top Station",
        "Lockhart Gap View Point",
        "Pothamedu View Point",
    }


def test_family_with_children():
    # A family with children enjoying nature and tea should see calm, kid-friendly gardens, lakes, and the Tea Museum near the top.
    top = ranked(
        group_size=4,
        interests=["nature", "tea", "leisure"],
        preferred_categories=["nature", "museum"],
        must_visit=[],
    )[:5]
    assert sum(
        n in top
        for n in ["Tea Museum", "Mattupetty Dam", "Rose Garden", "Blossom Park", "Kundala Lake"]
    ) >= 3


def test_photographer_prefers_viewpoints_and_scenic_spots():
    # A photographer should see Photo Point near the very top along with scenic viewpoints.
    top = ranked(
        interests=["photography", "nature"],
        preferred_categories=["viewpoint", "nature"],
        must_visit=[],
    )[:5]
    assert "Photo Point" in top[:3]
    assert sum(
        n in top
        for n in ["Photo Point", "Top Station", "Pothamedu View Point", "Lockhart Gap View Point"]
    ) >= 2


def test_history_lover():
    # A history and heritage lover should get CSI Christ Church and Tea Museum as the top two picks.
    top = ranked(
        interests=["history", "heritage"],
        preferred_categories=["historical", "museum"],
        must_visit=[],
    )[:2]
    assert set(top) == {"CSI Christ Church", "Tea Museum"}


def test_tight_budget_of_200():
    # On a Rs 200 budget (10% cap = Rs 20), free and <=Rs 20 spots should outrank costly Rs 200 park entry and dominate the top 5.
    order = ranked(
        budget=200,
        interests=["nature", "viewpoint"],
        preferred_categories=["nature", "viewpoint"],
        must_visit=[],
    )
    assert order.index("Attukad Waterfalls") < order.index("Eravikulam National Park")
    assert all(COST_BY_NAME[name] <= 20 for name in order[:5])


def test_luxury_budget():
    # On a Rs 10,000 luxury budget, higher-entry flagship attractions like Eravikulam National Park and Tea Museum are not penalized.
    top = ranked(
        budget=10000,
        interests=["nature", "tea"],
        preferred_categories=["nature", "museum"],
        must_visit=[],
    )[:5]
    assert "Eravikulam National Park" in top and "Tea Museum" in top


def test_one_day_trip():
    # A 1-day visitor wanting tea and nature should still receive a complete, valid slate of top stops including the must-visit.
    order = ranked(
        number_of_days=1,
        interests=["tea", "nature"],
        preferred_categories=["museum", "nature"],
        must_visit=["Tea Museum"],
    )
    assert "Tea Museum" in order and len(order) >= 3


def test_five_day_trip_returns_enough_places():
    # A 5-day trip with broad interests should return enough distinct places to fill multiple days.
    order = ranked(
        number_of_days=5,
        interests=["nature", "tea", "history", "shopping"],
        preferred_categories=["nature", "viewpoint", "museum", "historical", "shopping"],
        must_visit=[],
    )
    assert len(order) >= 10


def test_outdoor_must_visit_included_on_rainy_day():
    # An outdoor must-visit must still be returned on a rainy day, while an indoor favourite ranks no lower than it.
    order = ranked(
        weather_condition="rainy",
        interests=["tea", "history"],
        preferred_categories=["museum", "historical"],
        must_visit=["Eravikulam National Park"],
    )
    assert "Eravikulam National Park" in order
    assert order.index("Tea Museum") < order.index("Eravikulam National Park")


def test_profile_with_no_interests_returns_something_sensible():
    # Even when a visitor gives no interests, preferred categories, or must-visits, the recommender should suggest popular highlights instead of nothing.
    order = ranked(
        interests=[],
        preferred_categories=[],
        must_visit=[],
    )
    assert len(order) >= 3
