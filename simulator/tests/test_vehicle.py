"""The simulated vehicle (spec 8): a pure function of the simulated clock at any speed. No network."""

from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from simulator import server
from simulator.vehicle import Segment, Vehicle, covered, metres, time_to_cover

from .conftest import START

# A straight road due east from (10.0, 77.0): 0.3 deg of longitude ~ 32.9 km, points every 0.01 deg.
EAST = [(77.0 + i * 0.01, 10.0) for i in range(31)]
KMH50 = 50 / 3.6


def along_east(p: dict) -> float:
    return metres((77.0, 10.0), (p["lon"], p["lat"]))


def drive_east(world, itinerary_id="it-1", **extra):
    world.set_vehicle(10.0, 77.0, **extra)
    return world.vehicle_drive(itinerary_id, [{"kind": "drive", "path": EAST, "to_poi_id": "far", "name": "Far"}])


@pytest.mark.parametrize("speed", [1, 10, 60])
def test_distance_is_speed_times_simulated_time(world, real, speed):
    world.set_clock(speed=speed)
    drive_east(world)
    real.advance(60 * 10 / speed)  # 10 simulated minutes
    p = world.position_for("it-1")
    assert p["state"] == "driving" and p["status"] == "travelling" and p["vehicle"] is True
    expected = 50_000 / 6  # 50 km/h for 10 min = 8333 m
    assert abs(p["distance_m_along"] - expected) < 1.0
    assert abs(along_east(p) - expected) / expected < 0.005
    assert p["speed_kmh"] == 50.0 and abs(p["heading"] - 90) < 0.5


def test_parked_until_drive_then_pause_and_resume(world, real):
    world.set_vehicle(10.0, 77.0)
    real.advance(600)
    p = world.position_for("it-1")
    assert p["state"] == "parked" and p["speed_kmh"] == 0.0 and (p["lat"], p["lon"]) == (10.0, 77.0)
    drive_east(world)
    real.advance(60)
    world.set_clock(paused=True)
    a = world.position_for("it-1")
    real.advance(600)
    assert world.position_for("it-1")["lon"] == a["lon"], "paused: no movement"
    world.set_clock(paused=False)
    real.advance(60)
    assert abs(world.position_for("it-1")["distance_m_along"] - 2 * KMH50 * 60) < 1.0


def test_clock_speed_change_mid_drive_does_not_move_the_vehicle(world, real):
    drive_east(world)
    real.advance(120)
    before = world.position_for("it-1")
    world.set_clock(speed=60)
    assert world.position_for("it-1")["lon"] == before["lon"], "no teleport on 1x -> 60x"
    real.advance(1)  # 60 simulated seconds
    assert abs(world.position_for("it-1")["distance_m_along"] - (before["distance_m_along"] + KMH50 * 60)) < 1.0


def test_vehicle_speed_change_rebases(world, real):
    drive_east(world)
    real.advance(600)
    before = world.position_for("it-1")
    world.vehicle_speed(100)
    mid = world.position_for("it-1")
    assert abs(mid["distance_m_along"] - before["distance_m_along"]) < 0.5 and abs(mid["lon"] - before["lon"]) < 1e-6
    real.advance(60)
    assert abs(world.position_for("it-1")["distance_m_along"] - (before["distance_m_along"] + 100 / 3.6 * 60)) < 1.0


def test_traffic_factor_slows_exactly(world, real):
    t0 = world.clock.now()
    world.add_traffic(t0 + timedelta(minutes=5), t0 + timedelta(minutes=15), 2.0)
    drive_east(world)
    real.advance(20 * 60)
    # 5 min at 50 + 10 min at 25 + 5 min at 50 km/h
    expected = KMH50 * 300 + KMH50 / 2 * 600 + KMH50 * 300
    p = world.position_for("it-1")
    assert abs(p["distance_m_along"] - expected) < 1.0
    assert covered(t0, t0 + timedelta(minutes=20), KMH50, world.traffic) == pytest.approx(expected)
    assert time_to_cover(t0, expected, KMH50, world.traffic) == t0 + timedelta(minutes=20)


