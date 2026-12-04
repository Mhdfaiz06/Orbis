import re

from .scoring import calculate_budget_score
from .weather_scoring import calculate_weather_score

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


_ACCESS_CAUTION_WORDS = {
    "trek",
    "trekking",
    "hiking",
    "climb",
    "hilltop",
    "mountain",
    "altitude",
    "waterfall",
    "waterfalls",
    "cave",
    "caves",
    "cliff",
    "peak",
}

_FAMILY_FRIENDLY_WORDS = {
    "garden",
    "gardens",
    "park",
    "recreational",
    "peaceful",
    "museum",
    "lake",
    "dam",
}

_FAMILY_INTEREST_WORDS = {"leisure", "family", "children", "kids"}


def canned_recommendations(user_preferences, pois):
    interest_tokens = _interest_tokens(
        user_preferences.get("interests", [])
    )

    preferred = set(
        user_preferences.get("preferred_categories", [])
    )

    must_visit = set(user_preferences.get("must_visit", []))
    accessibility_required = bool(user_preferences.get("accessibility_required"))
    family_requested = bool(interest_tokens & _FAMILY_INTEREST_WORDS)
    no_preferences = not interest_tokens and not preferred and not must_visit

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

        relevant = interest_match > 0 or category_match > 0 or no_preferences

        if not relevant and not mandatory:
            continue

        poi_words = _words(poi["name"] + " " + poi["description"])
        strenuous = poi["category"] == "viewpoint" or bool(
            poi_words & _ACCESS_CAUTION_WORDS
        )
        accessibility_penalized = False
        family_boosted = False

        if accessibility_required and strenuous and relevant:
            interest_match = max(0, interest_match - 2)
            category_match = max(0, category_match - 2)
            accessibility_penalized = True
        elif (
            family_requested
            and relevant
            and poi["category"] != "viewpoint"
            and not (poi_words & _ACCESS_CAUTION_WORDS)
            and bool(poi_words & _FAMILY_FRIENDLY_WORDS)
        ):
            boosted = min(3, interest_match + 1)
            family_boosted = boosted > interest_match
            interest_match = boosted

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

        if family_boosted:
            reasons.append("family-friendly highlight")

        if accessibility_penalized:
            reasons.append("accessibility caution applied")

        if not reasons:
            reasons.append("general destination highlight")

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
