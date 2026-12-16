import re

from .gem import (
    load_gem_config,
    parse_trip_month,
    score_candidate_gem,
    summarize_place_stats,
)
from .weather_scoring import calculate_weather_score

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


def calculate_budget_score(user_budget, entry_cost):
    if user_budget <= 0:
        raise ValueError("User budget must be greater than zero.")

    if entry_cost < 0:
        raise ValueError("Entry cost cannot be negative.")

    budget_limit = user_budget * 0.10

    if entry_cost <= budget_limit:
        return 1

    return 0


def calculate_fit_score(user_preferences, poi):
    """Normalized 0..1 component F combining interest, category, budget, accessibility, and weather fit."""

    from .canned import _category_score, _interest_score, _interest_tokens, _words

    tokens = _interest_tokens(user_preferences.get("interests") or [])
    preferred = set(user_preferences.get("preferred_categories") or [])
    must_visit = set(user_preferences.get("must_visit") or [])
    mandatory = poi["poi_id"] in must_visit or poi["name"] in must_visit

    interest_match, _ = _interest_score(poi, tokens)
    category_match = _category_score(poi, preferred)
    no_preferences = not tokens and not preferred and not must_visit
    relevant = interest_match > 0 or category_match > 0 or no_preferences

    if bool(user_preferences.get("accessibility_required")) and relevant:
        words = _words(f"{poi.get('name') or ''} {poi.get('description') or ''}")
        strenuous = poi.get("category") == "viewpoint" or bool(words & _ACCESS_CAUTION_WORDS)
        if strenuous:
            interest_match = max(0, interest_match - 2)
            category_match = max(0, category_match - 2)

    budget_match = (
        calculate_budget_score(user_preferences["budget"], poi["entry_cost"])
        if "budget" in user_preferences
        else 0
    )
    weather_match = (
        calculate_weather_score(
            user_preferences["weather_condition"],
            poi["indoor"],
            poi["outdoor"],
        )
        if "weather_condition" in user_preferences
        else 0
    )

    total = (
        interest_match
        + category_match
        + (2 if mandatory else 0)
        + (1 if relevant else 0)
        + budget_match
        + weather_match
    )
    max_total = 10.0 if ("budget" in user_preferences and "weather_condition" in user_preferences) else 8.0
    return round(min(1.0, max(0.0, total / max_total)), 6)


def calculate_gem_score(
    user_preferences,
    poi,
    *,
    signal_row=None,
    place_stats=None,
    config_path=None,
):
    """Score one POI using M2 Gem Score (G = w_r*R + w_p*P + w_s*S + w_f*F - w_d*D)."""

    cfg = load_gem_config(config_path)
    month = parse_trip_month(user_preferences)
    stats_map = summarize_place_stats(place_stats, month=month)
    pid = poi["poi_id"]
    learned = stats_map.get(poi.get("poi_key") or pid) or stats_map.get(pid)
    fit = calculate_fit_score(user_preferences, poi)
    return score_candidate_gem(
        poi,
        fit_score=fit,
        signal_row=signal_row,
        learned_row=learned,
        month=month,
        config=cfg,
    )
