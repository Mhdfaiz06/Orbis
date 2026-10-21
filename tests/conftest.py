from types import SimpleNamespace

import pytest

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
    """Tests route with Haversine by default, never reach OSRM and never touch .route_cache/."""
    monkeypatch.setenv("ROUTING_MODE", "haversine")
    monkeypatch.setattr(routing, "ROUTE_CACHE_DIR", tmp_path / "route_cache")
    monkeypatch.setattr(routing.requests, "get", _no_live_routing)
