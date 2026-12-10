from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from simulator import server


@pytest.fixture
def client(world, monkeypatch):
    monkeypatch.setattr(server, "world", world)
    return TestClient(server.app)


def _err(r, status, code):
    assert r.status_code == status, r.text
    body = r.json()
    assert set(body) == {"error"} and body["error"]["code"] == code
    assert set(body["error"]) == {"code", "message", "details"}


# -- read endpoints: exact shapes -----------------------------------------------------


def test_clock_shape(client):
    assert client.get("/sim/clock").json() == {"now": "2026-12-18T08:00:00", "speed": 1.0, "paused": False}


def test_weather_shape(client):
    rows = client.get("/sim/weather/hourly", params={"lat": 10.08, "lon": 77.06, "date": "2026-12-18"}).json()
    assert len(rows) == 24
    assert set(rows[0]) == {"at", "condition", "precipitation_mm", "precipitation_probability",
                            "temperature_c", "weather_code", "visibility_m", "located"}  # visibility, located: spec 9
    datetime.fromisoformat(rows[0]["at"])


def test_weather_needs_params(client):
    _err(client.get("/sim/weather/hourly", params={"lat": 10, "lon": 77}), 422, "invalid_request")


def test_traffic_closures_crowd_shapes(client):
    assert client.get("/sim/traffic/windows").json() == []
    client.post("/sim/control/traffic", json={"from": "2026-12-18T10:00", "to": "2026-12-18T13:00", "factor": 2.0})
    assert client.get("/sim/traffic/windows").json() == [
        {"from": "2026-12-18T10:00", "to": "2026-12-18T13:00", "factor": 2.0}]

    client.post("/sim/control/closure", json={"poi_id": "top_station", "from": "2026-12-18T10:00",
                                              "to": "2026-12-18T18:00", "reason": "landslide"})
    (c,) = client.get("/sim/closures").json()
    assert set(c) == {"id", "region", "poi_id", "from_ts", "to_ts", "reason", "source"}

    client.post("/sim/control/crowd", json={"poi_id": "echo_point", "from": "2026-12-18T11:00",
                                            "to": "2026-12-18T13:00", "level": "high"})
    (k,) = client.get("/sim/crowd").json()
    assert set(k) == {"id", "poi_id", "from", "to", "level", "source"}


def test_position_shape_and_404(client):
    _err(client.get("/sim/position", params={"itinerary_id": "it1"}), 404, "not_found")
    client.post("/sim/control/traveller", json={"itinerary_id": "it1", "style": "punctual"})
    p = client.get("/sim/position", params={"itinerary_id": "it1"}).json()
    assert {"itinerary_id", "at", "lat", "lon", "status", "poi_id", "next_poi_id", "minutes_behind",
            "style", "simulated"} <= set(p)


def test_traveller_with_own_stops(client):
    stops = [
        {"poi_id": "a", "lat": 10.0, "lon": 77.0, "arrival": "2026-12-18T08:00", "departure": "2026-12-18T09:00"},
        {"poi_id": "b", "lat": 10.1, "lon": 77.1, "arrival": "2026-12-18T09:30", "departure": "2026-12-18T10:00"},
    ]
    r = client.post("/sim/control/traveller", json={"itinerary_id": "it2", "style": "lingerer", "stops": stops})
    assert r.status_code == 200
    assert client.get("/sim/position", params={"itinerary_id": "it2"}).json()["poi_id"] == "a"


# -- control API -------------------------------------------------------------------


def test_weather_window_changes_exactly_its_rows(client):
    r = client.post("/sim/control/weather", json={"date": "2026-12-18", "from": "11:00", "to": "14:00",
                                                  "condition": "rain"})
    assert r.status_code == 200 and r.json()["weather"][0]["condition"] == "rain"
    rows = client.get("/sim/weather/hourly", params={"lat": 10, "lon": 77, "date": "2026-12-18"}).json()
    assert [r["at"][11:13] for r in rows if r["condition"] == "rain"] == ["11", "12", "13"]
    assert sum(r["condition"] == "clear" for r in rows) == 21


