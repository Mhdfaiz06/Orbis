from .models import RecommendResponse
from .scoring import calculate_budget_score
from .weather_scoring import calculate_weather_score

def validate_recommendations(result, pois, user_preferences):
    response = RecommendResponse.model_validate(result)

    poi_lookup = {
        poi["poi_id"]: poi
        for poi in pois
    }

    seen_ids = set()

    # Allowed maximum score for each component.
    score_limits = {
        "interest_match": 3,
        "category_match": 2,
        "must_visit": 2,
        "poi_relevance": 1,
        "budget_match": 1,
        "weather_suitability": 1,
    }

    # Support must-visit values supplied as either names or IDs.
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

        # 1. Check that the POI exists in the original input.
        if poi_id not in poi_lookup:
            raise ValueError(
                f"Invalid POI detected: {poi_id}. "
                "The LLM returned an unknown POI."
            )

        # 2. Prevent duplicate recommendations.
        if poi_id in seen_ids:
            raise ValueError(
                f"Duplicate POI detected: {poi_id}"
            )

        seen_ids.add(poi_id)
        recommended_ids.add(poi_id)

        original_poi = poi_lookup[poi_id]

        # 3. Check that the name matches the original POI.
        if recommendation.name != original_poi["name"]:
            raise ValueError(
                f"POI name mismatch for {poi_id}. "
                f"Expected '{original_poi['name']}', "
                f"got '{recommendation.name}'."
            )

        # 4. Check the mandatory flag.
        expected_mandatory = poi_id in mandatory_ids

        if recommendation.mandatory != expected_mandatory:
            raise ValueError(
                f"Mandatory flag mismatch for {poi_id}."
            )

        breakdown = recommendation.score_breakdown

        # 5. Validate every individual score component.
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
                # 5A. Verify the budget score independently.
        if "budget" in user_preferences:
            expected_budget_score = calculate_budget_score(
                user_preferences["budget"],
                original_poi["entry_cost"]
            )

            if breakdown.budget_match != expected_budget_score:
                raise ValueError(
                    f"Budget score mismatch for {poi_id}. "
                    f"Expected {expected_budget_score}, "
                    f"got {breakdown.budget_match}."
                )

        # 5B. Verify the weather score independently.
        if "weather_condition" in user_preferences:
            expected_weather_score = calculate_weather_score(
                user_preferences["weather_condition"],
                original_poi["indoor"],
                original_poi["outdoor"]
            )

            if breakdown.weather_suitability != expected_weather_score:
                raise ValueError(
                    f"Weather score mismatch for {poi_id}. "
                    f"Expected {expected_weather_score}, "
                    f"got {breakdown.weather_suitability}."
                )

        # 5C. Reject irrelevant optional POIs.
        if breakdown.poi_relevance == 0 and not expected_mandatory:
            raise ValueError(
                f"Irrelevant optional POI detected: {poi_id}."
            )
          
        

        # 6. Ensure mandatory POIs receive the mandatory score.
        expected_must_visit_score = (
            2 if expected_mandatory else 0
        )

        if breakdown.must_visit != expected_must_visit_score:
            raise ValueError(
                f"Must-visit score mismatch for {poi_id}. "
                f"Expected {expected_must_visit_score}, "
                f"got {breakdown.must_visit}."
            )

        # 7. Recalculate the total from the components.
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

    # 8. Ensure every requested must-visit POI is recommended.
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