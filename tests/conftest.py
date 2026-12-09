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
    fake = SimpleNamespace(
        chat=SimpleNamespace(
            completions=SimpleNamespace(create=_no_live_call)
        )
    )
    monkeypatch.setattr(recommendation, "_client", fake)
    return fake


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
def offline_places(monkeypatch):
    """Place details never reach Google, Wikidata or Gemini in tests: no keys, no Wikidata client, no LLM."""
    monkeypatch.delenv("GOOGLE_PLACES_API_KEY", raising=False)
    monkeypatch.setenv("PLACES_LLM", "off")
    monkeypatch.setenv("PLACES_WIKIDATA", "off")
