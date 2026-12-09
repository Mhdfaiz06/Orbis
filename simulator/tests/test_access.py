"""Browser access to the simulator (decision C1): CORS for the app's origins and the optional SIM_CONTROL_TOKEN."""

from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from simulator import server

APP_ORIGIN = "http://localhost:5174"


@pytest.fixture
def client(world, monkeypatch):
    monkeypatch.setattr(server, "world", world)
    monkeypatch.delenv("SIM_CONTROL_TOKEN", raising=False)
    return TestClient(server.app)


def test_default_origins_cover_the_app_and_the_backend(monkeypatch):
    monkeypatch.delenv("SIM_CORS_ORIGINS", raising=False)
    assert server.cors_origins() == ["http://localhost:5174", "http://127.0.0.1:5174", "http://localhost:8000",
                                     "http://127.0.0.1:8000"]
    monkeypatch.setenv("SIM_CORS_ORIGINS", "https://orbis.example.org/, https://x.example.org")
    assert server.cors_origins() == ["https://orbis.example.org", "https://x.example.org"]


def test_cors_lets_the_app_read_and_send_the_key(client):
    r = client.get("/sim/state", headers={"Origin": APP_ORIGIN})
    assert r.status_code == 200 and r.headers["access-control-allow-origin"] == APP_ORIGIN

    pre = client.options("/sim/control/weather", headers={
        "Origin": APP_ORIGIN, "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "content-type,x-sim-token"})
    assert pre.status_code == 200
    assert "x-sim-token" in pre.headers["access-control-allow-headers"].lower()


def test_unknown_origin_gets_no_cors_header(client):
    r = client.get("/sim/state", headers={"Origin": "https://evil.example.org"})
    assert "access-control-allow-origin" not in r.headers


def test_without_a_token_configured_control_is_open(client):
    assert client.post("/sim/control/reset").status_code == 200


def test_with_a_token_control_needs_the_header(client, monkeypatch):
    monkeypatch.setenv("SIM_CONTROL_TOKEN", "s3cret")
    body = {"date": "2026-12-18", "from": "11:00", "to": "14:00", "condition": "rain"}

    for headers in ({}, {"X-Sim-Token": "wrong"}):
        r = client.post("/sim/control/weather", json=body, headers={"Origin": APP_ORIGIN, **headers})
        assert r.status_code == 401
        assert r.json()["error"]["code"] == "unauthorized"
        assert r.headers["access-control-allow-origin"] == APP_ORIGIN  # the browser can read the 401

    ok = client.post("/sim/control/weather", json=body, headers={"X-Sim-Token": "s3cret"})
    assert ok.status_code == 200 and ok.json()["weather"][0]["condition"] == "rain"

    # reads stay open: the backend's adapters call them without a key
    assert client.get("/sim/clock").status_code == 200
    assert client.get("/sim/state").status_code == 200
    assert client.get("/health").status_code == 200


def test_scenario_traveller_keeps_the_trip_stops(client):
    stops = [{"poi_id": "munnar_032", "name": "Devi Malai", "lat": 10.08, "lon": 77.06,
              "arrival": "2026-12-18T09:30:00", "departure": "2026-12-18T10:30:00"},
             {"poi_id": "munnar_026", "name": "Tea Gardens", "lat": 10.09, "lon": 77.07,
              "arrival": "2026-12-18T11:00:00", "departure": "2026-12-18T12:00:00"}]
    assert client.post("/sim/control/traveller", json={"itinerary_id": "trip1", "stops": stops}).status_code == 200
    assert client.post("/sim/control/scenario/rain_at_noon", json={"itinerary_id": "trip1"}).status_code == 200

    (t,) = [t for t in client.get("/sim/state").json()["travellers"] if t["itinerary_id"] == "trip1"]
    client.post("/sim/control/clock", json={"now": datetime(2026, 12, 18, 9, 45).isoformat(), "paused": True})
    pos = client.get("/sim/position", params={"itinerary_id": "trip1"}).json()
    assert t["style"] == "punctual" and pos["poi_id"] == "munnar_032" and pos["status"] == "at_stop"
