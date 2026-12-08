"""Monitor tests run the real backend on the Munnar data, offline: canned ranking, mock weather, haversine routing."""

from datetime import datetime, time, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.main import create_app
from backend.app.monitor.impact import analyse
from backend.app.observability import get_trace_store
from tests.backend.test_edit_api import PREFS

ROOT = Path(__file__).resolve().parents[2]
TOKEN = "test-monitor-token"
MORNING = datetime(2026, 11, 3, 7, 0)  # trip day 1 (PREFS start_date), before the first stop


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("RECOMMENDER_MODE", "canned")
    monkeypatch.setenv("WEATHER_MODE", "mock")
    monkeypatch.setenv("ORBIS_DATA_DIR", str(ROOT / "data"))
    monkeypatch.delenv("POI_DATA_FILE", raising=False)
    monkeypatch.setenv("ALNS_ITERATIONS", "30")
    monkeypatch.setenv("MONITOR_TOKEN", TOKEN)
    monkeypatch.delenv("MONITOR_EXPLAIN", raising=False)
    monkeypatch.setenv("MONITOR_LOOKAHEAD_HOURS", "48")
    get_trace_store().clear()

    with TestClient(create_app()) as test_client:
        test_client.app.state.monitor.clock = lambda: MORNING
        yield test_client


@pytest.fixture
def monitor(client):
    return client.app.state.monitor


@pytest.fixture
def trip(client):
    response = client.post("/api/plan", json={"preferences": PREFS, "region": "munnar"})
    assert response.status_code == 200, response.text
    return response.json()["itinerary"]


def rain_over_two(monitor, itinerary_id: str):
    """A mock rain window that touches exactly two outdoor stops: ((start, end), [poi_a, poi_b]).

    Found from the real plan (not hard-coded) by trying hour windows day by day, and checked with analyse() so the
    fixture is what it claims.
    """

    stored = monitor.repository.get(itinerary_id)
    first = stored.itinerary.trip_request.start_date

    for day in sorted(stored.itinerary.daily_routes):
        day_date = first + timedelta(days=day - 1)

        for a in range(8, 19):
            for b in range(a + 1, 20):
                monitor.mock_rain = {day_date: [(time(a), time(b))]}
                snap = monitor.snapshot(stored, MORNING)
                hits = [x for x in analyse(stored.itinerary, snap, MORNING) if x.kind == "rain"]

                if len(hits) == 2:
                    start = datetime.combine(day_date, time(a))
                    return (start, datetime.combine(day_date, time(b))), [h.poi_id for h in hits]

    monitor.mock_rain = {}
    names = [[v.poi.name for v in r.visits] for r in stored.itinerary.daily_routes.values()]
    raise AssertionError(f"No rain window over exactly two outdoor stops in {names}")


def spans(client, prefix="monitor."):
    every = client.get("/api/traces", params={"limit": 1000}).json()
    rows = [s for s in every if s["stage"].startswith(prefix)]
    parent = {s["span_id"]: s["parent_id"] for s in every}

    def depth(span_id):
        d = 0
        while parent.get(span_id):
            span_id, d = parent[span_id], d + 1
        return d

    # Spans are stored when they finish, and two spans can share a started_at on a coarse (Windows) clock; on a tie
    # the enclosing span (monitor.tick) started first, so it sorts first.
    return sorted(rows, key=lambda s: (s["started_at"], depth(s["span_id"])))
