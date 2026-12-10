"""Spec 5 navigation: instruction text from OSRM maneuvers, steps per leg in the plan's day route, and POST /api/reroute.
No network: OSRM answers come from a fake http_get."""

import json

import pytest
import requests

from backend.app.navigation.instructions import compass, instruction, road
from backend.app.services.routing import START_ID, Point, Router
from backend.app.scheduling.models import TravelInfo

from .conftest import plan


def step(kind, modifier=None, name="", **m):
    return {"maneuver": {"type": kind, **({"modifier": modifier} if modifier else {}), **m}, "name": name}


@pytest.mark.parametrize("st, text", [
    (step("depart", name="MG Road", bearing_after=90), "Head east on MG Road"),
    (step("depart", bearing_after=350), "Head north"),
    (step("turn", "left", "Munnar Road"), "Turn left onto Munnar Road"),
    (step("turn", "sharp right"), "Turn sharp right"),
    (step("turn", "straight", "NH85"), "Go straight onto NH85"),
    (step("turn", "uturn"), "Make a U-turn"),
    (step("new name", "straight", "Top Station Road"), "Continue onto Top Station Road"),
    (step("continue", "slight left", "Bypass"), "Keep slight left onto Bypass"),
    (step("continue"), "Continue straight"),
    (step("merge", "slight right", "NH85"), "Merge right onto NH85"),
    (step("on ramp", "right"), "Take the ramp on the right"),
    (step("off ramp", "slight left", "Exit 4"), "Take the exit on the left onto Exit 4"),
    (step("fork", "slight left", "Old Road"), "Keep left at the fork onto Old Road"),
    (step("end of road", "right", "Market Road"), "At the end of the road, turn right onto Market Road"),
    (step("roundabout", "right", "Kochi Road", exit=2), "At the roundabout, take the second exit onto Kochi Road"),
    (step("rotary", exit=11), "At the roundabout, take the 11th exit"),
    (step("roundabout turn", "left"), "At the roundabout, turn left"),
    (step("exit roundabout", name="NH85"), "Exit the roundabout onto NH85"),
    (step("arrive", "left"), "Arrive at Mattupetty Dam, on the left"),
])
def test_instruction_text(st, text):
    assert instruction(st, "Mattupetty Dam") == text


def test_road_and_compass():
    assert road("Munnar Road", "SH17") == "Munnar Road (SH17)"
    assert road("", "NH85") == "NH85" and road("NH85 Bypass", "NH85") == "NH85 Bypass"
    assert [compass(b) for b in (0, 44, 80, 180, 300, 359)] == ["north", "northeast", "east", "south", "northwest", "north"]
    assert instruction(step("arrive")) == "Arrive at your stop"


def osrm_route(coords):
    """A fake OSRM /route answer: every leg is two steps (depart/turn ... arrive) along a straight line."""
    pts = [[float(x) for x in c.split(",")] for c in coords.split(";")]
    legs = []
    for a, b in zip(pts, pts[1:]):
        mid = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]
        legs.append({"steps": [
            {"maneuver": {"type": "depart", "bearing_after": 45, "location": a}, "name": "Munnar Road", "distance": 500.0,
             "duration": 60.0, "geometry": {"coordinates": [a, mid]}},
            {"maneuver": {"type": "turn", "modifier": "left", "location": mid}, "name": "Dam Road", "distance": 400.0,
             "duration": 50.0, "geometry": {"coordinates": [mid, b]}},
            {"maneuver": {"type": "arrive", "location": b}, "name": "Dam Road", "distance": 0, "duration": 0,
             "geometry": {"coordinates": [b, b]}},
        ]})
    return {"code": "Ok", "routes": [{"geometry": {"coordinates": pts}, "distance": 900.0 * len(legs),
                                      "duration": 110.0 * len(legs), "legs": legs}]}


class FakeGet:
    def __init__(self):
        self.urls = []

    def __call__(self, url, timeout=None, headers=None):
        self.urls.append(url)
        coords = url.split("/driving/")[1].split("?")[0]

        class R:
            def raise_for_status(self):
                pass

            def json(self):
                return osrm_route(coords)

        return R()


def test_day_route_has_steps_and_geometry_per_leg(tmp_path):
    get = FakeGet()
    router = Router(mode="osrm", cache_dir=tmp_path, http_get=get)
    a, b, c = Point(START_ID, 10.08, 77.05), Point("p1", 10.10, 77.12), Point("p2", 10.12, 77.24)
    matrix = {(x.id, y.id): TravelInfo(x.id, y.id, 9.0, 20) for x in (a, b, c) for y in (a, b, c) if x != y}
    route = router.day_route([a, b, c], matrix, "osrm", {"p1": "Mattupetty Dam", "p2": "Top Station"})

    assert "steps=true" in get.urls[0]
    first, second = route.legs
    assert [s["instruction"] for s in first["steps"]] == ["Head northeast on Munnar Road", "Turn left onto Dam Road", "Arrive at Mattupetty Dam"]
    assert second["steps"][-1]["instruction"] == "Arrive at Top Station"
    assert first["geometry"]["coordinates"][0] == [77.05, 10.08] and first["geometry"]["coordinates"][-1] == [77.12, 10.1]
    assert first["steps"][1]["distance_m"] == 400.0 and first["steps"][1]["location"] == [77.085, 10.09]
    assert first["minutes"] == 20  # leg times still come from the matrix


