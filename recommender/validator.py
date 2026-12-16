import re
from typing import Any, Mapping, Optional

from .models import RecommendResponse
from .scoring import calculate_budget_score
from .weather_scoring import calculate_weather_score

_FALLBACK_REASON = "Recommended based on verified candidate attributes."

_RATING_PATTERNS = (
    re.compile(r"(?:rated?|rating(?:\s+of)?)\s*[:=]?\s*(\d+(?:\.\d+)?)", re.IGNORECASE),
    re.compile(
        r"(?<![.\d])(\d+(?:\.\d+)?)\s*(?:/\s*5\b|out\s+of\s+5\b|(?:-\s*)?stars?(?:\s+rating)?\b|"
        r"(?:(?:average|avg|google|user)\s+)?rating\b|on\s+google\b|from\s+[\d,]+\s+(?:reviews?|ratings)\b)",
        re.IGNORECASE,
    ),
)
_REVIEW_COUNT_RE = re.compile(r"(?<![.\d])\b([\d,]+)\s*(?:reviews?|ratings)\b", re.IGNORECASE)
_VISITS_RE = re.compile(r"(?<![.\d])\b([\d,]+)\s*(?:orbis\s+)?(?:trips?|visits?)\b", re.IGNORECASE)
_COST_RE = re.compile(r"(?:rs\.?|inr|₹)\s*([\d,]+(?:\.\d+)?)", re.IGNORECASE)


def _to_int(text: str) -> Optional[int]:
    try:
        return int(text.replace(",", ""))
    except ValueError:
        return None


def _to_float(text: str) -> Optional[float]:
    try:
        return float(text.replace(",", ""))
    except ValueError:
        return None


def _clause_has_mismatch(clause: str, fact_data: Mapping[str, Any]) -> bool:
    actual_rating = fact_data.get("rating")
    for pattern in _RATING_PATTERNS:
        for match in pattern.finditer(clause):
            raw_num = next((g for g in match.groups() if g is not None), None)
            claimed = _to_float(raw_num) if raw_num is not None else None
            if claimed is None:
                continue
            if actual_rating is None or abs(claimed - float(actual_rating)) > 0.05:
                return True

    actual_count = fact_data.get("rating_count")
    for match in _REVIEW_COUNT_RE.finditer(clause):
        claimed_count = _to_int(match.group(1))
        if claimed_count is None:
            continue
        if actual_count is None or claimed_count != int(actual_count):
            return True

    actual_visits = fact_data.get("learned_visits")
    for match in _VISITS_RE.finditer(clause):
        claimed_visits = _to_int(match.group(1))
        if claimed_visits is None:
            continue
        if actual_visits is None or abs(claimed_visits - round(float(actual_visits))) > 1:
            return True

    actual_cost = fact_data.get("entry_cost")
    for match in _COST_RE.finditer(clause):
        claimed_cost = _to_float(match.group(1))
        if claimed_cost is None:
            continue
        if actual_cost is None or abs(claimed_cost - float(actual_cost)) > 1.0:
            return True

    return False


def sanitize_explanation_claims(
    reason: str,
    poi: Mapping[str, Any],
    facts: Optional[Mapping[str, Any]] = None,
) -> str:
    """Remove any clause quoting numbers that disagree with stored POI/signal facts."""

    text = str(reason or "").strip()
    if not text:
        return _FALLBACK_REASON

    merged: dict[str, Any] = {**poi, **(facts or {})}
    clauses = [part.strip() for part in re.split(r"(?<=[.;])\s+|\s*;\s*|,\s+", text) if part.strip()]
    kept = [clause.rstrip(",;.") for clause in clauses if not _clause_has_mismatch(clause, merged)]

    if not kept:
        return _FALLBACK_REASON
    return "; ".join(kept) + ("." if text.endswith(".") and not kept[-1].endswith(".") else "")


