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
    hill = next(r for r in first.recommended_places if r.name == "Fixture Hill Viewpoint")
    assert hill.mandatory and hill.score_breakdown.must_visit == 2


def test_canned_skips_irrelevant_places(poi_rows):
    result = canned_recommendations(make_preferences(must_visit=[]), poi_rows)
    names = {r["name"] for r in result["recommended_places"]}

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


def test_canned_handles_null_empty_and_placeholder_descriptions(poi_rows):
    from recommender.service import select
    from recommender.shortlist import has_real_description

    mutated = [
        {**poi_rows[0], "description": None},
        {**poi_rows[1], "description": ""},
        {**poi_rows[2], "description": f"{poi_rows[2]['name']} ({poi_rows[2]['category']})."},
        *poi_rows[3:],
    ]
    assert not has_real_description(mutated[0])
    assert not has_real_description(mutated[1])
    assert not has_real_description(mutated[2])

    direct = canned_recommendations(make_preferences(), mutated)
    assert direct["recommended_places"]

    selection = recommend(make_preferences(), mutated, mode="canned")
    assert selection.recommended_places

    sel = select(make_preferences(), mutated, mode="canned")
    assert sel.response.recommended_places


def test_canned_accessibility_and_category_handling(poi_rows):
    accessible = canned_recommendations(
        make_preferences(accessibility_required=True, must_visit=[], preferred_categories=["viewpoint", "museum"]),
        poi_rows,
    )
    by_name = {r["name"]: r for r in accessible["recommended_places"]}
    assert "accessibility caution applied" in by_name["Fixture Hill Viewpoint"]["reason"]


def test_service_rejects_empty_or_malformed_poi_inputs(poi_rows):
    from recommender.service import select

    with pytest.raises(ValueError, match="No candidate POIs"):
        recommend(make_preferences(), [], mode="canned")

    with pytest.raises(ValueError, match="No candidate POIs"):
        select(make_preferences(), [], mode="canned")

    bad_poi = {k: v for k, v in poi_rows[0].items() if k != "category"}
    with pytest.raises(ValueError, match="category"):
        select(make_preferences(), [bad_poi], mode="canned")

    bad_cost = {**poi_rows[0], "entry_cost": "free"}
    with pytest.raises(ValueError, match="entry_cost"):
        recommend(make_preferences(), [bad_cost], mode="canned")
