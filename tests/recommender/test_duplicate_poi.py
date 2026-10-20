
import pytest
from recommender.validator import validate_recommendations


def test_duplicate_poi_is_rejected():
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

    recommendation = {
        "poi_id": "munnar_002",
        "name": "Tea Museum",
        "score_breakdown": {
            "interest_match": 3,
            "category_match": 1,
            "must_visit": 2,
            "poi_relevance": 1,
            "budget_match": 1,
            "weather_suitability": 0
        },
        "recommendation_score": 8,
        "reason": "Required museum",
        "mandatory": True
    }

    result = {
        "recommended_places": [
            recommendation,
            recommendation.copy()
        ]
    }

    with pytest.raises(ValueError, match="Duplicate POI detected"):
        validate_recommendations(
            result, pois, user_preferences
        )

def make_duplicate_test_data():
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

    recommendation = {
        "poi_id": "munnar_002",
        "name": "Tea Museum",
        "score_breakdown": {
            "interest_match": 3,
            "category_match": 1,
            "must_visit": 2,
            "poi_relevance": 1,
            "budget_match": 1,
            "weather_suitability": 0
        },
        "recommendation_score": 8,
        "reason": "Required museum",
        "mandatory": True
    }

    return (
        {"recommended_places": [recommendation]},
        pois,
        user_preferences
    )


def test_unknown_poi_id_is_rejected():
    result, pois, preferences = make_duplicate_test_data()
    result["recommended_places"][0]["poi_id"] = "munnar_999"

    with pytest.raises(ValueError, match="Invalid POI detected"):
        validate_recommendations(result, pois, preferences)


def test_poi_name_mismatch_is_rejected():
    result, pois, preferences = make_duplicate_test_data()
    result["recommended_places"][0]["name"] = "Fake Museum"

    with pytest.raises(ValueError, match="POI name mismatch"):
        validate_recommendations(result, pois, preferences)


def test_duplicate_id_with_different_name_is_rejected():
    result, pois, preferences = make_duplicate_test_data()

    duplicate = result["recommended_places"][0].copy()
    duplicate["name"] = "Different Museum"

    result["recommended_places"].append(duplicate)

    with pytest.raises(ValueError, match="POI name mismatch|Duplicate POI detected"):
        validate_recommendations(result, pois, preferences)
