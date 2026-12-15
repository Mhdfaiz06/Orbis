import json
from typing import Any, Mapping, Optional

CANDIDATE_FACT_FIELDS = (
    "id",
    "name",
    "category",
    "rating",
    "rating_count",
    "season_note",
    "hazard",
    "trend",
    "learned_visits",
)

_CONTRACT_CONTEXT_FIELDS = (
    "poi_id",
    "description",
    "latitude",
    "longitude",
    "visit_duration_minutes",
    "entry_cost",
    "indoor",
    "outdoor",
)


def format_candidate_facts(poi: Mapping[str, Any], facts: Optional[Mapping[str, Any]] = None) -> dict[str, Any]:
    """Assemble factual candidate data for the LLM without inventing unavailable values."""

    src_facts = facts or {}
    candidate: dict[str, Any] = {
        "id": src_facts.get("id") or poi.get("id") or poi.get("poi_id"),
        "poi_id": poi.get("poi_id") or src_facts.get("poi_id") or src_facts.get("id"),
        "name": poi.get("name"),
        "category": poi.get("category"),
        "rating": src_facts["rating"] if "rating" in src_facts else poi.get("rating"),
        "rating_count": src_facts["rating_count"] if "rating_count" in src_facts else poi.get("rating_count"),
        "season_note": src_facts["season_note"] if "season_note" in src_facts else poi.get("season_note"),
        "hazard": src_facts["hazard"] if "hazard" in src_facts else poi.get("hazard"),
        "trend": src_facts["trend"] if "trend" in src_facts else poi.get("trend"),
        "learned_visits": (
            src_facts["learned_visits"] if "learned_visits" in src_facts else poi.get("learned_visits")
        ),
    }
    for field in _CONTRACT_CONTEXT_FIELDS:
        if field in poi and field not in candidate:
            candidate[field] = poi[field]
    return candidate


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


def build_recommendation_prompt(
    user_preferences,
    pois,
    min_results=None,
    max_results=None,
    candidate_facts=None,
):
    user_json = json.dumps(
        user_preferences,
        indent=2,
        ensure_ascii=False,
    )

    facts_map = candidate_facts or {}
    payload_pois = [
        format_candidate_facts(poi, facts_map.get(poi.get("poi_id")))
        for poi in pois
    ]
    pois_json = "[\n" + ",\n".join(
        json.dumps(poi, ensure_ascii=False, separators=(",", ":"))
        for poi in payload_pois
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
3. Recommend only relevant POIs from the supplied list.
4. Preserve each POI's original ID and name.
5. Explain each recommendation using the supplied candidate facts
   (rating, rating_count, season_note, hazard, trend, learned_visits)
   when those values are non-null.
6. Set mandatory=true only for POIs explicitly listed
   in must_visit, using their original IDs or names.

FACTS AND NULL HANDLING:
- A null value means the fact is UNAVAILABLE; never treat null as 0.
- Do NOT invent POIs, ratings, review counts, trends, visit counts, or statistics.
- Quote numbers (such as rating or rating_count) ONLY when they appear in the candidate's JSON object.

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
- Select candidates ONLY from the supplied CANDIDATE POIs list.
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
      "reason": "Short explanation quoting supplied facts",
      "mandatory": true
    }}
  ]
}}

The four score components shown above are examples,
not fixed scores. Select scores based on the actual input.

Return ONLY the JSON object.
"""

    return prompt