def test_bad_control_inputs_use_envelope(client):
    _err(client.post("/sim/control/weather", json={"date": "2026-12-18", "from": "11:00", "to": "14:00",
                                                   "condition": "snow"}), 422, "invalid_request")
    _err(client.post("/sim/control/weather", json={"date": "2026-12-18", "from": "14:00", "to": "11:00",
                                                   "condition": "rain"}), 400, "invalid_request")
    _err(client.post("/sim/control/traffic", json={"from": "2026-12-18T10:00", "to": "2026-12-18T13:00",
                                                   "factor": 5}), 422, "invalid_request")


def test_speed_60_advances_an_hour_per_real_minute(client, real):
    client.post("/sim/control/clock", json={"speed": 60})
    before = datetime.fromisoformat(client.get("/sim/clock").json()["now"])
    real.advance(60)
    after = datetime.fromisoformat(client.get("/sim/clock").json()["now"])
    assert after - before == timedelta(minutes=60)


def test_pause_and_jump(client, real):
    client.post("/sim/control/clock", json={"paused": True, "jump_minutes": 30})
    real.advance(600)
    c = client.get("/sim/clock").json()
    assert c["paused"] is True and c["now"] == "2026-12-18T08:30:00"


def test_reset_clears_all(client):
    client.post("/sim/control/weather", json={"date": "2026-12-18", "from": "11:00", "to": "14:00", "condition": "rain"})
    client.post("/sim/control/traffic", json={"from": "2026-12-18T10:00", "to": "2026-12-18T13:00", "factor": 2})
    client.post("/sim/control/traveller", json={"itinerary_id": "it1"})
    s = client.post("/sim/control/reset").json()
    assert s["weather"] == s["traffic"] == s["closures"] == s["crowd"] == s["travellers"] == []


def test_unknown_scenario_is_404_envelope(client):
    _err(client.post("/sim/control/scenario/nope"), 404, "not_found")


def test_rain_at_noon_leaves_rain_window_on_right_date(client):
    s = client.post("/sim/control/scenario/rain_at_noon", json={"itinerary_id": "it1"}).json()
    assert {"date": "2026-12-18", "from": "12:00", "to": "15:00", "condition": "rain"} in s["weather"]
    assert s["clock"]["speed"] == 60
    assert s["travellers"][0]["itinerary_id"] == "it1"


def test_scenarios_list_and_state(client):
    assert len(client.get("/sim/scenarios").json()) == 4
    s = client.get("/sim/state").json()
    assert set(s) == {"clock", "weather", "traffic", "closures", "crowd", "travellers", "vehicle", "events", "log"}  # vehicle: spec 8, events: spec 9


def test_panel_served(client):
    r = client.get("/")
    assert r.status_code == 200 and "Orbis simulator" in r.text


def test_pois_falls_back_to_demo(client, monkeypatch):
    import requests

    def down(*a, **k):
        raise requests.ConnectionError("no backend")

    monkeypatch.setattr(server.requests, "get", down)
    r = client.get("/sim/pois").json()
    assert r["source"] == "demo" and r["pois"]
    assert all(isinstance(p["lat"], float) and isinstance(p["lon"], float) for p in r["pois"])  # the panel map (spec 8)


def test_traveller_path_comes_in_through_the_api(client):
    body = {"itinerary_id": "it-road", "style": "punctual", "stops": [
        {"poi_id": "a", "lat": 10.0, "lon": 77.0, "arrival": "2026-12-19T09:00", "departure": "2026-12-19T09:00"},
        {"poi_id": "b", "lat": 10.01, "lon": 77.01, "arrival": "2026-12-19T10:00", "departure": "2026-12-19T11:00",
         "path": [[77.0, 10.0], [77.01, 10.0], [77.01, 10.01]]},
    ]}
    assert client.post("/sim/control/traveller", json=body).status_code == 200
    client.post("/sim/control/clock", json={"now": "2026-12-19T09:15:00", "paused": True})
    p = client.get("/sim/position", params={"itinerary_id": "it-road"}).json()
    assert p["on_road"] is True and abs(p["lat"] - 10.0) < 1e-6 and abs(p["heading"] - 90) < 1
