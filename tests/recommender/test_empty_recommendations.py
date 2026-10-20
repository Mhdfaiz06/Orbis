
import pytest
from recommender.models import RecommendResponse
from recommender.validator import validate_recommendations


def test_empty_recommendation_list_is_accepted():
    # An empty list is valid when no places are mandatory.
    result = {
        "recommended_places": []
    }

    response = RecommendResponse.model_validate(result)

    assert response.recommended_places == []


def test_missing_mandatory_poi_is_rejected():
    # Eravikulam National Park is mandatory.
    user_preferences = {
        "must_visit": ["Eravikulam National Park"]
    }

    pois = [
        {
            "poi_id": "munnar_003",
            "name": "Eravikulam National Park"
        }
    ]

    result = {
        "recommended_places": []
    }

    with pytest.raises(
        ValueError,
        match="Mandatory POIs missing"
    ):
        validate_recommendations(
            result,
            pois,
            user_preferences
        )

def test_empty_recommendations_are_accepted_when_no_pois_are_mandatory():
    result = {
        "recommended_places": []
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

    user_preferences = {
        "must_visit": []
    }

    response = validate_recommendations(
        result, pois, user_preferences
    )

    assert response.recommended_places == []


def test_empty_recommendations_are_rejected_for_mandatory_poi_id():
    result = {
        "recommended_places": []
    }

    pois = [
        {
            "poi_id": "munnar_003",
            "name": "Eravikulam National Park",
            "category": "nature",
            "description": "National park",
            "latitude": 10.2,
            "longitude": 77.0,
            "visit_duration_minutes": 120,
            "entry_cost": 0,
            "indoor": False,
            "outdoor": True
        }
    ]

    user_preferences = {
        "must_visit": ["munnar_003"]
    }

    with pytest.raises(
        ValueError,
        match="Mandatory POIs missing"
    ):
        validate_recommendations(
            result, pois, user_preferences
        )
