
import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from recommender.recommendation import get_recommendations


@pytest.fixture
def recommendation_result():
    pois = [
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
        },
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
        "destination": "Munnar",
        "budget": 5000,
        "weather_condition": "clear",
        "must_visit": ["Mattupetty Dam"]
    }

    mock_llm_result = {
        "recommended_places": [
            {
                "poi_id": "munnar_002",
                "name": "Tea Museum",
                "score_breakdown": {
                    "interest_match": 0,
                    "category_match": 0,
                    "must_visit": 0,
                    "poi_relevance": 0,
                    "budget_match": 0,
                    "weather_suitability": 0
                },
                "recommendation_score": 0,
                "reason": "No meaningful match.",
                "mandatory": False
            },
            {
                "poi_id": "munnar_001",
                "name": "Mattupetty Dam",
                "score_breakdown": {
                    "interest_match": 0,
                    "category_match": 0,
                    "must_visit": 2,
                    "poi_relevance": 0,
                    "budget_match": 0,
                    "weather_suitability": 0
                },
                "recommendation_score": 2,
                "reason": "The user explicitly requested this place.",
                "mandatory": True
            }
        ]
    }

    mock_response = SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(
                    content=json.dumps(mock_llm_result)
                )
            )
        ]
    )

    with patch(
        "recommender.recommendation.build_recommendation_prompt",
        return_value="Mock test prompt"
    ), patch(
        "recommender.recommendation._client.chat.completions.create",
        return_value=mock_response
    ):
        return get_recommendations(user_preferences, pois)


def test_irrelevant_non_mandatory_poi_is_removed(
    recommendation_result
):
    names = [
        poi["name"]
        for poi in recommendation_result["recommended_places"]
    ]

    assert "Tea Museum" not in names


def test_mandatory_poi_is_preserved(recommendation_result):
    names = [
        poi["name"]
        for poi in recommendation_result["recommended_places"]
    ]

    assert "Mattupetty Dam" in names


def test_mandatory_flag_is_correct(recommendation_result):
    dam = next(
        poi
        for poi in recommendation_result["recommended_places"]
        if poi["name"] == "Mattupetty Dam"
    )

    assert dam["mandatory"] is True


def test_final_score_is_recalculated(recommendation_result):
    dam = next(
        poi
        for poi in recommendation_result["recommended_places"]
        if poi["name"] == "Mattupetty Dam"
    )

    assert dam["recommendation_score"] == 4


def test_recommendations_are_sorted_highest_to_lowest(
    recommendation_result
):
    scores = [
        poi["recommendation_score"]
        for poi in recommendation_result["recommended_places"]
    ]

    assert scores == sorted(scores, reverse=True)


def test_string_score_is_rejected_before_total_calculation():
    pois = [
        {
            "poi_id": "munnar_001",
            "name": "Mattupetty Dam",
            "category": "nature",
            "description": "A scenic dam.",
            "latitude": 10.1056,
            "longitude": 77.1266,
            "visit_duration_minutes": 90,
            "entry_cost": 20,
            "indoor": False,
            "outdoor": True
        }
    ]

    user_preferences = {
        "destination": "Munnar",
        "budget": 5000,
        "weather_condition": "clear",
        "must_visit": ["Mattupetty Dam"]
    }

    invalid_result = {
        "recommended_places": [
            {
                "poi_id": "munnar_001",
                "name": "Mattupetty Dam",
                "score_breakdown": {
                    "interest_match": "2",
                    "category_match": 1,
                    "must_visit": 2,
                    "poi_relevance": 1,
                    "budget_match": 0,
                    "weather_suitability": 0
                },
                "recommendation_score": 6,
                "reason": "Mandatory place",
                "mandatory": True
            }
        ]
    }

    mock_response = SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(
                    content=json.dumps(invalid_result)
                )
            )
        ]
    )

    with patch(
        "recommender.recommendation.build_recommendation_prompt",
        return_value="Mock test prompt"
    ), patch(
        "recommender.recommendation._client.chat.completions.create",
        return_value=mock_response
    ):
        with pytest.raises((ValueError, TypeError)):
            get_recommendations(user_preferences, pois)

