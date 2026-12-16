import os
import json
from typing import Optional

from dotenv import load_dotenv
from openai import OpenAI, APIError, APITimeoutError

from .prompt import build_recommendation_prompt
from .scoring import calculate_budget_score
from .weather_scoring import calculate_weather_score

load_dotenv()

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"

MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

MAX_TOKENS = int(os.getenv("RECOMMENDER_MAX_TOKENS", "8000"))

TIMEOUT_S = float(os.getenv("RECOMMENDER_TIMEOUT_S", "45"))

_client: Optional[OpenAI] = None


def get_llm_client() -> OpenAI:
    global _client

    if _client is None:
        api_key = os.getenv("GEMINI_API_KEY")

        if not api_key:
            raise RuntimeError(
                "GEMINI_API_KEY is missing. Set it in .env or use "
                "RECOMMENDER_MODE=canned."
            )

        _client = OpenAI(
            api_key=api_key,
            base_url=GEMINI_BASE_URL,
            timeout=TIMEOUT_S,
            max_retries=0
        )

    return _client


def call_llm(prompt, stats=None):
    if stats is not None:
        stats["prompt_chars"] = len(prompt)

    try:
        response = get_llm_client().chat.completions.create(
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
            max_tokens=MAX_TOKENS,
            timeout=TIMEOUT_S
        )

    except APITimeoutError as e:
        raise RuntimeError(
            f"Gemini did not answer within {TIMEOUT_S:g} s."
        ) from e

    except APIError as e:
        raise RuntimeError(
            f"Gemini API request failed: {e}"
        ) from e

    usage = getattr(response, "usage", None)

    if stats is not None and usage is not None:
        stats["prompt_tokens"] = usage.prompt_tokens
        stats["completion_tokens"] = usage.completion_tokens

    if not response.choices:
        raise ValueError("Gemini returned no response choices.")

    content = response.choices[0].message.content

    if not content or not content.strip():
        raise ValueError("LLM returned an empty response.")

    return content


def get_recommendations(
    user_preferences,
    pois,
    min_results=None,
    max_results=None,
    stats=None,
    candidate_facts=None,
):
    """Live path: ask Gemini, then apply the Python-owned scores."""

    prompt = build_recommendation_prompt(
        user_preferences,
        pois,
        min_results=min_results,
        max_results=max_results,
        candidate_facts=candidate_facts,
    )

    content = call_llm(prompt, stats)

    return parse_llm_reply(content, user_preferences, pois)


def parse_llm_reply(content, user_preferences, pois):
    content = content.strip()

    if content.startswith("```"):
        lines = content.splitlines()

        if lines and lines[0].startswith("```"):
            lines = lines[1:]

        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]

        content = "\n".join(lines).strip()

    try:
        result = json.loads(content)
    except json.JSONDecodeError as e:
        raise ValueError(
            f"LLM did not return valid JSON: {e}"
        ) from e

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

    llm_scores = [
        "interest_match",
        "category_match",
        "must_visit",
        "poi_relevance"
    ]

    python_scores = [
        "budget_match",
        "weather_suitability"
    ]

    required_scores = llm_scores + python_scores

    for recommendation in recommendations:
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

        if recommendation.get("name") != poi["name"]:
            raise ValueError(
                f"POI name mismatch for {poi_id}."
            )

        is_mandatory = (
            poi["name"] in must_visit
            or poi_id in must_visit
        )

        recommendation["mandatory"] = is_mandatory

        if breakdown["poi_relevance"] == 0 and not is_mandatory:
            continue

        breakdown["budget_match"] = calculate_budget_score(
            user_budget,
            poi["entry_cost"]
        )

        breakdown["weather_suitability"] = calculate_weather_score(
            weather_condition,
            poi["indoor"],
            poi["outdoor"]
        )

        recommendation["recommendation_score"] = sum(
            breakdown[score]
            for score in required_scores
        )

        filtered_recommendations.append(recommendation)

    filtered_recommendations.sort(
        key=lambda item: item["recommendation_score"],
        reverse=True
    )

    result["recommended_places"] = filtered_recommendations

    return result
