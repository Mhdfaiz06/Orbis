import json
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.main import create_app
from backend.app.observability import get_trace_store

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
POI_FIXTURE = FIXTURES / "pois_fixture.json"


@pytest.fixture
def poi_rows():
    return json.loads(POI_FIXTURE.read_text(encoding="utf-8"))


@pytest.fixture
def data_dir(tmp_path):
    """A data dir with the fixture as munnar_pois.json and an overrides file."""
    shutil.copy(POI_FIXTURE, tmp_path / "munnar_pois.json")
    (tmp_path / "overrides").mkdir()
    (tmp_path / "overrides" / "munnar.json").write_text(
        json.dumps(
            {
                "places": [
                    {
                        "match": ["fixture tea museum"],
                        "opening_windows": [["10:00", "17:00"]],
                        "closed_weekdays": [0],
                        "source": "estimate",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    return tmp_path


@pytest.fixture
def client(monkeypatch, data_dir):
    monkeypatch.setenv("RECOMMENDER_MODE", "canned")
    monkeypatch.setenv("WEATHER_MODE", "mock")
    monkeypatch.setenv("ORBIS_DATA_DIR", str(data_dir))
    monkeypatch.delenv("POI_DATA_FILE", raising=False)
    monkeypatch.setenv("ALNS_ITERATIONS", "30")
    get_trace_store().clear()

    with TestClient(create_app()) as test_client:
        yield test_client


def make_preferences(**overrides):
    prefs = {
        "destination": "Munnar",
        # A Tuesday, so the Monday closure override does not apply.
        "start_date": "2026-11-03",
        "number_of_days": 2,
        "budget": 5000,
        "currency": "INR",
        "daily_start_time": "09:00",
        "daily_end_time": "18:00",
        "travel_mode": "driving",
        "interests": ["nature", "tea", "photography"],
        "preferred_categories": ["nature", "viewpoint", "museum"],
        "must_visit": ["Fixture Hill Viewpoint"],
        "group_size": 2,
        "accessibility_required": False,
        "weather_condition": "clear",
    }
    prefs.update(overrides)
    return prefs


def plan(client, **overrides):
    response = client.post("/api/plan", json={"preferences": make_preferences(**overrides), "region": "munnar"})
    assert response.status_code == 200, response.text
    return response.json()
