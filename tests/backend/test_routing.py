import json
import math
from datetime import datetime
from urllib.parse import parse_qs, urlsplit

import pytest
import requests

from backend.app.scheduling.travel import haversine_distance
from backend.app.services.routing import START_ID, Point, Router

from .conftest import make_preferences, plan


class FakeOSRM:
    """Answers /table and /route like OSRM: road = straight line x1.3 at 36 km/h."""

    def __init__(self, fail=0):
        self.calls = []
        self.fail = fail

    @staticmethod
    def _leg(a, b):
        km = haversine_distance(a[1], a[0], b[1], b[0]) * 1.3
        return km * 100.0, km * 1000.0  # seconds (36 km/h), metres

    def __call__(self, url, timeout=None, headers=None):
        self.calls.append((url, timeout))

        if self.fail:
            self.fail -= 1
            raise requests.Timeout("simulated timeout")

        parsed = urlsplit(url)
        service = parsed.path.split("/")[1]
        coords = [tuple(map(float, c.split(","))) for c in parsed.path.split("/")[-1].split(";")]
        query = parse_qs(parsed.query)

        if service == "table":
            src = [int(i) for i in query["sources"][0].split(";")] if "sources" in query else range(len(coords))
            dst = [int(i) for i in query["destinations"][0].split(";")] if "destinations" in query else range(len(coords))
            legs = [[self._leg(coords[i], coords[j]) for j in dst] for i in src]
            body = {
                "code": "Ok",
                "durations": [[d for d, _ in row] for row in legs],
                "distances": [[m for _, m in row] for row in legs],
            }
        else:
            body = {"code": "Ok", "routes": [{"geometry": {"type": "LineString", "coordinates": [list(c) for c in coords]}}]}

        return FakeResponse(body)


class FakeResponse:
    def __init__(self, body):
        self.body = body

    def raise_for_status(self):
        pass

    def json(self):
        return self.body


POINTS = [
    Point(START_ID, 10.0889, 77.0595),
    Point("a", 10.10, 77.08),
    Point("b", 10.07, 77.04),
    Point("c", 10.12, 77.12),
    Point("d", 10.05, 77.07),
    Point("e", 10.09, 77.10),
]


def router(tmp_path, fake, **kw):
    return Router(mode="osrm", http_get=fake, cache_dir=tmp_path / "rc", sleep=lambda s: None, **kw)


def test_matrix_from_osrm_then_from_cache(tmp_path):
    fake = FakeOSRM()
    r = router(tmp_path, fake)

    first = r.matrix(POINTS)
    assert first.source == "osrm" and first.requests == 1
    sec, metres = FakeOSRM._leg((77.08, 10.10), (77.04, 10.07))
    assert first.matrix[("a", "b")].travel_time_minutes == math.ceil(sec / 60)
    assert first.matrix[("a", "b")].distance_km == pytest.approx(metres / 1000)
    assert first.matrix[("a", "a")].travel_time_minutes == 0
    assert fake.calls[0][1] == 10  # timeout

    # Same points, and any subset of warmed points: no network.
    again = Router(mode="osrm", http_get=fake, cache_dir=tmp_path / "rc").matrix(POINTS[:3])
    assert again.source == "cache" and len(fake.calls) == 1
    assert again.matrix[("a", "b")] == first.matrix[("a", "b")]


def test_large_matrices_are_chunked(tmp_path):
    fake = FakeOSRM()
    r = router(tmp_path, fake, max_coords=4)

    result = r.matrix(POINTS)

    assert result.source == "osrm"
    assert len(fake.calls) == 9  # 3 groups of 2 -> 3 x 3 blocks
    assert all(len(urlsplit(u).path.split("/")[-1].split(";")) <= 4 for u, _ in fake.calls)
    assert len(result.matrix) == len(POINTS) ** 2


def test_failure_retries_once_then_falls_back_loudly(tmp_path):
    fake = FakeOSRM(fail=5)
    result = router(tmp_path, fake).matrix(POINTS)

    assert len(fake.calls) == 2  # one retry
    assert result.source == "haversine_fallback"
    assert "straight-line x1.4" in result.warning
    km = haversine_distance(10.10, 77.08, 10.07, 77.04) * 1.4
    assert result.matrix[("a", "b")].distance_km == pytest.approx(km)


