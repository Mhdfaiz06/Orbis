"""Located events (spec 9): placement, circles, no stacking, weather per place, slowing and closures. No network."""

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from simulator import server
from simulator.vehicle import Segment, Vehicle, metres, walk
from simulator.located import Event

from .conftest import START

EAST = [(77.0 + i * 0.01, 10.0) for i in range(31)]  # ~32.9 km due east
V50 = 50 / 3.6


def drive(world):
    world.set_vehicle(10.0, 77.0)
    world.vehicle_drive("it-1", [{"kind": "drive", "path": EAST, "to_poi_id": "far", "name": "Far"}])


def test_placement_point_vehicle_route_ahead(world, real):
    a = world.add_event("heavy_rain", {"type": "point", "lat": 10.1, "lon": 77.1}, 60)["event"]
    assert (a["lat"], a["lon"], a["radius_m"], a["where"]) == (10.1, 77.1, 8000, "point")
    drive(world)
    real.advance(600)  # 8.33 km along
    at = world.add_event("traffic_jam", {"type": "vehicle"}, 30)["event"]
    pos = world.position_for("it-1")
    assert (at["lat"], at["lon"]) == (pos["lat"], pos["lon"])
    ahead = world.add_event("road_closed", {"type": "route_ahead", "ahead_km": 2}, 30)["event"]
    assert metres((pos["lon"], pos["lat"]), (ahead["lon"], ahead["lat"])) == pytest.approx(2000, abs=5)
    with pytest.raises(ValueError):
        world.add_event("meteor", {"type": "point", "lat": 1, "lon": 1}, 10)


def test_same_kind_same_place_replaces_instead_of_stacking(world):
    a = world.add_event("heavy_rain", {"type": "point", "lat": 10.1, "lon": 77.1}, 180)
    b = world.add_event("heavy_rain", {"type": "point", "lat": 10.1, "lon": 77.1}, 180)
    assert b["replaced"] == [a["event"]["id"]] and len(world.events_dict()["events"]) == 1
    world.add_event("rain", {"type": "point", "lat": 10.1, "lon": 77.1}, 180)  # another kind: kept
    world.add_event("heavy_rain", {"type": "point", "lat": 11.0, "lon": 78.0}, 180)  # another place: kept
    assert len(world.events_dict()["events"]) == 3
    world.delete_event(b["event"]["id"])
    assert len(world.events_dict()["events"]) == 2
    world.clear_events()
    assert world.events_dict()["events"] == []


def test_weather_follows_the_circle_only(world):
    world.add_event("heavy_rain", {"type": "point", "lat": 10.1, "lon": 77.1}, 120)
    h = world.clock.now().hour
    inside = world.hourly_weather(world.clock.now().date(), 10.12, 77.1)[h]
    outside = world.hourly_weather(world.clock.now().date(), 10.5, 77.5)[h]
    assert inside["condition"] == "heavy_rain" and inside["located"] is True
    assert outside["condition"] == "clear" and outside["located"] is False
    world.add_weather(world.clock.now().date(), "00:00", "23:59", "rain")  # the old global window still works
    assert world.hourly_weather(world.clock.now().date(), 10.5, 77.5)[h]["condition"] == "rain"
    world.add_event("fog", {"type": "point", "lat": 10.5, "lon": 77.5}, 60)
    fog = world.hourly_weather(world.clock.now().date(), 10.5, 77.5)[h]
    assert fog["visibility_m"] == 200


def test_slowing_inside_a_circle_is_exact(world, real):
    drive(world)
    # a jam circle of 1.5 km centred 10 km east: the road crosses 3 km of it, at 50/2.5 = 20 km/h
    world.add_event("traffic_jam", {"type": "point", "lat": 10.0, "lon": 77.0 + 10000 / 109639.0}, 300, radius_m=1500)
    real.advance(20 * 60)
    p = world.position_for("it-1")
    # 20 min: 8.5 km at 50 (to the circle), 3 km at 20, then the rest of the time at 50 again
    expected = 11500 + (1200 - 8500 / V50 - 3000 / (V50 / 2.5)) * V50
    assert p["distance_m_along"] == pytest.approx(expected, abs=60)
    inside = world.vehicle.position(world.clock.now() - timedelta(minutes=8), world.traffic)
    assert inside["speed_kmh"] == 20.0, "50 / 2.5 inside the jam"


def test_closure_stops_at_the_edge_until_it_ends(world, real):
    drive(world)
    world.add_event("road_closed", {"type": "point", "lat": 10.0, "lon": 77.0 + 5000 / 109639.0}, 30, radius_m=500)
    real.advance(15 * 60)
    p = world.position_for("it-1")
    assert p["speed_kmh"] == 0 and p["blocked"]["kind"] == "road_closed"
    assert p["distance_m_along"] == pytest.approx(4500, abs=30), "waits at the circle edge"
    real.advance(20 * 60)  # the closure ended 5 min ago: driving again
    q = world.position_for("it-1")
    assert q["blocked"] is None and q["distance_m_along"] == pytest.approx(4500 + 5 * 60 * V50, abs=40)


def test_a_reroute_leaves_the_closure(world, real):
    drive(world)
    world.add_event("road_closed", {"type": "point", "lat": 10.0, "lon": 77.0 + 5000 / 109639.0}, 300, radius_m=500)
    real.advance(15 * 60)
    stuck = world.position_for("it-1")
    world.vehicle_reroute([{"kind": "drive", "path": [(stuck["lon"], 10.02)], "to_poi_id": "n"}])
    real.advance(60)
    p = world.position_for("it-1")
    assert p["blocked"] is None and p["lat"] > stuck["lat"]


def test_walk_matches_the_old_integration_without_events():
    seg = Segment("drive", EAST)
    end = walk(seg, START, V50, [], [])
    assert end[0] == "end" and (end[1] - START).total_seconds() == pytest.approx(seg.length / V50, abs=0.01)


@pytest.fixture
def client(world, monkeypatch):
    monkeypatch.setattr(server, "world", world)
    return TestClient(server.app)


def test_events_api(client, monkeypatch):
    monkeypatch.setattr(server, "get_pois", lambda region="munnar": {"pois": [{"poi_id": "mattu", "name": "Mattupetty", "lat": 10.1, "lon": 77.12}]})
    r = client.post("/sim/control/event", json={"kind": "heavy_rain", "where": {"type": "poi", "poi_id": "mattu"}, "duration_min": 90})
    assert r.status_code == 200 and r.json()["event"]["lat"] == 10.1
    again = client.post("/sim/control/event", json={"kind": "heavy_rain", "where": {"type": "poi", "poi_id": "mattu"}, "duration_min": 90}).json()
    assert again["replaced"] == [r.json()["event"]["id"]]
    listed = client.get("/sim/events").json()
    assert len(listed["events"]) == 1 and listed["active"] == [again["event"]["id"]]
    w = client.get("/sim/weather/hourly", params={"lat": 10.1, "lon": 77.12, "date": START.date().isoformat()}).json()
    assert w[START.hour]["condition"] == "heavy_rain"
    assert client.delete(f"/sim/control/event/{again['event']['id']}").json()["events"] == []
    assert client.post("/sim/control/event", json={"kind": "rain", "where": {"type": "vehicle"}}).status_code == 400  # no vehicle
    assert client.post("/sim/control/events/clear").json()["events"] == []
    assert "events" in client.get("/sim/state").json()