def test_a_route_cached_without_steps_still_draws_offline(tmp_path):
    router = Router(mode="osrm", cache_dir=tmp_path, http_get=lambda *a, **k: (_ for _ in ()).throw(requests.ConnectionError("offline")),
                    retries=0, sleep=lambda s: None)
    a, b = Point(START_ID, 10.08, 77.05), Point("p1", 10.10, 77.12)
    coords = f"{a.coord};{b.coord}"
    old = osrm_route(coords)
    path = router._cache_path("route", coords, "overview=full&geometries=geojson&steps=false")
    path.write_text(json.dumps({"response": old}), encoding="utf-8")
    route = router.day_route([a, b], {(a.id, b.id): TravelInfo(a.id, b.id, 9.0, 20)}, "osrm")
    assert route.source == "cache" and len(route.geometry["coordinates"]) >= 2


def test_leg_route_haversine_is_a_straight_line_with_depart_and_arrive():
    leg = Router(mode="haversine").leg_route(Point("__here__", 10.0, 77.0), Point("p", 10.01, 77.0), "Echo Point")
    assert leg["source"] == "haversine" and len(leg["geometry"]["coordinates"]) == 2
    assert [s["type"] for s in leg["steps"]] == ["depart", "arrive"]
    assert leg["steps"][0]["instruction"] == "Head north" and leg["steps"][1]["instruction"] == "Arrive at Echo Point"
    assert leg["distance_m"] > 1000  # 1.1 km straight x road factor


def test_reroute_endpoint(client):
    trip = plan(client)["itinerary"]
    stop = trip["days"][0]["visits"][1]
    body = client.post("/api/reroute", json={"itinerary_id": trip["itinerary_id"], "from": {"lat": 10.05, "lon": 77.06},
                                              "to_stop_id": stop["poi_id"]}).json()
    assert body["to_stop_id"] == stop["poi_id"] and body["name"] == stop["name"]
    assert body["steps"][-1]["instruction"] == f"Arrive at {stop['name']}"
    assert body["geometry"]["coordinates"][0] == [77.06, 10.05]

    missing = client.post("/api/reroute", json={"itinerary_id": trip["itinerary_id"], "from": {"lat": 10, "lon": 77},
                                                 "to_stop_id": "nope"})
    assert missing.status_code == 404
    unknown = client.post("/api/reroute", json={"itinerary_id": "missing", "from": {"lat": 10, "lon": 77}, "to_stop_id": "x"})
    assert unknown.status_code == 404


def test_planned_legs_keep_their_steps_through_traffic_retiming(client, monkeypatch, tmp_path):
    """The plan re-times legs for traffic; the road geometry and steps of each leg must survive that."""
    planner = client.app.state.planner
    from backend.app.services.routing import MatrixResult

    router = Router(mode="osrm", cache_dir=tmp_path, http_get=FakeGet())
    monkeypatch.setattr(router, "matrix", lambda points, mode=None: MatrixResult(router._haversine(points, mode), "osrm"))
    planner.router = router
    body = plan(client, number_of_days=1)
    day = body["itinerary"]["days"][0]
    legs = day["route"]["legs"]
    assert legs and all(leg["steps"] and leg["geometry"]["coordinates"] for leg in legs)
    assert legs[0]["steps"][-1]["instruction"] == f"Arrive at {day['visits'][0]['name']}"


def test_leg_route_avoids_a_closure_with_an_alternative(tmp_path):
    def two_routes(url, timeout=None, headers=None):
        assert "alternatives=3" in url

        class R:
            def raise_for_status(self):
                pass

            def json(self):
                def route(mid):
                    line = [[77.0, 10.0], mid, [77.02, 10.0]]
                    return {"geometry": {"coordinates": line}, "distance": 3000.0, "duration": 300.0,
                            "legs": [{"steps": [{"maneuver": {"type": "depart", "location": line[0], "bearing_after": 90},
                                                 "name": "", "distance": 3000, "duration": 300, "geometry": {"coordinates": line}}]}]}
                return {"code": "Ok", "routes": [route([77.01, 10.0]), route([77.01, 10.02])]}

        return R()

    router = Router(mode="osrm", cache_dir=tmp_path, http_get=two_routes)
    closure = {"lat": 10.0, "lon": 77.01, "radius_m": 300}
    leg = router.leg_route(Point("__here__", 10.0, 77.0), Point("p", 10.0, 77.02), "P", avoid=[closure])
    assert leg["geometry"]["coordinates"][1] == [77.01, 10.02] and leg["no_alternative"] is False
    everywhere = {"lat": 10.0, "lon": 77.01, "radius_m": 5000}
    stuck = router.leg_route(Point("__here__", 10.0, 77.0), Point("p", 10.0, 77.02), "P", avoid=[everywhere])
    assert stuck["no_alternative"] is True and "closure" in stuck["warning"]