def test_haversine_mode_never_calls_the_network(tmp_path):
    fake = FakeOSRM()
    result = Router(mode="haversine", http_get=fake, cache_dir=tmp_path).matrix(POINTS)

    assert result.source == "haversine" and result.warning is None
    assert fake.calls == []


def test_day_route_legs_come_from_the_matrix(tmp_path):
    fake = FakeOSRM()
    r = router(tmp_path, fake)
    matrix = r.matrix(POINTS).matrix
    stops = [POINTS[0], POINTS[2], POINTS[1]]

    day = r.day_route(stops, matrix, "osrm")

    assert [(l["from_poi_id"], l["to_poi_id"]) for l in day.legs] == [(START_ID, "b"), ("b", "a")]
    assert day.legs[1]["minutes"] == matrix[("b", "a")].travel_time_minutes
    assert day.geometry["type"] == "LineString" and day.source == "osrm"

    # Geometry failure: straight lines, said explicitly; legs unchanged.
    broken = router(tmp_path / "other", FakeOSRM(fail=5)).day_route(stops, matrix, "osrm")
    assert broken.source == "straight_line" and broken.warning
    assert broken.legs == day.legs


# ------------------------------------------------------------
# Through the API
# ------------------------------------------------------------

def _use_osrm(client, tmp_path, fake):
    client.app.state.planner.router = router(tmp_path, fake)


