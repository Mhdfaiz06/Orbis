
import os
import json

from dotenv import load_dotenv
from openai import OpenAI, APIError

from prompt import build_recommendation_prompt
from scoring import calculate_budget_score
from weather_scoring import calculate_weather_score

load_dotenv()

API_KEY = os.getenv("GEMINI_API_KEY")

if not API_KEY:
    raise ValueError("GEMINI_API_KEY is missing from .env")

client = OpenAI(
    api_key=API_KEY,
    base_url="https://generativelanguage.googleapis.com/v1beta/openai/"
)

MODEL = "gemini-3.5-flash-lite"


def get_recommendations(user_preferences, pois):

    prompt = build_recommendation_prompt(
        user_preferences,
        pois
    )

    # 1. Call Gemini and handle API errors.
    try:
        response = client.chat.completions.create(
            model=MODEL,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are a strict JSON-only "
                        "tourism POI recommendation system."
                    )
                },
                {
                    "role": "user",
                    "content": prompt
                }
            ],
            temperature=0.2,
            max_tokens=1000
        )

    except APIError as e:
        raise RuntimeError(
            f"Gemini API request failed: {e}"
        ) from e

    # 2. Check whether Gemini returned usable content.
    if not response.choices:
        raise ValueError("Gemini returned no response choices.")

    content = response.choices[0].message.content

    if not content or not content.strip():
        raise ValueError("LLM returned an empty response.")

    content = content.strip()

    # 3. Remove optional Markdown code fences.
    if content.startswith("```"):
        lines = content.splitlines()

        if lines and lines[0].startswith("```"):
            lines = lines[1:]

        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]

        content = "\n".join(lines).strip()

    # 4. Parse JSON safely.
    try:
        result = json.loads(content)
    except json.JSONDecodeError as e:
        raise ValueError(
            f"LLM did not return valid JSON: {e}"
        ) from e

    # 5. Check the response structure.
    if not isinstance(result, dict):
        raise ValueError("LLM response must be a JSON object.")

    recommendations = result.get("recommended_places")

    if not isinstance(recommendations, list):
        raise ValueError(
            "LLM response must contain a "
            "'recommended_places' list."
        )

    poi_lookup = {
        poi["poi_id"]: poi
        for poi in pois
    }

    user_budget = user_preferences["budget"]
    weather_condition = user_preferences["weather_condition"]
    must_visit = set(user_preferences.get("must_visit", []))

    filtered_recommendations = []

        # Gemini is responsible for only these four scores.
    llm_scores = [
        "interest_match",
        "category_match",
        "must_visit",
        "poi_relevance"
    ]

    # Python calculates these two scores.
    python_scores = [
        "budget_match",
        "weather_suitability"
    ]

    # All six scores contribute to the final score.
    required_scores = llm_scores + python_scores

    for recommendation in recommendations:

        # 6. Check each recommendation's structure.
        if not isinstance(recommendation, dict):
            raise ValueError(
                "Each recommendation must be a JSON object."
            )

        poi_id = recommendation.get("poi_id")

        if not isinstance(poi_id, str) or not poi_id:
            raise ValueError(
                "A recommendation is missing a valid poi_id."
            )

        if poi_id not in poi_lookup:
            raise ValueError(
                f"LLM returned an invalid POI: {poi_id}"
            )

        if "score_breakdown" not in recommendation:
            raise ValueError(
                f"Missing score_breakdown for {poi_id}."
            )

        breakdown = recommendation["score_breakdown"]

        if not isinstance(breakdown, dict):
            raise ValueError(
                f"Invalid score_breakdown for {poi_id}."
            )

        
        # Check that Gemini returned all four semantic scores.
        missing_scores = [
            score
            for score in llm_scores
            if score not in breakdown
        ]

        if missing_scores:
            raise ValueError(
                f"Missing LLM score components for {poi_id}: "
                + ", ".join(missing_scores)
            )

        poi = poi_lookup[poi_id]

        # Check the original POI name.
        if recommendation.get("name") != poi["name"]:
            raise ValueError(
                f"POI name mismatch for {poi_id}."
            )

        # Calculate the mandatory flag in Python.
        is_mandatory = (
            poi["name"] in must_visit
            or poi_id in must_visit
        )

        recommendation["mandatory"] = is_mandatory

        # Remove irrelevant optional POIs.
        if breakdown["poi_relevance"] == 0 and not is_mandatory:
            continue

        # Calculate budget and weather scores in Python.
        breakdown["budget_match"] = calculate_budget_score(
            user_budget,
            poi["entry_cost"]
        )

        breakdown["weather_suitability"] = calculate_weather_score(
            weather_condition,
            poi["indoor"],
            poi["outdoor"]
        )

        # Calculate the total score using all six components.
        recommendation["recommendation_score"] = sum(
            breakdown[score]
            for score in required_scores
        )

        filtered_recommendations.append(recommendation)


    
        

    # 11. Sort highest-scoring POIs first.
    filtered_recommendations.sort(
        key=lambda item: item["recommendation_score"],
        reverse=True
    )

    result["recommended_places"] = filtered_recommendations

    return result
