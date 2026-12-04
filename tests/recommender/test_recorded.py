import copy
import json
from pathlib import Path

import pytest

from recommender import recorded, service

DATA = Path(__file__).resolve().parents[2] / "recommender" / "data"
BASE_PREFS = json.loads((DATA / "user_preferences.json").read_text(encoding="utf-8"))
SAMPLE_POIS = json.loads((DATA / "pois.json").read_text(encoding="utf-8"))

PREFS = {"destination": "Munnar", "number_of_days": 2}
POIS = [{"poi_id": "a"}, {"poi_id": "b"}]
REPLY = {"recommended_places": [{"poi_id": "a"}]}


def test_record_then_replay(tmp_path, monkeypatch):
    monkeypatch.setenv("RECOMMENDER_RECORD_DIR", str(tmp_path))
    monkeypatch.delenv("RECOMMENDER_REPLAY", raising=False)
    assert recorded.replay(PREFS, POIS) is None  # replay is off unless asked for
    recorded.record(PREFS, POIS, REPLY)
    assert recorded.replay(PREFS, POIS) is None
    monkeypatch.setenv("RECOMMENDER_REPLAY", "1")
    assert recorded.replay(PREFS, POIS) == REPLY
    assert recorded.replay({**PREFS, "number_of_days": 3}, POIS) is None  # a different request is never replayed
    assert recorded.replay(PREFS, POIS[:1]) is None


def test_off_by_default(monkeypatch):
    monkeypatch.delenv("RECOMMENDER_RECORD_DIR", raising=False)
    recorded.record(PREFS, POIS, REPLY)  # no folder set: does nothing, no error
    assert recorded.replay(PREFS, POIS) is None


def test_live_recommend_records_then_replays_through_validator(tmp_path, monkeypatch):
    prefs = copy.deepcopy(BASE_PREFS)
    pois = copy.deepcopy(SAMPLE_POIS)
    tea_museum = next(p for p in pois if p["name"] == "Tea Museum")

    live_reply = {
        "recommended_places": [
            {
                "poi_id": tea_museum["poi_id"],
                "name": tea_museum["name"],
                "score_breakdown": {
                    "interest_match": 2,
                    "category_match": 0,
                    "must_visit": 2,
                    "poi_relevance": 1,
                    "budget_match": 0,
                    "weather_suitability": 0,
                },
                "recommendation_score": 5,
                "reason": "Must-visit Tea Museum.",
                "mandatory": True,
            }
        ]
    }

    calls = []

    def fake_get_recommendations(user_preferences, candidate_pois, **_kwargs):
        calls.append(1)
        return live_reply

    monkeypatch.setenv("RECOMMENDER_RECORD_DIR", str(tmp_path))
    monkeypatch.delenv("RECOMMENDER_REPLAY", raising=False)
    monkeypatch.setattr(service, "get_recommendations", fake_get_recommendations)

    first = service.recommend(prefs, pois, mode="live")
    assert len(calls) == 1
    assert [r.poi_id for r in first.recommended_places] == [tea_museum["poi_id"]]

    def fail_if_called(*_args, **_kwargs):
        raise AssertionError("get_recommendations should not be called during replay")

    monkeypatch.setenv("RECOMMENDER_REPLAY", "1")
    monkeypatch.setattr(service, "get_recommendations", fail_if_called)

    replayed = service.recommend(prefs, pois, mode="live")
    assert [r.poi_id for r in replayed.recommended_places] == [tea_museum["poi_id"]]


def test_replayed_invalid_payload_is_still_rejected_by_validator(tmp_path, monkeypatch):
    prefs = copy.deepcopy(BASE_PREFS)
    pois = copy.deepcopy(SAMPLE_POIS)
    bad_reply = {
        "recommended_places": [
            {
                "poi_id": "munnar_999",
                "name": "Invented Place",
                "score_breakdown": {
                    "interest_match": 3,
                    "category_match": 2,
                    "must_visit": 0,
                    "poi_relevance": 1,
                    "budget_match": 1,
                    "weather_suitability": 1,
                },
                "recommendation_score": 8,
                "reason": "Invented.",
                "mandatory": False,
            }
        ]
    }

    monkeypatch.setenv("RECOMMENDER_RECORD_DIR", str(tmp_path))
    monkeypatch.setenv("RECOMMENDER_REPLAY", "1")
    recorded.record(prefs, pois, bad_reply)

    with pytest.raises(ValueError, match="Invalid POI detected"):
        service.recommend(prefs, pois, mode="live")
