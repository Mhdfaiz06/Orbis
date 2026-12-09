"""GET /api/capabilities (docs/API_V2.md section 2)."""

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.capabilities import FEATURE_PATHS, registered_paths, router as capabilities_router

KEYS = {"mode", "sim", "live", "reminders", "push", "checkup", "nl_parse", "results", "split", "traffic_google",
        "groups", "agent"}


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
