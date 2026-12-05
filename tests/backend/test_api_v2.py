import json
from types import SimpleNamespace

from backend.app.api import routes as api_routes

ALLOWED_PREFERENCE_FIELDS = {
    "destination",
    "start_date",
    "number_of_days",
    "budget",
    "currency",
    "daily_start_time",
    "daily_end_time",
    "travel_mode",
    "interests",
    "preferred_categories",
    "must_visit",
    "group_size",
    "accessibility_required",
    "weather_condition",
}


def test_nl_parse_section_9_sample_sentence(client):
    response = client.post(
        "/api/nl/parse",
        json={"text": "3 days in Munnar, tea and waterfalls"},
    )
    assert response.status_code == 200
    body = response.json()

    assert set(body.keys()) == {"preferences", "missing", "assumptions", "source"}
    assert body["source"] == "rules"
    assert "itinerary" not in body

    prefs = body["preferences"]
    assert set(prefs.keys()) <= ALLOWED_PREFERENCE_FIELDS
    assert prefs["destination"] == "Munnar"
    assert prefs["number_of_days"] == 3
    assert "tea" in prefs["interests"]
    assert "nature" in prefs["interests"]
    assert "start_date" in body["missing"]
    assert "budget" in body["missing"]


def test_nl_parse_does_not_invent_destination_or_start_date(client):
    response = client.post(
        "/api/nl/parse",
        json={"text": "weekend trip, low budget, tea"},
    )
    assert response.status_code == 200
    body = response.json()
    prefs = body["preferences"]

    assert "destination" not in prefs
    assert "start_date" not in prefs
    assert "destination" in body["missing"]
    assert "start_date" in body["missing"]


def test_nl_parse_rejects_empty_and_whitespace_text(client):
    for bad in ("", "   \n\t  "):
        response = client.post("/api/nl/parse", json={"text": bad})
        assert response.status_code == 422
        body = response.json()
        assert body["error"]["code"] == "validation"
        assert body["error"]["message"] == "Text must not be empty."


def test_nl_parse_truncates_text_to_600_characters(client, monkeypatch):
    seen = []

    def spy_parse(text, today, llm=None):
        seen.append(text)
        return SimpleNamespace(
            preferences={"number_of_days": 2},
            missing=["destination", "start_date", "budget", "interests"],
            assumptions=[],
            source="rules",
        )

    monkeypatch.setattr(api_routes, "parse_preferences", spy_parse)

    long_text = ("2 days " + ("x" * 700)) + " in Munnar"
    response = client.post("/api/nl/parse", json={"text": long_text})
    assert response.status_code == 200
    assert len(seen) == 1
    assert len(seen[0]) == 600
    assert "Munnar" not in seen[0]


def test_nl_parse_filters_non_contract_fields_and_supports_llm_source(client, monkeypatch):
    monkeypatch.setenv("RECOMMENDER_MODE", "live")
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(
        api_routes,
        "gemini_nl",
        lambda _text: json.dumps(
            {
                "destination": "Munnar",
                "number_of_days": 2,
                "budget": 8000,
                "interests": ["tea"],
                "extra_invented_field": "ignore",
            }
        ),
    )

    response = client.post("/api/nl/parse", json={"text": "2 days trip"})
    assert response.status_code == 200
    body = response.json()
    assert body["source"] == "llm"
    assert set(body["preferences"].keys()) <= ALLOWED_PREFERENCE_FIELDS
    assert "extra_invented_field" not in body["preferences"]


def test_results_returns_404_when_missing(client, tmp_path, monkeypatch):
    monkeypatch.setattr(api_routes, "_results_file", lambda: tmp_path / "missing.json")
    response = client.get("/api/results")

    assert response.status_code == 404
    assert response.json() == {
        "error": {
            "code": "not_found",
            "message": "No evaluation results yet.",
            "details": {},
        }
    }


def test_results_returns_unchanged_json_when_present(client, tmp_path, monkeypatch):
    payload = {
        "run_at": "2026-12-04T10:00:00Z",
        "scenarios": [
            {"id": "s1", "feasible": True, "score": 8.5, "extra_meta": {"nested": [1, 2]}}
        ],
        "summary": {"passed": 1, "total": 1},
    }
    results_file = tmp_path / "results.json"
    results_file.write_text(json.dumps(payload), encoding="utf-8")
    monkeypatch.setattr(api_routes, "_results_file", lambda: results_file)

    response = client.get("/api/results")
    assert response.status_code == 200
    assert response.json() == payload


def test_swagger_openapi_includes_both_v2_endpoints(client):
    openapi = client.get("/openapi.json")
    assert openapi.status_code == 200
    paths = openapi.json()["paths"]
    assert "post" in paths["/api/nl/parse"]
    assert "get" in paths["/api/results"]
