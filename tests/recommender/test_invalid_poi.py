
import pytest
from recommender.validator import validate_recommendations


def test_invalid_poi_is_rejected():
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
                "poi_id": "invalid_999",
                "name": "Unknown Place",
                "score_breakdown": {
                    "interest_match": 1,
                    "category_match": 1,
                    "must_visit": 0,
                    "poi_relevance": 1,
                    "budget_match": 1,
                    "weather_suitability": 0
                },
                "recommendation_score": 4,
                "reason": "Test recommendation",
                "mandatory": False
            },
            {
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
        ]
    }

    with pytest.raises(ValueError, match="Invalid POI detected"):
        validate_recommendations(
            result, pois, user_preferences
        )