def validate_recommendations(result, pois, user_preferences, candidate_facts=None):
    response = RecommendResponse.model_validate(result)

    poi_lookup = {
        poi["poi_id"]: poi
        for poi in pois
    }
    facts_lookup = candidate_facts or {}

    seen_ids = set()

    score_limits = {
        "interest_match": 3,
        "category_match": 2,
        "must_visit": 2,
        "poi_relevance": 1,
        "budget_match": 1,
        "weather_suitability": 1,
    }

    must_visit = set(user_preferences.get("must_visit", []))
    mandatory_ids = {
        poi["poi_id"]
        for poi in pois
        if poi["poi_id"] in must_visit
        or poi["name"] in must_visit
    }

    recommended_ids = set()

    for recommendation in response.recommended_places:
        poi_id = recommendation.poi_id

        if poi_id not in poi_lookup:
            raise ValueError(
                f"Invalid POI detected: {poi_id}. "
                "The LLM returned an unknown POI."
            )

        if poi_id in seen_ids:
            raise ValueError(
                f"Duplicate POI detected: {poi_id}"
            )

        seen_ids.add(poi_id)
        recommended_ids.add(poi_id)

        original_poi = poi_lookup[poi_id]

        if recommendation.name != original_poi["name"]:
            raise ValueError(
                f"POI name mismatch for {poi_id}. "
                f"Expected '{original_poi['name']}', "
                f"got '{recommendation.name}'."
            )

        expected_mandatory = poi_id in mandatory_ids

        if recommendation.mandatory != expected_mandatory:
            raise ValueError(
                f"Mandatory flag mismatch for {poi_id}."
            )

        breakdown = recommendation.score_breakdown

        for component, maximum in score_limits.items():
            score = getattr(breakdown, component)

            if not isinstance(score, int) or isinstance(score, bool):
                raise ValueError(
                    f"Invalid {component} score for {poi_id}: "
                    "score must be an integer."
                )

            if not 0 <= score <= maximum:
                raise ValueError(
                    f"Invalid {component} score for {poi_id}: "
                    f"{score}. Expected 0 to {maximum}."
                )
        if "budget" in user_preferences:
            expected_budget_score = calculate_budget_score(
                user_preferences["budget"],
                original_poi["entry_cost"],
            )

            if breakdown.budget_match != expected_budget_score:
                raise ValueError(
                    f"Budget score mismatch for {poi_id}. "
                    f"Expected {expected_budget_score}, "
                    f"got {breakdown.budget_match}."
                )

        if "weather_condition" in user_preferences:
            expected_weather_score = calculate_weather_score(
                user_preferences["weather_condition"],
                original_poi["indoor"],
                original_poi["outdoor"],
            )

            if breakdown.weather_suitability != expected_weather_score:
                raise ValueError(
                    f"Weather score mismatch for {poi_id}. "
                    f"Expected {expected_weather_score}, "
                    f"got {breakdown.weather_suitability}."
                )

        if breakdown.poi_relevance == 0 and not expected_mandatory:
            raise ValueError(
                f"Irrelevant optional POI detected: {poi_id}."
            )

        expected_must_visit_score = (
            2 if expected_mandatory else 0
        )

        if breakdown.must_visit != expected_must_visit_score:
            raise ValueError(
                f"Must-visit score mismatch for {poi_id}. "
                f"Expected {expected_must_visit_score}, "
                f"got {breakdown.must_visit}."
            )

        calculated_score = sum(
            getattr(breakdown, component)
            for component in score_limits
        )

        if recommendation.recommendation_score != calculated_score:
            raise ValueError(
                f"Score mismatch for {poi_id}. "
                f"Calculated score = {calculated_score}, "
                f"but returned score = "
                f"{recommendation.recommendation_score}."
            )

        if not 0 <= recommendation.recommendation_score <= 10:
            raise ValueError(
                f"Invalid total score for {poi_id}."
            )

        recommendation.reason = sanitize_explanation_claims(
            recommendation.reason,
            original_poi,
            facts_lookup.get(poi_id),
        )

    missing_mandatory = mandatory_ids - recommended_ids

    if missing_mandatory:
        missing_names = [
            poi_lookup[poi_id]["name"]
            for poi_id in missing_mandatory
        ]

        raise ValueError(
            "Mandatory POIs missing from recommendation: "
            + ", ".join(missing_names)
        )

    return response
