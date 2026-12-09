"""Tests for ORBiS Phase II (M1): recommender/group_merge.py."""

from recommender.group_merge import (
    MemberPreferences,
    MergedPreferences,
    is_neutral_member,
    merge_preferences,
)
from recommender.models import UserPreferences


def _base_trip(**overrides):
    base = {
        "destination": "Munnar",
        "start_date": "2026-12-20",
        "number_of_days": 3,
        "currency": "INR",
        "daily_start_time": "09:00",
        "daily_end_time": "18:00",
        "travel_mode": "driving",
        "interests": [],
        "preferred_categories": [],
        "must_visit": [],
        "group_size": 1,
        "accessibility_required": False,
        "weather_condition": "clear",
    }
    base.update(overrides)
    return base


def test_normal_group_preference_merge():
    base = _base_trip()
    members = [
        MemberPreferences(
            member_id="m1",
            name="Asha",
            interests=["history", "nature"],
            preferred_categories=["museum", "nature"],
            must_visit=["Tea Museum"],
            budget=1000,
            accessibility_required=False,
        ),
        MemberPreferences(
            member_id="m2",
            name="Bala",
            interests=["nature", "tea"],
            preferred_categories=["nature", "viewpoint"],
            must_visit=["Tea Museum"],
            budget=1500,
            accessibility_required=True,
        ),
    ]

    result = merge_preferences(base, members)

    assert isinstance(result, MergedPreferences)
    validated = UserPreferences.model_validate(result.preferences)
    assert validated.group_size == 2
    assert validated.interests == ["nature", "history", "tea"]
    assert validated.preferred_categories == ["nature", "museum", "viewpoint"]
    assert validated.must_visit == ["Tea Museum"]
    assert validated.budget == 2000.0
    assert validated.accessibility_required is True
    assert result.weights["interests"] == {"nature": 1.0, "history": 0.5, "tea": 0.5}
    assert result.weights["preferred_categories"] == {
        "nature": 1.0,
        "museum": 0.5,
        "viewpoint": 0.5,
    }
    assert result.neutral_members == []
    assert any("budget" in conflict.lower() for conflict in result.conflicts)


def test_single_member_must_visit_among_three_is_retained_and_reported_as_conflict():
    base = _base_trip()
    members = [
        MemberPreferences(
            member_id="m1",
            name="Asha",
            interests=["nature"],
            preferred_categories=["nature"],
            must_visit=["Tea Museum", "Echo Point"],
            budget=1000,
        ),
        MemberPreferences(
            member_id="m2",
            name="Bala",
            interests=["nature"],
            preferred_categories=["nature"],
            must_visit=["Tea Museum"],
            budget=1000,
        ),
        MemberPreferences(
            member_id="m3",
            name="Chitra",
            interests=["nature"],
            preferred_categories=["nature"],
            must_visit=[],
            budget=1000,
        ),
    ]

    result = merge_preferences(base, members)

    assert result.preferences["must_visit"] == ["Tea Museum", "Echo Point"]
    assert len(result.conflicts) == 1
    assert "Echo Point" in result.conflicts[0]
    assert "Asha" in result.conflicts[0]


def test_explicit_base_budget_overrides_member_budgets():
    base = _base_trip(budget=4500)
    members = [
        MemberPreferences(
            member_id="m1",
            name="Asha",
            interests=["nature"],
            budget=800,
        ),
        MemberPreferences(
            member_id="m2",
            name="Bala",
            interests=["wildlife"],
            budget=1200,
        ),
    ]

    result = merge_preferences(base, members)

    assert result.preferences["budget"] == 4500.0
    assert any("budget" in conflict.lower() for conflict in result.conflicts)


def test_explicit_base_budget_zero_overrides_positive_member_budgets():
    base = _base_trip(budget=0)
    members = [
        MemberPreferences(
            member_id="m1",
            name="Asha",
            interests=["nature"],
            budget=800,
        ),
        MemberPreferences(
            member_id="m2",
            name="Bala",
            interests=["wildlife"],
            budget=1200,
        ),
    ]

    result = merge_preferences(base, members)

    assert result.preferences["budget"] == 0.0
    assert any("budget" in conflict.lower() for conflict in result.conflicts)


def test_two_members_with_identical_interests_produce_weight_one():
    base = _base_trip()
    members = [
        MemberPreferences(
            member_id="m1",
            name="Asha",
            interests=["nature", "photography", "nature"],
            preferred_categories=["viewpoint"],
            budget=1000,
        ),
        MemberPreferences(
            member_id="m2",
            name="Bala",
            interests=["Nature", "Photography"],
            preferred_categories=["viewpoint"],
            budget=1000,
        ),
    ]

    result = merge_preferences(base, members)

    assert result.weights["interests"] == {"nature": 1.0, "photography": 1.0}
    assert result.weights["preferred_categories"] == {"viewpoint": 1.0}


