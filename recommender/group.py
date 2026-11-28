"""Group trips: merge member preferences, measure how well a plan fits each member, boost the under-served (F4).

Pure functions, no I/O. Rules (V1_FEATURES.md F4):
- interest weight = sum of member weights (starred = 2, others = 1), normalised;
- pace = the slowest member; budget per person = the minimum; party size = member count;
- must-visits = union (warning if a member has more than one per day); avoid = union, a hard exclusion.
- fairness: a member is served when every day has at least one stop matching their interests. Matching candidates of
  an under-served member get a preference boost (default +0.3) for a re-plan; the planner re-plans at most twice.
"""

from __future__ import annotations

from typing import Iterable, Optional

# Interest word -> recommender category (the dashboard's interest list). Words with no category match on name and
# description (for example "tea" matches "Lockhart Tea Museum").
INTEREST_CATEGORIES = {
    "nature": "nature",
    "heritage": "historical",
    "historical": "historical",
    "adventure": "adventure",
    "wildlife": "wildlife",
    "religious": "religious",
    "temple": "religious",
    "museum": "museum",
    "viewpoint": "viewpoint",
    "shopping": "shopping",
    "beach": "beach",
    "leisure": "leisure",
}

PACES = ("relaxed", "balanced", "packed")                   # slowest first
PACE_HOURS = {"relaxed": ("10:00", "17:00"), "balanced": ("09:00", "18:00"), "packed": ("08:00", "20:00")}
MAX_INTERESTS = 5
MAX_STARRED = 2
DEFAULT_BOOST = 0.3


class GroupError(ValueError):
    """Member preferences that break the rules (too many interests, unknown pace, ...)."""


def check_member_prefs(prefs: dict) -> dict:
    """Normalised MemberPrefs, or GroupError."""

    interests = [str(i).strip().lower() for i in prefs.get("interests") or [] if str(i).strip()]
    interests = list(dict.fromkeys(interests))
    starred = [str(i).strip().lower() for i in prefs.get("starred") or [] if str(i).strip()]
    starred = list(dict.fromkeys(starred))

    if not interests:
        raise GroupError("Pick at least one interest.")

    if len(interests) > MAX_INTERESTS:
        raise GroupError(f"Pick at most {MAX_INTERESTS} interests.")

    if len(starred) > MAX_STARRED:
        raise GroupError(f"Star at most {MAX_STARRED} interests.")

    if any(s not in interests for s in starred):
        raise GroupError("A starred interest must be one of your interests.")

    pace = (prefs.get("pace") or "balanced").strip().lower()

    if pace not in PACES:
        raise GroupError(f"Pace must be one of {', '.join(PACES)}.")

    try:
        budget = float(prefs.get("budget_per_person") or 0)
    except (TypeError, ValueError) as e:
        raise GroupError("budget_per_person must be a number.") from e

    if budget <= 0:
        raise GroupError("budget_per_person must be greater than zero.")

    return {
        "interests": interests,
        "starred": starred,
        "pace": pace,
        "budget_per_person": budget,
        "must_visit": list(dict.fromkeys(prefs.get("must_visit") or [])),
        "avoid": list(dict.fromkeys(prefs.get("avoid") or [])),
        "mobility": prefs.get("mobility") or "any",
    }


def interest_weights(members: list[dict]) -> dict[str, float]:
    raw: dict[str, float] = {}

    for m in members:
        prefs = m["preferences"]

        for interest in prefs["interests"]:
            raw[interest] = raw.get(interest, 0.0) + (2.0 if interest in prefs["starred"] else 1.0)

    total = sum(raw.values()) or 1.0
    return {k: round(v / total, 4) for k, v in sorted(raw.items(), key=lambda kv: (-kv[1], kv[0]))}


