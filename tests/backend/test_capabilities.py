"""GET /api/capabilities (docs/API_V2.md section 2)."""

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app import capabilities as caps
from backend.app.capabilities import FEATURE_PATHS, registered_paths, router as capabilities_router, simulator_answers

# events and learning added in integration-v2 (docs/webapp/4_CLAUDE_CODE_PROMPT.md step 1.5, docs/API_V2.md section 2)
KEYS = {"mode", "sim", "live", "reminders", "push", "checkup", "nl_parse", "results", "split", "traffic_google",
        "groups", "agent", "events", "learning", "discover", "places", "navigation", "alerts"}

# tests/conftest.py (offline_simulator_probe) makes the simulator probe answer 'down' by default.


def test_capabilities_shape(client):
    response = client.get("/api/capabilities")

    assert response.status_code == 200
    body = response.json()
    assert body["version"] == 2
    assert set(body["features"]) == KEYS
    assert all(isinstance(v, bool) for v in body["features"].values())


def test_groups_and_agent_detected_from_routes(client):
    features = client.get("/api/capabilities").json()["features"]
    paths = registered_paths(client.app)

    assert FEATURE_PATHS["groups"] in paths and FEATURE_PATHS["agent"] in paths
    assert features["groups"] is True
    assert features["agent"] is True


def test_unregistered_features_are_off(client):
    features = client.get("/api/capabilities").json()["features"]
    paths = registered_paths(client.app)

    for name, path in FEATURE_PATHS.items():
        if path not in paths:
            assert features[name] is False, name

    # lakshmi-v1 registers /api/mode (merged on purpose, docs/webapp/1_INTEGRATION_AND_BUILD.md part B), so mode is on.
    assert features["mode"] is True


def _throwaway_app(*extra_paths):
    app = FastAPI()
    app.include_router(capabilities_router)

    for path in extra_paths:
        app.add_api_route(path, lambda: {}, methods=["GET"])

    return TestClient(app)


def test_registering_a_route_turns_its_feature_on():
    assert _throwaway_app().get("/api/capabilities").json()["features"]["mode"] is False
    assert _throwaway_app("/api/mode").get("/api/capabilities").json()["features"]["mode"] is True


def test_path_must_match_exactly():
    features = _throwaway_app("/api/itineraries/{id}/position").get("/api/capabilities").json()["features"]
    assert features["live"] is False

    features = _throwaway_app("/api/itineraries/{itinerary_id}/position").get("/api/capabilities").json()["features"]
    assert features["live"] is True


def test_traffic_google_needs_provider_and_key(monkeypatch):
    monkeypatch.delenv("GOOGLE_MAPS_API_KEY", raising=False)
    monkeypatch.setenv("TRAFFIC_PROVIDER", "google")
    assert _throwaway_app().get("/api/capabilities").json()["features"]["traffic_google"] is False

    monkeypatch.setenv("GOOGLE_MAPS_API_KEY", "test-key")
    assert _throwaway_app().get("/api/capabilities").json()["features"]["traffic_google"] is True

    monkeypatch.setenv("TRAFFIC_PROVIDER", "osrm")
    assert _throwaway_app().get("/api/capabilities").json()["features"]["traffic_google"] is False


def test_route_inside_an_included_router_is_detected():
    from fastapi import APIRouter

    sub = APIRouter()
    sub.add_api_route("/api/nl/parse", lambda: {}, methods=["POST"])
    app = FastAPI()
    app.include_router(capabilities_router)
    app.include_router(sub)

    assert TestClient(app).get("/api/capabilities").json()["features"]["nl_parse"] is True


def test_merged_server_reports_every_module_truthfully(client):
    features = client.get("/api/capabilities").json()["features"]
    for name in ("mode", "live", "reminders", "checkup", "nl_parse", "results", "split", "groups", "agent",
                 "events", "learning", "places"):
        assert features[name] is True, name
    assert features["sim"] is False  # the simulator is not answering in tests
    assert features["push"] is False  # the route exists, but no VAPID keys: push is not set up
    assert features["discover"] is False  # not on any branch yet (docs/webapp/1_INTEGRATION_AND_BUILD.md A7)


def test_push_is_on_only_when_push_is_set_up(client):
    from backend.app.push.service import PushService

    client.app.state.push = PushService("PUBLIC", "PRIVATE", "mailto:x@example.invalid", lambda **k: None)
    assert client.get("/api/capabilities").json()["features"]["push"] is True


def test_sim_is_on_only_when_the_simulator_answers(client, monkeypatch):
    monkeypatch.setattr(caps, "_http_ok", lambda url: url.endswith("/health"))
    caps._sim_cache.clear()
    assert client.get("/api/capabilities").json()["features"]["sim"] is True


def test_sim_needs_the_mode_route():
    assert caps.detect_features(set(), "http://sim.test")["sim"] is False


def test_simulator_probe_is_cached():
    calls = []
    now = [100.0]

    def probe(url):
        calls.append(url)
        return True

    assert simulator_answers("http://sim.test", probe, lambda: now[0]) is True
    assert simulator_answers("http://sim.test", probe, lambda: now[0]) is True
    assert calls == ["http://sim.test/health"]
    now[0] += caps.SIM_CHECK_TTL_S + 1
    simulator_answers("http://sim.test", probe, lambda: now[0])
    assert len(calls) == 2
    assert simulator_answers(None, probe) is False
