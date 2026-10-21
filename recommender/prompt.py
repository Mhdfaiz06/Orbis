
import json


def _count_rule(min_results, max_results):
    """How many places to return; relevance still wins over the count."""

    if max_results is None:
        return ""

    minimum = min_results if min_results is not None else 0

    return (
        f"- Return at most {max_results} places, best first.\n"
        f"- If at least {minimum} candidates are relevant, return at least\n"
        f"  {minimum}; the scheduler needs spare places to choose from.\n"
    )


def build_recommendation_prompt(user_preferences, pois, min_results=None, max_results=None):

    user_json = json.dumps(
        user_preferences,
        indent=2,
        ensure_ascii=False
    )

    # One compact line per POI keeps the prompt small.
    pois_json = "[\n" + ",\n".join(
        json.dumps(poi, ensure_ascii=False, separators=(",", ":"))
        for poi in pois
    ) + "\n]"

    prompt = f"""
You are the POI Recommendation Module of an
AI-powered Dynamic Smart Tourism Planner.

Your ONLY responsibility is to recommend suitable
tourist places from the candidate POI list.

You are NOT the scheduler.

USER PREFERENCES:
{user_json}

CANDIDATE POIs:
{pois_json}

TASK:
1. Analyze user interests and preferred categories.
2. Identify must-visit places.
3. Recommend only relevant POIs.
4. Preserve each POI's original ID and name.
5. Give a short, honest reason for each recommendation.
6. Set mandatory=true only for POIs explicitly listed
   in must_visit, using their original IDs or names.

SCORING RULES:

1. interest_match: integer from 0 to 3
   3 = strong match
   2 = partial match
   1 = weak relationship
   0 = no meaningful match

2. category_match: integer from 0 to 2
   2 = exact category match
   1 = related category
   0 = no category match

3. must_visit: integer
   2 = explicitly requested must-visit POI
   0 = otherwise

4. poi_relevance: integer from 0 to 1
   1 = meaningful connection to user preferences
   0 = no meaningful connection

RELEVANCE RULES:
- Do not recommend unrelated places just to fill the list.
- A must-visit POI present in the candidates must be included.
- If no suitable candidates exist and no must-visit POI
  needs to be included, return an empty list.
- Do not invent places or information.
{_count_rule(min_results, max_results)}
IMPORTANT SCORE RULES:
- Python calculates budget_match.
- Python calculates weather_suitability.
- Python calculates recommendation_score.
- Do not calculate or guess these three values.

STRICT RULES:
- Recommend only candidate POIs.
- Never change a POI ID or name.
- Do not calculate road distance or travel time.
- Do not create visit timings or itineraries.
- Do not determine route order or optimize routes.
- Return valid JSON only, without Markdown fences.

OUTPUT FORMAT:

{{
  "recommended_places": [
    {{
      "poi_id": "original_poi_id",
      "name": "original_poi_name",
      "score_breakdown": {{
        "interest_match": 3,
        "category_match": 2,
        "must_visit": 2,
        "poi_relevance": 1
      }},
      "reason": "Short explanation based on the input",
      "mandatory": true
    }}
  ]
}}

The four score components shown above are examples,
not fixed scores. Select scores based on the actual input.

Return ONLY the JSON object.
"""

    return prompt