def test_dwell_at_stops_uses_simulated_time(world, real):
    world.set_clock(speed=60)
    world.set_vehicle(10.0, 77.0)
    a, b = [(77.0, 10.0), (77.05, 10.0)], [(77.05, 10.0), (77.1, 10.0)]
    leg = metres(a[0], a[1])  # ~5.48 km: 6.6 min at 50 km/h
    world.vehicle_drive("it-1", [
        {"kind": "drive", "path": a, "to_poi_id": "s1", "name": "One"},
        {"kind": "dwell", "dwell_minutes": 30, "poi_id": "s1"},
        {"kind": "drive", "path": b, "to_poi_id": "s2", "name": "Two"},
    ])
    leg_min = leg / KMH50 / 60
    real.advance((leg_min + 10) * 60 / 60)
    p = world.position_for("it-1")
    assert p["status"] == "at_stop" and p["poi_id"] == "s1" and p["next_poi_id"] == "s2" and p["speed_kmh"] == 0
    assert p["leg_index"] == 1 and abs(p["lon"] - 77.05) < 1e-6
    real.advance(25 * 60 / 60)  # 35 min after arriving: 5 min into the second leg
    p = world.position_for("it-1")
    assert p["status"] == "travelling" and p["next_poi_id"] == "s2" and p["leg_index"] == 1
    assert abs(p["distance_m_leg"] - KMH50 * 300) < KMH50  # the clock counts whole seconds: one second of driving


def test_reroute_rebases_without_a_jump(world, real):
    drive_east(world)
    real.advance(300)
    before = world.position_for("it-1")
    north = [(before["lon"], 10.05)]
    world.vehicle_reroute([{"kind": "drive", "path": north, "to_poi_id": "n", "name": "North"}])
    after = world.position_for("it-1")
    assert (after["lat"], after["lon"]) == (before["lat"], before["lon"]), "no jump"
    assert after["distance_m_along"] == pytest.approx(before["distance_m_along"], abs=0.5), "distance keeps growing"
    real.advance(60)
    p = world.position_for("it-1")
    assert abs(p["heading"] - 0) < 0.5 and p["lat"] > before["lat"] and p["next_poi_id"] == "n"


def test_heading_follows_the_road():
    v = Vehicle(10.0, 77.0)
    t0 = START
    v.drive([Segment("drive", [(77.0, 10.0), (77.01, 10.0), (77.01, 10.01)], poi_id="x")], t0, [])
    leg1 = metres((77.0, 10.0), (77.01, 10.0))
    east = v.position(t0 + timedelta(seconds=leg1 / KMH50 / 2))
    north = v.position(t0 + timedelta(seconds=leg1 / KMH50 * 1.5))
    assert abs(east["heading"] - 90) < 0.5 and abs(north["heading"]) < 0.5
    assert abs(east["lat"] - 10.0) < 1e-9, "on the road, not cutting the corner"


def test_large_clock_jump_lands_at_the_right_place(world):
    drive_east(world)
    world.set_clock(jump_minutes=15)
    p = world.position_for("it-1")
    assert abs(p["distance_m_along"] - KMH50 * 900) < 1.0
    world.set_clock(jump_minutes=60 * 5)
    done = world.position_for("it-1")
    assert done["state"] == "finished" and abs(done["lon"] - 77.3) < 1e-6


def test_park_keeps_the_place_and_the_old_traveller_still_works(world, real):
    world.start_traveller("old", "punctual")  # timetable traveller, as before
    drive_east(world)
    real.advance(300)
    p = world.vehicle_park()["position"]
    real.advance(600)
    still = world.position_for("it-1")
    assert still["state"] == "parked" and (still["lat"], still["lon"]) == (p["lat"], p["lon"])
    assert world.position_for("old")["simulated"] is True and "vehicle" not in world.position_for("old")
    with pytest.raises(ValueError):
        world.vehicle_reroute([{"kind": "drive", "path": EAST}])


def test_bad_inputs():
    with pytest.raises(ValueError):
        Vehicle(10, 77, speed_kmh=5)
    with pytest.raises(ValueError):
        Segment.from_dict({"kind": "drive", "path": []})
    v = Vehicle(10, 77)
    v.drive([Segment("drive", EAST)], START, [])
    with pytest.raises(ValueError):
        v.move_to(10.1, 77.1)  # driving: park first


@pytest.fixture
def client(world, monkeypatch):
    monkeypatch.setattr(server, "world", world)
    return TestClient(server.app)


