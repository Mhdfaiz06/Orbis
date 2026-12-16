from datetime import datetime
from types import SimpleNamespace

import pytest

from backend.app import capabilities
from backend.app.services import routing
from recommender import recommendation


def _no_live_call(**kwargs):
    raise AssertionError("A test tried to call the live Gemini API.")


@pytest.fixture(autouse=True)
def offline_llm_client(monkeypatch):
    """Install a fake client so no test can reach Gemini or need a key."""
    from recommender import service as recommender_service

    monkeypatch.delenv("RECOMMENDER_CACHE", raising=False)
    monkeypatch.delenv("RECOMMENDER_FALLBACK", raising=False)
    recommender_service.clear_cache()
    fake = SimpleNamespace(
        chat=SimpleNamespace(
            completions=SimpleNamespace(create=_no_live_call)
        )
    )
    monkeypatch.setattr(recommendation, "_client", fake)
    yield fake
    recommender_service.clear_cache()


def _no_live_routing(*args, **kwargs):
    raise AssertionError("A test tried to call the live OSRM server.")


@pytest.fixture(autouse=True)
def offline_routing(monkeypatch, tmp_path):
    """Tests route with Haversine by default, never reach OSRM and never touch .route_cache/.

    The itinerary store is pinned to memory so a developer's .env (ITINERARY_STORE=postgres) never reaches a real DB.
    """
    monkeypatch.setenv("ROUTING_MODE", "haversine")
    monkeypatch.setenv("ITINERARY_STORE", "memory")
    # No background monitor thread and no simulator unless a test asks for them (tests call MonitorLoop.step()).
    monkeypatch.setenv("MONITOR_AUTORUN", "false")
    monkeypatch.setenv("RUNTIME_MODE", "live")
    # Never a real Google Places or Wikidata call from a test, whatever the developer's .env holds (spec 11), and the
    # Places ledger lives in the test's temp folder.
    monkeypatch.setenv("GOOGLE_PLACES_API_KEY", "")
    monkeypatch.setenv("PLACES_WIKIDATA", "off")
    monkeypatch.setenv("PLACES_LEDGER_PATH", str(tmp_path / "places_ledger.sqlite3"))
    monkeypatch.setattr(routing, "ROUTE_CACHE_DIR", tmp_path / "route_cache")
    monkeypatch.setattr(routing.requests, "get", _no_live_routing)


@pytest.fixture(autouse=True)
def offline_simulator_probe(monkeypatch):
    """GET /api/capabilities probes the simulator for `sim`; tests see it as down unless a test says otherwise."""
    monkeypatch.setattr(capabilities, "_http_ok", lambda url: False)
    capabilities._sim_cache.clear()
    yield
    capabilities._sim_cache.clear()


@pytest.fixture(autouse=True)
def offline_places(monkeypatch, tmp_path):
    """Place details never reach Google, Wikidata or Gemini in tests: no keys, no Wikidata client, no LLM."""
    monkeypatch.delenv("GOOGLE_PLACES_API_KEY", raising=False)
    monkeypatch.setenv("PLACES_LLM", "off")
    monkeypatch.setenv("PLACES_WIKIDATA", "off")
    monkeypatch.setenv("PLACES_USAGE_FILE", str(tmp_path / "places_daily_usage.json"))


# Hard rule 0 (spec 5): the planner rejects past start dates and starts today's trips no earlier than now. Most tests
# plan fixed dates in Nov-Dec 2026, so apps built in tests plan "as of" 2026-10-01 06:00 unless a test sets
# `app.state.planner.clock` itself (tests/backend/test_clock_rule.py does).
PLAN_CLOCK = datetime(2026, 10, 1, 6, 0)


@pytest.fixture(autouse=True)
def pinned_plan_clock(monkeypatch):
    from backend.app import main
    from backend.app.services.planner import PlannerService

    monkeypatch.setattr(main, "bind_planner_clock", lambda planner, runtime: setattr(planner, "clock", lambda: PLAN_CLOCK))
    original = PlannerService.__init__

    def init(self, *args, **kwargs):
        original(self, *args, **kwargs)
        self.clock = lambda: PLAN_CLOCK

    monkeypatch.setattr(PlannerService, "__init__", init)
    return PLAN_CLOCK