def merge_preferences(members: list[dict], trip: dict, names_by_id: Optional[dict[str, str]] = None) -> dict:
    """A recommender user_preferences dict for the whole party, plus `weights`, `avoid_ids` and `warnings`.

    `members`: [{member_id, display_name, preferences: MemberPrefs}]; `trip`: {name, region, start_date, days,
    destination}; `names_by_id`: poi_id -> name for the region (must-visits are sent to the recommender by name).
    """

    if not members:
        raise GroupError("A trip needs at least one member to plan.")

    names_by_id = names_by_id or {}
    warnings: list[str] = []
    weights = interest_weights(members)
    pace = min((m["preferences"]["pace"] for m in members), key=PACES.index)
    per_person = min(m["preferences"]["budget_per_person"] for m in members)
    party = len(members)
    avoid = sorted({p for m in members for p in m["preferences"]["avoid"]})
    days = int(trip["days"])
    must: list[str] = []

    for m in members:
        wanted = [p for p in m["preferences"]["must_visit"] if p not in avoid]
        dropped = [p for p in m["preferences"]["must_visit"] if p in avoid]

        for p in dropped:
            warnings.append(f"{names_by_id.get(p, p)} is a must-see for {m['display_name']} but someone wants to "
                            f"avoid it; it is left out.")

        asked = len(m["preferences"]["must_visit"])

        if asked > days:
            warnings.append(f"{m['display_name']} has {asked} must-sees for {days} day(s); not all may fit.")

        for p in wanted:
            if p not in must:
                must.append(p)

    unknown = [p for p in must + avoid if names_by_id and p not in names_by_id]

    if unknown:
        raise GroupError(f"Not verified places in this region: {', '.join(unknown)}.")

    categories = list(dict.fromkeys(INTEREST_CATEGORIES[i] for i in weights if i in INTEREST_CATEGORIES))
    start, end = PACE_HOURS[pace]

    return {
        "destination": trip.get("destination") or trip["region"].title(),
        "start_date": str(trip["start_date"]),
        "number_of_days": days,
        "budget": per_person * party,
        "currency": "INR",
        "daily_start_time": start,
        "daily_end_time": end,
        "travel_mode": "driving",
        "interests": list(weights),
        "preferred_categories": categories,
        "must_visit": [names_by_id.get(p, p) for p in must],
        "group_size": party,
        "accessibility_required": any(m["preferences"].get("mobility") == "limited" for m in members),
        "weather_condition": "clear",
        # extras, not part of UserPreferences
        "weights": weights,
        "pace": pace,
        "budget_per_person": per_person,
        "avoid_ids": avoid,
        "must_visit_ids": must,
        "warnings": warnings,
    }


def fits(poi: dict, prefs: dict) -> bool:
    """A place fits a member when its category is one of their interests, or an interest word is in its name or
    description."""

    category = (poi.get("category") or "").lower()
    text = f"{poi.get('name') or ''} {poi.get('description') or ''}".lower()

    for interest in prefs["interests"]:
        if INTEREST_CATEGORIES.get(interest) == category or interest == category:
            return True

        if interest not in INTEREST_CATEGORIES and interest in text:
            return True

    return False


def member_satisfaction(itinerary_visits: list[dict], members: list[dict], days: Optional[Iterable[int]] = None) -> list[dict]:
    """Per member: matching stops, fit (share of stops), matches per day, served (>= 1 match every day).

    `itinerary_visits`: [{day, poi_id, name, category, description}]."""

    day_list = sorted(set(days) if days is not None else {v["day"] for v in itinerary_visits})
    total = len(itinerary_visits)
    out = []

    for m in members:
        per_day = {d: 0 for d in day_list}

        for v in itinerary_visits:
            if fits(v, m["preferences"]):
                per_day[v["day"]] = per_day.get(v["day"], 0) + 1

        matching = sum(per_day.values())
        out.append({
            "member_id": m["member_id"],
            "name": m["display_name"],
            "matching_stops": matching,
            "fit": round(matching / total, 2) if total else 0.0,
            "per_day": [per_day[d] for d in day_list],
            "served": all(per_day[d] >= 1 for d in day_list) if day_list else False,
        })

    return out


def fairness_boosts(satisfaction: list[dict], candidates: list[dict], threshold: float = 1,
                    members: Optional[list[dict]] = None, boost: float = DEFAULT_BOOST,
                    exclude: Iterable[str] = ()) -> dict[str, float]:
    """poi_id -> preference boost for candidates matching a member below the threshold (matches per day)."""

    by_id = {m["member_id"]: m for m in members or []}
    skip = set(exclude)
    boosts: dict[str, float] = {}

    for s in satisfaction:
        if s["per_day"] and min(s["per_day"]) >= threshold:
            continue

        member = by_id.get(s["member_id"])

        if member is None:
            continue

        for poi in candidates:
            if poi["poi_id"] not in skip and fits(poi, member["preferences"]):
                boosts[poi["poi_id"]] = round(boosts.get(poi["poi_id"], 0.0) + boost, 2)

    return boosts