def test_vehicle_api(client, real):
    none = client.get("/sim/vehicle")
    assert none.status_code == 200 and none.json() is None
    v = client.post("/sim/control/vehicle", json={"lat": 10.0, "lon": 77.0, "speed_kmh": 60}).json()
    assert v["state"] == "parked" and v["speed_kmh"] == 60
    # an unassigned parked vehicle answers /sim/position for any trip (the app's "current location")
    assert client.get("/sim/position", params={"itinerary_id": "it-x"}).json()["state"] == "parked"
    r = client.post("/sim/control/vehicle/drive", json={"itinerary_id": "it-x", "segments": [
        {"kind": "drive", "path": [list(p) for p in EAST], "to_poi_id": "far", "name": "Far"},
        {"kind": "dwell", "dwell_minutes": 20, "poi_id": "far"}]})
    assert r.status_code == 200 and r.json()["state"] == "driving"
    real.advance(60)
    p = client.get("/sim/position", params={"itinerary_id": "it-x"}).json()
    assert p["status"] == "travelling" and abs(p["distance_m_along"] - 1000) < 1.0  # 60 km/h for a minute
    assert client.post("/sim/control/vehicle/speed", json={"speed_kmh": 200}).status_code == 422
    assert client.post("/sim/control/vehicle/speed", json={"speed_kmh": 100}).json()["speed_kmh"] == 100
    assert client.post("/sim/control/vehicle", json={"lat": 10.1, "lon": 77.1}).status_code == 400  # driving
    assert client.post("/sim/control/vehicle/reroute", json={"segments": [{"kind": "drive", "path": [[77.02, 10.02]]}]}).status_code == 200
    assert client.post("/sim/control/vehicle/park").json()["state"] == "parked"
    state = client.get("/sim/state").json()
    assert state["vehicle"]["state"] == "parked"
    assert client.post("/sim/control/reset").json()["vehicle"] is None


# spec 9: arrival, Next and the "At each stop" modes

def _two_stops(world, wait):
    world.set_vehicle(10.0, 77.0)
    return world.vehicle_drive("it-1", [
        {"kind": "drive", "path": [(77.0, 10.0), (77.05, 10.0)], "to_poi_id": "s1", "name": "One"},
        {"kind": "dwell", "dwell_minutes": 30, "poi_id": "s1", "name": "One", "wait": wait},
        {"kind": "drive", "path": [(77.05, 10.0), (77.1, 10.0)], "to_poi_id": "s2", "name": "Two"},
    ])


@pytest.mark.parametrize("speed", [1, 10, 60])
def test_leave_now_drives_on_from_the_stop_without_a_jump(world, real, speed):
    world.set_clock(speed=speed)
    _two_stops(world, wait=True)
    real.advance(10 * 60 / speed)  # 10 simulated minutes: at the stop
    at = world.position_for("it-1")
    assert at["state"] == "dwelling" and at["next_poi_id"] == "s2" and at["next_name"] == "Two"
    assert at["waits_for_next"] is True and at["dwell_left_min"] > 0 and at["leaves_at"]
    world.vehicle_leave()
    now = world.position_for("it-1")
    assert now["state"] == "driving" and (now["lat"], now["lon"]) == (at["lat"], at["lon"]), "no jump"
    real.advance(60 / speed)
    assert world.position_for("it-1")["distance_m_leg"] == pytest.approx(50 / 3.6 * 60, abs=50 / 3.6)


def test_ask_me_never_leaves_by_itself_and_plan_mode_does(world, real):
    _two_stops(world, wait=True)
    world.set_clock(jump_minutes=60 * 5)
    p = world.position_for("it-1")
    assert p["state"] == "dwelling" and p["dwell_left_min"] == 0, "waits past the planned leave time"
    world.reset()
    _two_stops(world, wait=False)
    world.set_clock(jump_minutes=60)
    assert world.position_for("it-1")["state"] in ("driving", "finished")


def test_stay_longer_extends_the_visit(world, real):
    _two_stops(world, wait=False)
    real.advance(10 * 60)
    before = world.position_for("it-1")
    world.vehicle_dwell(15)
    after = world.position_for("it-1")
    assert after["dwell_left_min"] == pytest.approx(before["dwell_left_min"] + 15, abs=0.05)
    with pytest.raises(ValueError):
        world.vehicle_dwell(0)


def test_leave_and_dwell_api(client, real):
    client.post("/sim/control/vehicle", json={"lat": 10.0, "lon": 77.0})
    assert client.post("/sim/control/vehicle/leave").status_code == 400  # parked: not at a stop
    client.post("/sim/control/vehicle/drive", json={"itinerary_id": "it-x", "segments": [
        {"kind": "drive", "path": [[77.0, 10.0], [77.001, 10.0]], "to_poi_id": "a", "name": "A"},
        {"kind": "dwell", "dwell_minutes": 20, "poi_id": "a", "wait": True},
        {"kind": "drive", "path": [[77.001, 10.0], [77.05, 10.0]], "to_poi_id": "b", "name": "B"}]})
    real.advance(60)
    assert client.get("/sim/vehicle").json()["state"] == "dwelling"
    assert client.post("/sim/control/vehicle/dwell", json={"extra_minutes": 15}).status_code == 200
    assert client.post("/sim/control/vehicle/dwell", json={"extra_minutes": 0}).status_code == 422
    assert client.post("/sim/control/vehicle/leave").json()["state"] == "driving"
