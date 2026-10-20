"""
Deterministic offline recommender (RECOMMENDER_MODE=canned).

Used when Gemini or the internet is unavailable during the demo.
It scores only the given POIs with simple keyword / category rules
and produces the same shape as the live path, so the validator can
check it exactly like an LLM reply.
"""

import re

from .scoring import calculate_budget_score
from .weather_scoring import calculate_weather_score


# Interest keyword -> recommender categories it relates to.
INTEREST_CATEGORIES = {
    "nature": {"nature", "viewpoint", "wildlife"},
    "tea": {"museum", "nature"},
    "heritage": {"historical", "museum", "religious"},
    "history": {"historical", "museum"},
    "culture": {"historical", "museum", "religious", "shopping"},
    "adventure": {"adventure", "nature"},
    "trekking": {"adventure", "nature", "viewpoint"},
    "photography": {"viewpoint", "nature"},
    "wildlife": {"wildlife", "nature"},
    "food": {"shopping"},
    "shopping": {"shopping"},
    "religious": {"religious"},
    "spiritual": {"religious"},
    "museum": {"museum"},
    "beach": {"beach"},
    "leisure": {"leisure"},
}

# Categories considered "related" for a partial category match.
RELATED_CATEGORIES = {
    "nature": {"viewpoint", "wildlife"},
    "viewpoint": {"nature"},
    "wildlife": {"nature"},
    "historical": {"museum", "religious"},
    "museum": {"historical"},
    "religious": {"historical"},
    "adventure": {"nature"},
    "shopping": {"leisure"},
    "leisure": {"shopping"},
    "beach": {"leisure"},
}


def _words(text):
    return set(re.findall(r"[a-z]+", text.lower()))


def _interest_tokens(interests):
    tokens = set()

    for interest in interests:
        tokens |= _words(interest)

    return tokens


def _interest_score(poi, interest_tokens):
    """Return (score 0-3, matched interest keywords)."""

    text_words = _words(poi["name"] + " " + poi["description"])

    by_category = {
        token
        for token in interest_tokens
        if poi["category"] in INTEREST_CATEGORIES.get(token, set())
    }

    by_text = interest_tokens & text_words

    if by_category and by_text:
        return 3, sorted(by_category | by_text)

    if by_category:
        return 2, sorted(by_category)

    if by_text:
        return 1, sorted(by_text)

    return 0, []


def _category_score(poi, preferred):
    if poi["category"] in preferred:
        return 2

    related = RELATED_CATEGORIES.get(poi["category"], set())

    if related & preferred:
        return 1

    return 0


def canned_recommendations(user_preferences, pois):
    """
    Build a recommendation result from the POI list alone.

    Returns the same dict shape as recommendation.get_recommendations,
    sorted by score (ties broken by poi_id for determinism).
    """

    interest_tokens = _interest_tokens(
        user_preferences.get("interests", [])
    )

    preferred = set(
        user_preferences.get("preferred_categories", [])
    )

    must_visit = set(user_preferences.get("must_visit", []))

    places = []

    for poi in pois:
        mandatory = (
            poi["poi_id"] in must_visit
            or poi["name"] in must_visit
        )

        interest_match, matched = _interest_score(
            poi,
            interest_tokens
        )

        category_match = _category_score(poi, preferred)

        relevant = interest_match > 0 or category_match > 0

        if not relevant and not mandatory:
            continue

        breakdown = {
            "interest_match": interest_match,
            "category_match": category_match,
            "must_visit": 2 if mandatory else 0,
            "poi_relevance": 1 if relevant else 0,
            "budget_match": calculate_budget_score(
                user_preferences["budget"],
                poi["entry_cost"]
            ),
            "weather_suitability": calculate_weather_score(
                user_preferences["weather_condition"],
                poi["indoor"],
                poi["outdoor"]
            ),
        }

        reasons = []

        if mandatory:
            reasons.append("listed as must-visit")

        if matched:
            reasons.append("matches interests: " + ", ".join(matched))

        if category_match == 2:
            reasons.append(f"preferred category '{poi['category']}'")
        elif category_match == 1:
            reasons.append(f"related category '{poi['category']}'")

        places.append(
            {
                "poi_id": poi["poi_id"],
                "name": poi["name"],
                "score_breakdown": breakdown,
                "recommendation_score": sum(breakdown.values()),
                "reason": "Offline rule-based ranking: "
                + "; ".join(reasons)
                + ".",
                "mandatory": mandatory,
            }
        )

    places.sort(
        key=lambda item: (-item["recommendation_score"], item["poi_id"])
    )

    return {"recommended_places": places}
