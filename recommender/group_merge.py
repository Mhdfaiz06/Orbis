"""ORBiS Phase II (M1): Group Preference Merge.

Pure functions and dataclasses for merging multiple group members' travel
preferences into a single recommender-compatible preferences dictionary,
tracking conflicts, preference weights, and neutral members.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass
class MemberPreferences:
    """Individual preferences submitted by one group member."""

    member_id: str
    name: str
    interests: list[str] = field(default_factory=list)
    preferred_categories: list[str] = field(default_factory=list)
    must_visit: list[str] = field(default_factory=list)
    budget: Optional[float] = None
    accessibility_required: bool = False


@dataclass
class MergedPreferences:
    """Result of merging group member preferences with base trip settings."""

    preferences: dict[str, Any]
    conflicts: list[str] = field(default_factory=list)
    weights: dict[str, dict[str, float]] = field(default_factory=dict)
    neutral_members: list[str] = field(default_factory=list)


def _normalize_items(items: Optional[list[str]], *, lowercase: bool = True) -> list[str]:
    """Strip blanks and deduplicate items while preserving first-seen order."""

    seen: dict[str, str] = {}
    for raw in items or []:
        text = str(raw).strip()
        if not text:
            continue
        key = text.lower()
        if key not in seen:
            seen[key] = key if lowercase else text
    return list(seen.values())


def is_neutral_member(member: MemberPreferences) -> bool:
    """Return True when a member has neither interests nor preferred categories."""

    return (
        not _normalize_items(member.interests)
        and not _normalize_items(member.preferred_categories)
    )


def _merge_ranked_items(
    member_lists: list[list[str]],
    group_size: int,
) -> tuple[list[str], dict[str, float]]:
    """Merge normalized lists by member frequency, breaking ties by first-seen order."""

    counts: dict[str, int] = {}
    first_seen: dict[str, int] = {}
    order_index = 0

    for items in member_lists:
        for item in items:
            if item not in first_seen:
                first_seen[item] = order_index
                order_index += 1
            counts[item] = counts.get(item, 0) + 1

    merged = sorted(counts, key=lambda item: (-counts[item], first_seen[item]))
    weights = {
        item: round(counts[item] / group_size, 4)
        for item in merged
    }
    return merged, weights


def _merge_must_visit(members: list[MemberPreferences]) -> tuple[list[str], list[str]]:
    """Combine all must-visit requests and flag places requested by only one member."""

    display_names: dict[str, str] = {}
    requesters: dict[str, list[str]] = {}

    for member in members:
        for place in _normalize_items(member.must_visit, lowercase=False):
            key = place.lower()
            if key not in display_names:
                display_names[key] = place
            requesters.setdefault(key, []).append(member.name or member.member_id)

    combined = list(display_names.values())
    conflicts: list[str] = []

    if len(members) > 1:
        for key, place in display_names.items():
            if len(requesters[key]) == 1:
                conflicts.append(
                    f"Must-visit '{place}' was requested by only one member ({requesters[key][0]})."
                )

    return combined, conflicts


def _resolve_budget(
    base: dict[str, Any],
    members: list[MemberPreferences],
) -> tuple[float, list[str]]:
    """Resolve group budget from base override or lowest positive member budget."""

    positive_budgets: list[float] = []
    for member in members:
        if member.budget is None:
            continue
        amount = float(member.budget)
        if amount > 0:
            positive_budgets.append(amount)

    conflicts: list[str] = []
    unique_budgets = sorted(set(positive_budgets))
    if len(unique_budgets) > 1:
        conflicts.append(
            f"Member budgets differ (lowest {unique_budgets[0]:g}, highest {unique_budgets[-1]:g})."
        )

    if "budget" in base and base["budget"] is not None:
        return float(base["budget"]), conflicts

    if positive_budgets:
        return min(positive_budgets) * len(members), conflicts

    return 0.0, conflicts


def merge_preferences(
    base: dict[str, Any],
    members: list[MemberPreferences],
) -> MergedPreferences:
    """Merge base trip settings with a list of group MemberPreferences."""

    preferences = dict(base)

    if not members:
        preferences["interests"] = _normalize_items(base.get("interests"))
        preferences["preferred_categories"] = _normalize_items(base.get("preferred_categories"))
        preferences["must_visit"] = _normalize_items(base.get("must_visit"), lowercase=False)
        base_budget = base.get("budget")
        preferences["budget"] = float(base_budget) if base_budget is not None else 0.0
        preferences["group_size"] = int(base.get("group_size", 1))
        preferences["accessibility_required"] = bool(base.get("accessibility_required", False))
        return MergedPreferences(
            preferences=preferences,
            conflicts=[],
            weights={"interests": {}, "preferred_categories": {}},
            neutral_members=[],
        )

    group_size = len(members)
    neutral_members = [member.member_id for member in members if is_neutral_member(member)]

    member_interests = [_normalize_items(member.interests) for member in members]
    member_categories = [_normalize_items(member.preferred_categories) for member in members]

    merged_interests, interest_weights = _merge_ranked_items(member_interests, group_size)
    merged_categories, category_weights = _merge_ranked_items(member_categories, group_size)

    must_visit, must_visit_conflicts = _merge_must_visit(members)
    budget, budget_conflicts = _resolve_budget(base, members)

    accessibility_required = bool(base.get("accessibility_required", False)) or any(
        bool(member.accessibility_required) for member in members
    )

    preferences["interests"] = merged_interests
    preferences["preferred_categories"] = merged_categories
    preferences["must_visit"] = must_visit
    preferences["budget"] = budget
    preferences["group_size"] = group_size
    preferences["accessibility_required"] = accessibility_required

    return MergedPreferences(
        preferences=preferences,
        conflicts=[*must_visit_conflicts, *budget_conflicts],
        weights={
            "interests": interest_weights,
            "preferred_categories": category_weights,
        },
        neutral_members=neutral_members,
    )