def _minutes(a, b):
    return int((datetime.strptime(b, "%H:%M") - datetime.strptime(a, "%H:%M")).total_seconds() // 60)


def test_plan_uses_osrm_matrix_start_point_and_matching_legs(client, tmp_path):
    _use_osrm(client, tmp_path, FakeOSRM())
    body = plan(client)
    itinerary = body["itinerary"]

    assert itinerary["routing"] == {"source": "osrm", "warning": None}
    assert itinerary["start"]["poi_id"] == START_ID

    for day in itinerary["days"]:
        visits, legs = day["visits"], day["route"]["legs"]
        assert len(legs) == len(visits)
        assert legs[0]["from_poi_id"] == START_ID
        # The first stop has a real leg from the start point.
        assert visits[0]["travel_minutes"] > 0

        for visit, leg in zip(visits, legs):
            assert leg["to_poi_id"] == visit["poi_id"]
            assert visit["travel_minutes"] == leg["minutes"]
            assert visit["travel_km"] == leg["km"]
            assert visit["stay_minutes"] == _minutes(visit["arrival"], visit["departure"])

        assert day["route"]["geometry"]["type"] == "LineString"

    spans = client.get("/api/traces", params={"trace_id": body["trace_id"]}).json()
    matrix_span = next(s for s in spans if s["stage"] == "routing.matrix")
    assert matrix_span["meta"]["routing_source"] == "osrm"


def test_rain_replan_reuses_the_stored_osrm_matrix(client, tmp_path):
    fake = FakeOSRM()
    _use_osrm(client, tmp_path, fake)
    body = plan(client, number_of_days=1)
    stored = client.app.state.planner.repository.get(body["itinerary"]["itinerary_id"])
    table_calls = sum("/table/" in u for u, _ in fake.calls)

    result = client.post(
        "/api/simulate/rain",
        json={"itinerary_id": body["itinerary"]["itinerary_id"], "start": "12:00", "end": "17:00"},
    ).json()

    assert sum("/table/" in u for u, _ in fake.calls) == table_calls  # no new matrix
    day = result["itinerary"]["days"][0]
    previous = START_ID

    for visit, leg in zip(day["visits"], day["route"]["legs"]):
        expected = stored.travel_matrix[(previous, visit["poi_id"])]
        assert visit["travel_minutes"] == expected.travel_time_minutes == leg["minutes"]
        previous = visit["poi_id"]


def test_plan_falls_back_explicitly_when_osrm_is_down(client, tmp_path):
    _use_osrm(client, tmp_path, FakeOSRM(fail=100))
    body = plan(client)
    itinerary = body["itinerary"]

    assert itinerary["routing"]["source"] == "haversine_fallback"
    assert any("Road routing unavailable" in w for w in itinerary["warnings"])
    assert all(d["route"]["source"] == "haversine_fallback" for d in itinerary["days"])
    spans = client.get("/api/traces", params={"trace_id": body["trace_id"]}).json()
    assert next(s for s in spans if s["stage"] == "routing.matrix")["meta"]["routing_source"] == "haversine_fallback"


def test_custom_start_point_is_used(client, tmp_path):
    _use_osrm(client, tmp_path, FakeOSRM())
    response = client.post(
        "/api/plan",
        json={"preferences": make_preferences(), "region": "munnar", "start": {"lat": 10.1, "lon": 77.08}},
    )

    assert response.status_code == 200, response.text
    assert response.json()["itinerary"]["start"] == {"poi_id": START_ID, "lat": 10.1, "lon": 77.08}


def test_rain_replan_keeps_route_lunch_and_never_moves_outdoor_stops_into_rain(client, tmp_path):
    _use_osrm(client, tmp_path, FakeOSRM())
    # Outdoor interests: the museums are only in the rain reserve.
    body = plan(client, number_of_days=1, interests=["photography"],
                preferred_categories=["viewpoint", "nature"], must_visit=[])
    itinerary = body["itinerary"]
    before = itinerary["days"][0]["visits"]
    outdoor = [v for v in before if v["outdoor"] and not v["indoor"]]
    assert len(outdoor) >= 3, before
    completed = before[0]["poi_id"]
    # Rain over the second outdoor stop only; later outdoor stops sit after the window.
    window = {"start": outdoor[1]["arrival"], "end": outdoor[1]["departure"]}
    stored = client.app.state.planner.repository.get(itinerary["itinerary_id"])

    responses = [
        client.post("/api/simulate/rain", json={"itinerary_id": itinerary["itinerary_id"], **window,
                                                "completed_poi_ids": [completed], "consent": consent}).json()
        for consent in (False, True)
    ]

    assert [r["status"] for r in responses] == ["proposal", "applied"]
    # Same plan; only route.source differs (the applied call reads the proposal's cached geometry).
    assert [d["visits"] for d in responses[0]["itinerary"]["days"]] == [d["visits"] for d in responses[1]["itinerary"]["days"]]
    assert [responses[0]["itinerary"]["days"][0]["route"]["source"], responses[1]["itinerary"]["days"][0]["route"]["source"]] == ["osrm", "cache"]
    day = responses[1]["itinerary"]["days"][0]
    assert day["visits"][0]["poi_id"] == completed
    assert (day["visits"][0]["arrival"], day["visits"][0]["departure"]) == (before[0]["arrival"], before[0]["departure"])
    assert day["breaks"] == [{"type": "lunch", "start": "13:00", "end": "14:00"}]
    assert day["route"]["geometry"]["type"] == "LineString"
    assert len(day["route"]["legs"]) == len(day["visits"])

    previous = START_ID
    for visit, leg in zip(day["visits"], day["route"]["legs"]):
        assert visit["travel_minutes"] == stored.travel_matrix[(previous, visit["poi_id"])].travel_time_minutes == leg["minutes"]
        assert visit["stay_minutes"] == _minutes(visit["arrival"], visit["departure"])
        previous = visit["poi_id"]

    # No outdoor stop after the rain starts (the repair applies rain to the rest of the day).
    rain_start = _minutes("00:00", window["start"])
    assert not [v for v in day["visits"][1:] if v["outdoor"] and not v["indoor"]
                and _minutes("00:00", v["departure"]) > rain_start]
    added = [c["poi_id"] for c in responses[1]["changes"] if c["action"] == "added"]
    assert added and all(v["indoor"] for v in day["visits"] if v["poi_id"] in added)


def test_simplify_keeps_ends_and_shape():
    from backend.app.services.routing import simplify

    # A straight road with 100 points collapses to its ends; a right-angle bend keeps the corner.
    straight = [[77.0 + i * 0.0001, 10.0] for i in range(100)]
    bend = [[77.0 + i * 0.0001, 10.0] for i in range(50)] + [[77.0049, 10.0 + i * 0.0001] for i in range(1, 50)]

    assert simplify(straight, 10) == [straight[0], straight[-1]]
    assert [77.0049, 10.0] in simplify(bend, 10) and len(simplify(bend, 10)) == 3
    assert simplify(bend, 0) == bend
