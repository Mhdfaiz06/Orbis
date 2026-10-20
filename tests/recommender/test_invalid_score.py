
import pytest
from recommender.validator import validate_recommendations


def test_invalid_score_component_is_rejected():
    user_preferences = {
        "must_visit": ["Tea Museum"]
    }

    pois = [
        {
            "poi_id": "munnar_002",
            "name": "Tea Museum",
            "category": "museum",
            "description": "Tea museum",
            "latitude": 10.0889,
            "longitude": 77.0595,
            "visit_duration_minutes": 90,
            "entry_cost": 200,
            "indoor": True,
            "outdoor": False
        }
    ]

    result = {
        "recommended_places": [
            {
                "poi_id": "munnar_002",
                "name": "Tea Museum",
                "score_breakdown": {
                    "interest_match": 5,
                    "category_match": 1,
                    "must_visit": 2,
                    "poi_relevance": 1,
                    "budget_match": 1,
                    "weather_suitability": 0
                },
                "recommendation_score": 10,
                "reason": "Test recommendation",
                "mandatory": True
            }
        ]
    }

    with pytest.raises(ValueError):
        validate_recommendations(
            result, pois, user_preferences
        )

    
def make_valid_score_test_data():
    """Create a valid recommendation to use in edge-case tests."""
    user_preferences = {
        "must_visit": ["Tea Museum"]
    }

    pois = [
        {
            "poi_id": "munnar_002",
            "name": "Tea Museum",
            "category": "museum",
            "description": "Tea museum",
            "latitude": 10.0889,
            "longitude": 77.0595,
            "visit_duration_minutes": 90,
            "entry_cost": 200,
            "indoor": True,
            "outdoor": False
        }
    ]

    result = {
        "recommended_places": [
            {
                "poi_id": "munnar_002",
                "name": "Tea Museum",
                "score_breakdown": {
                    "interest_match": 2,
                    "category_match": 1,
                    "must_visit": 2,
                    "poi_relevance": 1,
                    "budget_match": 1,
                    "weather_suitability": 0
                },
                "recommendation_score": 7,
                "reason": "Matches the user's preferences",
                "mandatory": True
            }
        ]
    }

    return result, pois, user_preferences


def test_negative_score_component_is_rejected():
    result, pois, preferences = make_valid_score_test_data()
    result["recommended_places"][0]["score_breakdown"][
        "interest_match"
    ] = -1

    with pytest.raises(ValueError):
        validate_recommendations(result, pois, preferences)


def test_total_score_mismatch_is_rejected():
    result, pois, preferences = make_valid_score_test_data()
    result["recommended_places"][0]["recommendation_score"] = 8

    with pytest.raises(ValueError):
        validate_recommendations(result, pois, preferences)


def test_missing_score_component_is_rejected():
    result, pois, preferences = make_valid_score_test_data()
    del result["recommended_places"][0]["score_breakdown"][
        "interest_match"
    ]

    with pytest.raises(ValueError):
        validate_recommendations(result, pois, preferences)


def test_fractional_score_component_is_rejected():
    result, pois, preferences = make_valid_score_test_data()
    result["recommended_places"][0]["score_breakdown"][
        "interest_match"
    ] = 1.5

    with pytest.raises(ValueError):
        validate_recommendations(result, pois, preferences)


def test_incorrect_must_visit_score_is_rejected():
    result, pois, preferences = make_valid_score_test_data()
    result["recommended_places"][0]["score_breakdown"][
        "must_visit"
    ] = 1
    result["recommended_places"][0]["recommendation_score"] = 6

    with pytest.raises(ValueError):
        validate_recommendations(result, pois, preferences)


def test_total_score_above_ten_is_rejected():
    result, pois, preferences = make_valid_score_test_data()
    result["recommended_places"][0]["recommendation_score"] = 11

    with pytest.raises(ValueError):
        validate_recommendations(result, pois, preferences)


def test_numeric_string_score_is_rejected():
    result, pois, preferences = make_valid_score_test_data()
    result["recommended_places"][0]["score_breakdown"][
        "interest_match"
    ] = "2"

    with pytest.raises(ValueError):
        validate_recommendations(result, pois, preferences)


def test_boolean_score_is_rejected():
    result, pois, preferences = make_valid_score_test_data()
    result["recommended_places"][0]["score_breakdown"][
        "interest_match"
    ] = True

    with pytest.raises(ValueError):
        validate_recommendations(result, pois, preferences)


