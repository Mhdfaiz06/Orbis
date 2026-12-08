"""Tests for ORBiS Phase II (M2): recommender/nl_preferences.py."""

import json
from datetime import date
from types import SimpleNamespace

from recommender import recommendation
from recommender.nl_preferences import (
    ParsedPreferences,
    _clean_llm,
    gemini_nl,
    parse_preferences,
)


def test_parse():
    r = parse_preferences(
        "two days in munnar with my family of four, we like tea gardens and waterfalls, budget around 8000",
        date(2026, 11, 28),
    )
    p = r.preferences
    assert p["number_of_days"] == 2
    assert p["group_size"] == 4
    assert p["budget"] == 8000
    assert "tea" in p["interests"]
    assert p["destination"] == "Munnar"
    assert r.missing == ["start_date"]

    r = parse_preferences("solo weekend trek, low budget, next saturday", date(2026, 11, 28))
    assert r.preferences["group_size"] == 1
    assert r.preferences["start_date"] == "2026-12-05"
    assert r.assumptions


def test_llm_validated():
    good = lambda t: json.dumps(
        {
            "number_of_days": 3,
            "preferred_categories": ["nature", "spaceport"],
            "travel_mode": "flying",
            "budget": -5,
        }
    )
    r = parse_preferences("x", date(2026, 11, 28), good)
    p = r.preferences
    assert r.source == "llm"
    assert p["number_of_days"] == 3
    assert p["preferred_categories"] == ["nature"]
    assert "travel_mode" not in p
    assert "budget" not in p

    bad = lambda t: "not json"
    assert parse_preferences("two days in munnar", date(2026, 11, 28), bad).source == "rules"


def test_unusual_and_malformed_inputs_never_crash():
    for weird in ("", "   ", "??!!@@##", "31 feb in munnar", None):
        res = parse_preferences(weird, date(2026, 11, 28))
        assert isinstance(res, ParsedPreferences)
        assert res.source == "rules"

    def exploding_llm(_text: str) -> str:
        raise RuntimeError("network down")

    fallback = parse_preferences("two days in munnar", date(2026, 11, 28), exploding_llm)
    assert fallback.source == "rules"
    assert fallback.preferences["number_of_days"] == 2
    assert fallback.preferences["destination"] == "Munnar"


def test_clean_llm_rejects_booleans_and_unknown_fields():
    cleaned = _clean_llm(
        json.dumps(
            {
                "number_of_days": True,
                "group_size": 99,
                "budget": True,
                "unknown_field": "ignored",
                "interests": ["Nature", 123, "Tea"],
                "accessibility_required": True,
                "travel_mode": "driving",
            }
        )
    )
    assert "number_of_days" not in cleaned
    assert "group_size" not in cleaned
    assert "budget" not in cleaned
    assert "unknown_field" not in cleaned
    assert cleaned["interests"] == ["nature", "tea"]
    assert cleaned["accessibility_required"] is True
    assert cleaned["travel_mode"] == "driving"


def test_gemini_nl_uses_existing_client(monkeypatch):
    payload = json.dumps(
        {
            "destination": "Munnar",
            "number_of_days": 2,
            "preferred_categories": ["nature", "museum"],
        }
    )
    fake_reply = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=payload))]
    )
    captured = {}

    def fake_create(**kwargs):
        captured.update(kwargs)
        return fake_reply

    monkeypatch.setattr(recommendation._client.chat.completions, "create", fake_create)

    raw = gemini_nl("two days in munnar")
    assert raw == payload
    assert "messages" in captured and captured["messages"][1]["content"] == "two days in munnar"

    parsed = parse_preferences("two days in munnar", date(2026, 11, 28), gemini_nl)
    assert parsed.source == "llm"
    assert parsed.preferences["preferred_categories"] == ["nature", "museum"]
