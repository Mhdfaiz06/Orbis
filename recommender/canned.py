import re

from .gem import (  # noqa: I001
    _baseline_once,
    month_baseline_hazard,
    _lookup_signal,
    load_gem_config,
    load_signal_index,
    parse_trip_month,
    score_candidate_gem,
    summarize_place_stats,
)
from .scoring import calculate_budget_score, calculate_fit_score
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

    name = poi.get("name") or ""
    description = poi.get("description") or ""
    text_words = _words(f"{name} {description}")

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


def _validate_canned_inputs(user_preferences, pois):
    if not isinstance(user_preferences, dict):
        raise ValueError("User preferences must be a dictionary.")

    for poi in pois:
        if not isinstance(poi, dict):
            raise ValueError("Each POI must be a dictionary.")

        for field in ("poi_id", "name", "category", "entry_cost", "indoor", "outdoor"):
            if field not in poi:
                raise ValueError(f"POI is missing required field '{field}'.")

        if not isinstance(poi["poi_id"], str) or not poi["poi_id"].strip():
            raise ValueError("POI 'poi_id' must be a non-empty string.")
        if not isinstance(poi["name"], str) or not poi["name"].strip():
            raise ValueError(f"POI {poi['poi_id']!r} is missing a valid 'name'.")
        if not isinstance(poi["category"], str) or not poi["category"].strip():
            raise ValueError(f"POI {poi['poi_id']!r} is missing a valid 'category'.")


def _fact_reasons(facts):
    notes = []
    if facts.get("rating") is not None and facts.get("rating_count") is not None:
        notes.append(f"rated {facts['rating']:g} from {facts['rating_count']:,} reviews")
    elif facts.get("rating") is not None:
        notes.append(f"rated {facts['rating']:g}")
    if facts.get("learned_visits") is not None and facts["learned_visits"] > 0:
        notes.append(f"{int(round(facts['learned_visits']))} learned visits")
    if facts.get("season_note"):
        notes.append(facts["season_note"].rstrip("."))
    if facts.get("hazard") is not None and facts["hazard"] >= 0.35:
        level = facts.get("hazard_level") or "moderate"
        notes.append(f"{level} rain hazard, typical for the month")
    return notes


def canned_recommendations(
    user_preferences,
    pois,
    *,
    signal_store=None,
    place_stats=None,
    config_path=None,
    candidate_facts=None,
):
    _validate_canned_inputs(user_preferences, pois)

    cfg = load_gem_config(config_path)
    month = parse_trip_month(user_preferences)
    stats_map = summarize_place_stats(place_stats, month=month)
    signal_index = load_signal_index(signal_store) if candidate_facts is None or signal_store is not None else {}

    interest_tokens = _interest_tokens(
        user_preferences.get("interests") or []
    )

    preferred = set(
        user_preferences.get("preferred_categories") or []
    )

    must_visit = set(user_preferences.get("must_visit") or [])
    accessibility_required = bool(user_preferences.get("accessibility_required"))
    family_requested = bool(interest_tokens & _FAMILY_INTEREST_WORDS)
    no_preferences = not interest_tokens and not preferred and not must_visit

    places = []
    gem_map = {}

    for poi in pois:
        pid = poi["poi_id"]
        mandatory = (
            pid in must_visit
            or poi["name"] in must_visit
        )

        provided_facts = (candidate_facts or {}).get(pid)
        sig = None if provided_facts is not None else _lookup_signal(poi, signal_store, signal_index)
        learned = stats_map.get(poi.get("poi_key") or pid) or stats_map.get(pid)
        fact_input = {**poi, **provided_facts} if provided_facts is not None else poi
        fit = calculate_fit_score(user_preferences, poi)
        evaluated = score_candidate_gem(
            fact_input,
            fit_score=fit,
            signal_row=sig,
            learned_row=learned,
            month=month,
            config=cfg,
            baseline_hazard=_baseline_once(signal_index, month),
        )
        if evaluated["hard_hazard_blocked"] and not mandatory:
            continue
        gem_map[pid] = evaluated["gem_score"]

        interest_match, matched = _interest_score(
            poi,
            interest_tokens
        )

        category_match = _category_score(poi, preferred)

        relevant = interest_match > 0 or category_match > 0 or no_preferences

        if not relevant and not mandatory:
            continue

        poi_words = _words(f"{poi.get('name') or ''} {poi.get('description') or ''}")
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

        budget_score = (
            calculate_budget_score(user_preferences["budget"], poi["entry_cost"])
            if "budget" in user_preferences
            else 0
        )
        weather_score = (
            calculate_weather_score(
                user_preferences["weather_condition"],
                poi["indoor"],
                poi["outdoor"],
            )
            if "weather_condition" in user_preferences
            else 0
        )

        breakdown = {
            "interest_match": interest_match,
            "category_match": category_match,
            "must_visit": 2 if mandatory else 0,
            "poi_relevance": 1 if relevant else 0,
            "budget_match": budget_score,
            "weather_suitability": weather_score,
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

        reasons.extend(_fact_reasons(evaluated["facts"]))

        if not reasons:
            reasons.append("general destination highlight")

        places.append(
            {
                "poi_id": pid,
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
        key=lambda item: (
            -item["recommendation_score"],
            -gem_map.get(item["poi_id"], 0.0),
            item["poi_id"],
        )
    )

    return {"recommended_places": places}
