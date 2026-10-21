import json

import pytest

from recommender import recommendation as live
from recommender.canned import canned_recommendations
from recommender.service import get_mode, recommend
from recommender.validator import validate_recommendations

from .conftest import make_preferences


def test_canned_output_passes_validator_and_is_deterministic(poi_rows):
    prefs = make_preferences()

    first = recommend(prefs, poi_rows, mode="canned")
    second = recommend(prefs, poi_rows, mode="canned")

    assert first == second
    ids = [r.poi_id for r in first.recommended_places]
    assert set(ids) <= {p["poi_id"] for p in poi_rows}
    # Must-visit is present and flagged.
    hill = next(r for r in first.recommended_places if r.name == "Fixture Hill Viewpoint")
    assert hill.mandatory and hill.score_breakdown.must_visit == 2


def test_canned_skips_irrelevant_places(poi_rows):
    result = canned_recommendations(make_preferences(must_visit=[]), poi_rows)
    names = {r["name"] for r in result["recommended_places"]}

    # Shopping / leisure / religious match none of nature, tea, photography or the preferred categories.
    assert "Fixture Spice Market" not in names
    assert "Fixture Expensive Resort Park" not in names


def test_unknown_mode_is_rejected():
    with pytest.raises(ValueError, match="RECOMMENDER_MODE"):
        get_mode("magic")


def test_live_mode_rejects_invented_poi_from_faked_llm(monkeypatch, poi_rows):
    reply = {
        "recommended_places": [
            {
                "poi_id": "munnar_999",
                "name": "Invented Paradise Falls",
                "score_breakdown": {"interest_match": 3, "category_match": 2, "must_visit": 0, "poi_relevance": 1},
                "reason": "made up",
                "mandatory": False,
            }
        ]
    }
    monkeypatch.setattr(live, "call_llm", lambda prompt, stats=None: json.dumps(reply))

    with pytest.raises(ValueError, match="invalid POI: munnar_999"):
        recommend(make_preferences(must_visit=[]), poi_rows, mode="live")


def test_validator_rejects_unknown_poi_id_even_if_parser_is_bypassed(poi_rows):
    result = canned_recommendations(make_preferences(must_visit=[]), poi_rows)
    result["recommended_places"][0]["poi_id"] = "not_in_input"

    with pytest.raises(ValueError, match="Invalid POI detected: not_in_input"):
        validate_recommendations(result, poi_rows, make_preferences(must_visit=[]))


def test_live_mode_without_key_fails_loudly(monkeypatch, poi_rows):
    monkeypatch.setattr(live, "_client", None)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    with pytest.raises(RuntimeError, match="GEMINI_API_KEY is missing"):
        recommend(make_preferences(), poi_rows, mode="live")