def test_frequency_tie_preserves_first_seen_order():
    base = _base_trip()
    members = [
        MemberPreferences(
            member_id="m1",
            name="Asha",
            interests=["zebra", "alpha"],
            preferred_categories=["shopping", "beach"],
        ),
        MemberPreferences(
            member_id="m2",
            name="Bala",
            interests=["beta"],
            preferred_categories=["adventure"],
        ),
    ]

    result = merge_preferences(base, members)

    assert result.preferences["interests"] == ["zebra", "alpha", "beta"]
    assert result.preferences["preferred_categories"] == ["shopping", "beach", "adventure"]


def test_lowest_positive_budget_ignores_non_positive_values():
    base = _base_trip()
    members = [
        MemberPreferences(member_id="m1", name="Asha", interests=["nature"], budget=0),
        MemberPreferences(member_id="m2", name="Bala", interests=["nature"], budget=-200),
        MemberPreferences(member_id="m3", name="Chitra", interests=["nature"], budget=None),
        MemberPreferences(member_id="m4", name="Dev", interests=["nature"], budget=600),
        MemberPreferences(member_id="m5", name="Esha", interests=["nature"], budget=900),
    ]

    result = merge_preferences(base, members)

    assert result.preferences["budget"] == 3000.0  # 600 * 5 members
    assert any("budget" in conflict.lower() for conflict in result.conflicts)


def test_accessibility_required_when_base_or_any_member_requires_it():
    members_no_acc = [
        MemberPreferences(member_id="m1", name="Asha", interests=["nature"], accessibility_required=False),
        MemberPreferences(member_id="m2", name="Bala", interests=["nature"], accessibility_required=False),
    ]
    assert merge_preferences(_base_trip(accessibility_required=False), members_no_acc).preferences[
        "accessibility_required"
    ] is False
    assert merge_preferences(_base_trip(accessibility_required=True), members_no_acc).preferences[
        "accessibility_required"
    ] is True


def test_neutral_members_are_identified():
    neutral = MemberPreferences(member_id="m2", name="Bala", interests=[], preferred_categories=[])
    cat_only = MemberPreferences(member_id="m3", name="Chitra", interests=[], preferred_categories=["museum"])
    int_only = MemberPreferences(member_id="m1", name="Asha", interests=["nature"], preferred_categories=[])

    assert is_neutral_member(neutral) is True
    assert is_neutral_member(cat_only) is False
    assert is_neutral_member(int_only) is False

    result = merge_preferences(_base_trip(), [int_only, neutral, cat_only])

    assert result.neutral_members == ["m2"]
    assert result.preferences["group_size"] == 3
    assert result.weights["interests"] == {"nature": round(1 / 3, 4)}
    assert result.weights["preferred_categories"] == {"museum": round(1 / 3, 4)}


def test_empty_members_does_not_mutate_base():
    base = _base_trip(budget=1500, interests=["History"])
    snapshot = dict(base)

    result = merge_preferences(base, [])

    assert base == snapshot
    assert result.preferences["interests"] == ["history"]
    assert result.preferences["budget"] == 1500.0
    assert result.conflicts == []
    assert result.neutral_members == []


def test_task_guide_three_member_m1_example():
    asha = MemberPreferences(
        member_id="asha",
        name="Asha",
        interests=["tea", "nature"],
        preferred_categories=["museum"],
        must_visit=["Tea Museum"],
        budget=5000,
    )
    ben = MemberPreferences(
        member_id="ben",
        name="Ben",
        interests=["nature", "adventure"],
        preferred_categories=["adventure"],
        must_visit=["Tea Museum"],
        budget=4000,
        accessibility_required=True,
    )
    cy = MemberPreferences(
        member_id="cy",
        name="Cy",
        interests=[],
        preferred_categories=[],
        must_visit=[],
        budget=0,
    )

    result = merge_preferences({"destination": "Munnar"}, [asha, ben, cy])

    assert result.preferences["group_size"] == 3
    assert result.preferences["budget"] == 12000
    assert result.preferences["accessibility_required"] is True
    assert result.weights["interests"]["nature"] == round(2 / 3, 4)
    assert abs(result.weights["interests"]["nature"] - 0.67) < 0.01
    assert is_neutral_member(cy) is True
    assert result.neutral_members == ["cy"]

    empty_result = merge_preferences({}, [])
    assert empty_result.preferences["group_size"] == 1
