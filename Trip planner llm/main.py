
from fastapi import FastAPI, HTTPException
import json

from models import (
    UserPreferences,
    POI,
    RecommendResponse,
    SchedulerResponse
)

from recommendation import get_recommendations
from validator import validate_recommendations


app = FastAPI(
    title="Dynamic Smart Tourism Planner - LLM Module",
    description=(
        "LLM-based POI recommendation module "
        "using Gemini for recommendations and scoring."
    ),
    version="1.0.0"
)


@app.get("/")
def home():
    return {
        "message": "Tourism LLM Recommendation Module is running"
    }


@app.post(
    "/recommend",
    response_model=RecommendResponse
)
def recommend(
    user_preferences: UserPreferences,
    pois: list[POI]
):
    if not pois:
        raise HTTPException(
            status_code=400,
            detail="No candidate POIs were provided."
        )

    try:
        user_data = user_preferences.model_dump()

        poi_data = [
            poi.model_dump()
            for poi in pois
        ]

        llm_result = get_recommendations(
            user_data,
            poi_data
        )

        validated_result = validate_recommendations(
            llm_result,
            poi_data,
            user_data
        )

        return validated_result

    except RuntimeError as e:
        # Gemini API request failed.
        raise HTTPException(
            status_code=502,
            detail=str(e)
        ) from e

    except ValueError as e:
        # Invalid recommendation data or JSON.
        raise HTTPException(
            status_code=422,
            detail=str(e)
        ) from e

    except Exception as e:
        # Unexpected server-side error.
        raise HTTPException(
            status_code=500,
            detail="An unexpected internal server error occurred."
        ) from e


@app.post(
    "/recommend-demo",
    response_model=SchedulerResponse
)
def recommend_demo():
    try:
        with open(
            "data/user_preferences.json",
            "r",
            encoding="utf-8"
        ) as file:
            user_data = json.load(file)

        with open(
            "data/pois.json",
            "r",
            encoding="utf-8"
        ) as file:
            poi_data = json.load(file)

        llm_result = get_recommendations(
            user_data,
            poi_data
        )

        validated_result = validate_recommendations(
            llm_result,
            poi_data,
            user_data
        )

        # Return only the fields required by the scheduler.
        scheduler_result = {
            "recommended_places": [
                {
                    "poi_id": recommendation.poi_id,
                    "name": recommendation.name,
                    "recommendation_score":
                        recommendation.recommendation_score,
                    "reason": recommendation.reason,
                    "mandatory": recommendation.mandatory
                }
                for recommendation
                in validated_result.recommended_places
            ]
        }

        return scheduler_result

    except RuntimeError as e:
        raise HTTPException(
            status_code=502,
            detail=str(e)
        ) from e

    except ValueError as e:
        raise HTTPException(
            status_code=422,
            detail=str(e)
        ) from e

    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail="An unexpected demo server error occurred."
        ) from e
