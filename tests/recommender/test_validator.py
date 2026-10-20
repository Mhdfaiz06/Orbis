
import pytest
from recommender.validator import validate_recommendations


def test_missing_mandatory_poi_is_rejected():
    pois = [
        {
            "poi_id": "munnar_001",
            "name": "Mattupetty Dam",
            "category": "nature",
            "description": "A scenic dam and reservoir.",
            "latitude": 10.1056,
            "longitude": 77.1266,
            "visit_duration_minutes": 90,
            "entry_cost": 20,
            "indoor": False,
            "outdoor": True
        },
        {
            "poi_id": "munnar_002",
            "name": "Tea Museum",
            "category": "museum",
            "description": "A museum about tea history.",
            "latitude": 10.0892,
            "longitude": 77.0614,
            "visit_duration_minutes": 60,
            "entry_cost": 150,
            "indoor": True,
            "outdoor": False
        }
    ]

    user_preferences = {
        "must_visit": ["Mattupetty Dam"]
    }

    # Tea Museum is recommended, but Mattupetty Dam is missing.
    bad_result = {
        "recommended_places": [
            {
                "poi_id": "munnar_002",
                "name": "Tea Museum",
                "score_breakdown": {
                    "interest_match": 1,
                    "category_match": 1,
                    "must_visit": 0,
                    "poi_relevance": 1,
                    "budget_match": 1,
                    "weather_suitability": 1
                },
                "recommendation_score": 5,
                "reason": "Matches the user's museum interest.",
                "mandatory": False
            }
        ]
    }

    with pytest.raises(
        ValueError,
        match="Mandatory POIs missing from recommendation"
    ):
        validate_recommendations(
            bad_result,
            pois,
            user_preferences
        )

def make_mandatory_test_data(must_visit):
    pois = [
        {
            "poi_id": "munnar_001",
            "name": "Mattupetty Dam",
            "category": "nature",
            "description": "A scenic dam and reservoir.",
            "latitude": 10.1056,
            "longitude": 77.1266,
            "visit_duration_minutes": 90,
            "entry_cost": 20,
            "indoor": False,
            "outdoor": True
        }
    ]

    user_preferences = {
        "must_visit": must_visit
    }

    result = {
        "recommended_places": [
            {
                "poi_id": "munnar_001",
                "name": "Mattupetty Dam",
                "score_breakdown": {
                    "interest_match": 2,
                    "category_match": 1,
                    "must_visit": 2,
                    "poi_relevance": 1,
                    "budget_match": 1,
                    "weather_suitability": 1
                },
                "recommendation_score": 8,
                "reason": "Matches the user's preferences.",
                "mandatory": True
            }
        ]
    }

    return result, pois, user_preferences


def test_mandatory_poi_by_name_is_accepted():
    result, pois, preferences = make_mandatory_test_data(
        ["Mattupetty Dam"]
    )

    validated = validate_recommendations(
        result, pois, preferences
    )

    assert len(validated.recommended_places) == 1
    assert validated.recommended_places[0].mandatory is True


def test_mandatory_poi_by_id_is_accepted():
    result, pois, preferences = make_mandatory_test_data(
        ["munnar_001"]
    )

    validated = validate_recommendations(
        result, pois, preferences
    )

    assert validated.recommended_places[0].poi_id == "munnar_001"
    assert validated.recommended_places[0].mandatory is True


def test_mandatory_poi_marked_false_is_rejected():
    result, pois, preferences = make_mandatory_test_data(
        ["Mattupetty Dam"]
    )

    result["recommended_places"][0]["mandatory"] = False

    with pytest.raises(ValueError, match="Mandatory flag mismatch"):
        validate_recommendations(result, pois, preferences)


def test_optional_poi_marked_mandatory_is_rejected():
    result, pois, preferences = make_mandatory_test_data([])

    result["recommended_places"][0]["mandatory"] = True
    result["recommended_places"][0]["score_breakdown"][
        "must_visit"
    ] = 0
    result["recommended_places"][0]["recommendation_score"] = 6

    with pytest.raises(ValueError, match="Mandatory flag mismatch"):
        validate_recommendations(result, pois, preferences)
