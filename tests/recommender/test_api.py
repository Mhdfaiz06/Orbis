import json
from fastapi.testclient import TestClient
from unittest.mock import patch

from recommender.main import DATA_DIR, app


client = TestClient(app)


def valid_user_preferences():
    return {
        "destination": "Munnar",
        "start_date": "2026-11-01",
        "number_of_days": 2,
        "budget": 5000,
        "currency": "INR",
        "daily_start_time": "09:00",
        "daily_end_time": "18:00",
        "travel_mode": "car",
        "interests": ["nature", "culture"],
        "preferred_categories": ["museum", "nature"],
        "must_visit": ["Tea Museum"],
        "group_size": 2,
        "accessibility_required": False,
        "weather_condition": "clear"
    }


def valid_poi():
    return {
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


def test_home_endpoint():
    response = client.get("/")

    assert response.status_code == 200
    assert response.json() == {
        "message": "Tourism LLM Recommendation Module is running"
    }


def test_recommend_rejects_empty_poi_list():
    response = client.post(
        "/recommend",
        json={
            "user_preferences": valid_user_preferences(),
            "pois": []
        }
    )

    assert response.status_code == 400
    assert response.json()["detail"] == (
        "No candidate POIs were provided."
    )


def test_recommend_success_with_mocked_llm():
    poi = valid_poi()

    mocked_llm_result = {
        "recommended_places": [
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
                "reason": "Matches the user's required museum visit.",
                "mandatory": True
            }
        ]
    }

    with patch(
        "recommender.main.generate",
        return_value=mocked_llm_result
    ):
        response = client.post(
            "/recommend",
            json={
                "user_preferences": valid_user_preferences(),
                "pois": [poi]
            }
        )

    assert response.status_code == 200

    body = response.json()
    assert len(body["recommended_places"]) == 1

    recommendation = body["recommended_places"][0]

    assert recommendation["poi_id"] == "munnar_002"
    assert recommendation["name"] == "Tea Museum"
    assert recommendation["mandatory"] is True
    assert recommendation["recommendation_score"] == 8



def test_recommend_demo_success_with_mocked_llm():
    with open(
        DATA_DIR / "user_preferences.json",
        "r",
        encoding="utf-8"
    ) as file:
        user_data = json.load(file)

    with open(
        DATA_DIR / "pois.json",
        "r",
        encoding="utf-8"
    ) as file:
        poi_data = json.load(file)

    mandatory_names = user_data["must_visit"]

    mocked_recommendations = []

    
    for poi in poi_data:
        if poi["name"] in mandatory_names:
            budget_score = (
                1
                if poi["entry_cost"] <= user_data["budget"] * 0.10
                else 0
            )

            weather = user_data["weather_condition"].lower()

            if weather == "rainy":
                weather_score = 1 if poi["indoor"] else 0
            elif weather == "clear":
                weather_score = 1 if poi["outdoor"] else 0
            elif weather == "cloudy":
                weather_score = 1
            elif weather == "hot":
                weather_score = 1 if poi["indoor"] else 0
            else:
                weather_score = 0

            breakdown = {
                "interest_match": 3,
                "category_match": 2,
                "must_visit": 2,
                "poi_relevance": 1,
                "budget_match": budget_score,
                "weather_suitability": weather_score
            }

            total_score = sum(breakdown.values())

            mocked_recommendations.append({
                "poi_id": poi["poi_id"],
                "name": poi["name"],
                "score_breakdown": breakdown,
                "recommendation_score": total_score,
                "reason": "Included because this place is mandatory.",
                "mandatory": True
            })

             

    mocked_llm_result = {
        "recommended_places": mocked_recommendations
    }

    with patch(
        "recommender.main.generate",
        return_value=mocked_llm_result
    ):
        response = client.post("/recommend-demo")

    assert response.status_code == 200, (
    f"Status: {response.status_code}\n"
    f"Response: {response.text}"
)

    body = response.json()

    assert len(body["recommended_places"]) == len(mandatory_names)

        # Verify that only scheduler-required fields are returned.
    expected_fields = {
        "poi_id",
        "name",
        "recommendation_score",
        "reason",
        "mandatory"
    }

    for place in body["recommended_places"]:
        assert set(place.keys()) == expected_fields

    returned_names = [
        place["name"]
        for place in body["recommended_places"]
    ]

    for name in mandatory_names:
        assert name in returned_names

    
def test_recommend_gemini_failure_returns_502():
    with patch(
        "recommender.main.generate",
        side_effect=RuntimeError("Gemini API request failed")
    ):
        response = client.post(
            "/recommend",
            json={
                "user_preferences": valid_user_preferences(),
                "pois": [valid_poi()]
            }
        )

    assert response.status_code == 502
    assert "Gemini API request failed" in response.json()["detail"]


def test_recommend_invalid_output_returns_422():
    with patch(
        "recommender.main.generate",
        side_effect=ValueError("LLM did not return valid JSON")
    ):
        response = client.post(
            "/recommend",
            json={
                "user_preferences": valid_user_preferences(),
                "pois": [valid_poi()]
            }
        )

    assert response.status_code == 422
    assert "valid JSON" in response.json()["detail"]


def test_recommend_demo_gemini_failure_returns_502():
    with patch(
        "recommender.main.generate",
        side_effect=RuntimeError("Gemini API request failed")
    ):
        response = client.post("/recommend-demo")

    assert response.status_code == 502
    assert "Gemini API request failed" in response.json()["detail"]


def test_recommend_rejects_unknown_poi_id():
    invalid_result = {
        "recommended_places": [
            {
                "poi_id": "munnar_999",
                "name": "Unknown Place",
                "score_breakdown": {
                    "interest_match": 1,
                    "category_match": 1,
                    "must_visit": 2,
                    "poi_relevance": 1,
                    "budget_match": 1,
                    "weather_suitability": 1
                },
                "recommendation_score": 7,
                "reason": "Test invalid POI",
                "mandatory": True
            }
        ]
    }

    with patch(
        "recommender.main.generate",
        return_value=invalid_result
    ):
        response = client.post(
            "/recommend",
            json={
                "user_preferences": valid_user_preferences(),
                "pois": [valid_poi()]
            }
        )

    assert response.status_code == 422
    assert "Invalid POI" in response.json()["detail"]


def test_recommend_rejects_incorrect_score_total():
    invalid_result = {
        "recommended_places": [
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
                "recommendation_score": 5,
                "reason": "Test incorrect total",
                "mandatory": True
            }
        ]
    }

    with patch(
        "recommender.main.generate",
        return_value=invalid_result
    ):
        response = client.post(
            "/recommend",
            json={
                "user_preferences": valid_user_preferences(),
                "pois": [valid_poi()]
            }
        )

    assert response.status_code == 422
    assert "Score mismatch" in response.json()["detail"]
