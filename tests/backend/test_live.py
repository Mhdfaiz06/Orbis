"""Unit and integration tests for LiveService (API_V2 section 5 + Step V3 leg observation)."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.app.live import (
    LiveService,
    LiveSimConflictError,
    OFF_ROUTE_M,
    STOP_RADIUS_M,
    haversine_m,
    point_to_polyline_m,
)
from backend.app.monitor.service import MonitorService
from backend.app.monitor.store import InMemoryMonitorStore
from backend.app.scheduling.models import (
    Itinerary,
    Location,
    POI,
    Route,
    TravelInfo,
    TravelMode,
    TripRequest,
    Visit,
)
from backend.app.services.itinerary_store import (
    InMemoryItineraryRepository,
    ItineraryNotFound,
    StoredItinerary,
)
from backend.app.services.routing import DayRoute, Point
from backend.app.traffic.ports import InMemoryPositions, ListEventSink
from backend.app.traffic.providers import SimProvider

ROOT = Path(__file__).resolve().parents[2]


class FakeClock:
    def __init__(self, now: datetime) -> None:
        self._now = now

    def now(self) -> datetime:
        return self._now

    def advance(self, **kwargs) -> datetime:
        self._now = self._now + timedelta(**kwargs)
        return self._now

    def set(self, dt: datetime) -> None:
        self._now = dt


def _make_poi(poi_id: str, name: str, lat: float, lon: float, duration: int = 60) -> POI:
    return POI(
        id=poi_id,
        name=name,
        location=Location(latitude=lat, longitude=lon),
        visit_duration_minutes=duration,
    )


def _build_fixture_repo(itinerary_id: str = "trip-live-1", two_days: bool = False):
    # Stop A near (10.0889, 77.0595); Stop B ~5 km east at (10.0889, 77.1050)
    # Stop C (day 2) at (10.1200, 77.0800)
    start_pt = Point("__start__", 10.0800, 77.0500)
    poi_a = _make_poi("poi_a", "Tea Museum", 10.0889, 77.0595)
    poi_b = _make_poi("poi_b", "Mattupetty Dam", 10.0889, 77.1050)
    poi_c = _make_poi("poi_c", "Top Station", 10.1200, 77.0800)

    d1 = date(2026, 11, 3)
    d2 = date(2026, 11, 4)

    visits_d1 = [
        Visit(
            poi=poi_a,
            arrival_time=datetime(2026, 11, 3, 9, 30),
            departure_time=datetime(2026, 11, 3, 10, 0),
            travel_time_from_previous=15,
            travel_distance_from_previous=3.0,
        ),
        Visit(
            poi=poi_b,
            arrival_time=datetime(2026, 11, 3, 10, 30),
            departure_time=datetime(2026, 11, 3, 11, 30),
            travel_time_from_previous=30,
            travel_distance_from_previous=5.0,
        ),
    ]
    daily_routes = {1: Route(visits=visits_d1)}
    day_routes = {
        1: DayRoute(
            geometry={
                "type": "LineString",
                "coordinates": [
                    [start_pt.lon, start_pt.lat],
                    [poi_a.location.longitude, poi_a.location.latitude],
                    [poi_b.location.longitude, poi_b.location.latitude],
                ],
            },
            legs=[
                {"from_poi_id": "__start__", "to_poi_id": "poi_a", "minutes": 15, "km": 3.0},
                {"from_poi_id": "poi_a", "to_poi_id": "poi_b", "minutes": 30, "km": 5.0},
            ],
            source="haversine",
        )
    }

    pois = [poi_a, poi_b]
    if two_days:
        visits_d2 = [
            Visit(
                poi=poi_c,
                arrival_time=datetime(2026, 11, 4, 9, 30),
                departure_time=datetime(2026, 11, 4, 10, 30),
                travel_time_from_previous=20,
                travel_distance_from_previous=4.0,
            )
        ]
        daily_routes[2] = Route(visits=visits_d2)
        day_routes[2] = DayRoute(
            geometry={
                "type": "LineString",
                "coordinates": [
                    [start_pt.lon, start_pt.lat],
                    [poi_c.location.longitude, poi_c.location.latitude],
                ],
            },
            legs=[{"from_poi_id": "__start__", "to_poi_id": "poi_c", "minutes": 20, "km": 4.0}],
            source="haversine",
        )
        pois.append(poi_c)

    req = TripRequest(
        destination="Munnar",
        start_date=d1,
        number_of_days=2 if two_days else 1,
        budget=5000.0,
        daily_start_time=time(9, 0),
        daily_end_time=time(18, 0),
        travel_mode=TravelMode.DRIVING,
        start_location_id="__start__",
    )
    itinerary = Itinerary(trip_request=req, daily_routes=daily_routes)
    matrix = {
        ("__start__", "poi_a"): TravelInfo("__start__", "poi_a", 3.0, 15, TravelMode.DRIVING),
        ("poi_a", "poi_b"): TravelInfo("poi_a", "poi_b", 5.0, 30, TravelMode.DRIVING),
        ("__start__", "poi_c"): TravelInfo("__start__", "poi_c", 4.0, 20, TravelMode.DRIVING),
    }

    stored = StoredItinerary(
        itinerary_id=itinerary_id,
        region="munnar",
        preferences={"destination": "Munnar", "start_date": "2026-11-03", "number_of_days": req.number_of_days},
        itinerary=itinerary,
        pois=pois,
        trip_budget=5000.0,
        travel_matrix=matrix,
        day_routes=day_routes,
        start=start_pt,
    )
    repo = InMemoryItineraryRepository()
    repo.save(stored, source="plan", summary="test")
    planner = SimpleNamespace(
        repository=repo,
        settings=SimpleNamespace(runtime_mode="live"),
    )
    return planner, poi_a, poi_b, poi_c


def test_geometry_helpers():
    assert STOP_RADIUS_M == 80
    assert OFF_ROUTE_M == 1000
    assert haversine_m((10.0889, 77.0595), (10.0889, 77.0595)) == pytest.approx(0.0)
    # ~111 m per 0.001 deg latitude
    d = haversine_m((10.0889, 77.0595), (10.0899, 77.0595))
    assert 105 < d < 115

    line = {"type": "LineString", "coordinates": [[77.0595, 10.0889], [77.1050, 10.0889]]}
    assert point_to_polyline_m((10.0889, 77.0820), line) < 5.0
    assert point_to_polyline_m((10.1050, 77.0820), line) > 1500.0


def test_unknown_itinerary_raises_404():
    planner, *_ = _build_fixture_repo()
    svc = LiveService(planner, clock=FakeClock(datetime(2026, 11, 3, 9, 30)))

    with pytest.raises(ItineraryNotFound):
        svc.record_position("missing-id", 10.0889, 77.0595)

    with pytest.raises(ItineraryNotFound):
        svc.get_live_state("missing-id")


def test_before_start_and_statuses():
    planner, poi_a, poi_b, _ = _build_fixture_repo()
    clock = FakeClock(datetime(2026, 11, 2, 18, 0))  # day before trip
    svc = LiveService(planner, clock=clock)

    state = svc.get_live_state("trip-live-1")
    assert set(state.keys()) == {
        "itinerary_id",
        "day",
        "status",
        "current_poi_id",
        "next_poi_id",
        "minutes_behind",
        "eta_next",
        "pending_proposal_id",
    }
    assert state["status"] == "before_start"
    assert state["day"] == 1
    assert state["next_poi_id"] == "poi_a"
    assert state["minutes_behind"] == 0
    assert state["eta_next"] is None

    # Day 1 before 09:00 and not at stop -> still before_start
    clock.set(datetime(2026, 11, 3, 8, 15))
    state = svc.record_position("trip-live-1", 10.0800, 77.0500)
    assert state["status"] == "before_start"

    # At stop A (within 80m, e.g. ~20m offset) during active day
    clock.set(datetime(2026, 11, 3, 9, 30))
    state = svc.record_position("trip-live-1", poi_a.location.latitude + 0.00015, poi_a.location.longitude)
    assert state["status"] == "at_stop"
    assert state["current_poi_id"] == "poi_a"
    assert state["next_poi_id"] == "poi_b"
    assert state["eta_next"] == "10:00"
    assert state["minutes_behind"] == 0

    # Confirm arrival (>= 60s at A), then depart to midpoint between A and B at 10:15
    clock.advance(seconds=65)
    svc.record_position("trip-live-1", poi_a.location.latitude, poi_a.location.longitude)

    clock.set(datetime(2026, 11, 3, 10, 15))
    mid_lat = (poi_a.location.latitude + poi_b.location.latitude) / 2
    mid_lon = (poi_a.location.longitude + poi_b.location.longitude) / 2
    state = svc.record_position("trip-live-1", mid_lat, mid_lon)
    assert state["status"] == "between_stops"
    assert state["current_poi_id"] is None
    assert state["next_poi_id"] == "poi_b"
    assert state["eta_next"] == "10:30"
    assert state["minutes_behind"] == 0

    # With speed_kmh > 1.0 -> travelling
    state_moving = svc.record_position("trip-live-1", mid_lat, mid_lon, speed_kmh=32)
    assert state_moving["status"] == "travelling"
    assert state_moving["next_poi_id"] == "poi_b"

    # Off route (> 1km from every stop AND from route line)
    state_off = svc.record_position("trip-live-1", 10.1200, 77.0820)
    assert state_off["status"] == "off_route"
    assert state_off["current_poi_id"] is None
    assert state_off["next_poi_id"] == "poi_b"


def test_eta_next_and_minutes_behind_with_traffic():
    planner, poi_a, poi_b, _ = _build_fixture_repo()
    clock = FakeClock(datetime(2026, 11, 3, 10, 15))
    sim_traffic = SimProvider([(datetime(2026, 11, 3, 10, 0), datetime(2026, 11, 3, 12, 0), 2.0)])
    svc = LiveService(planner, traffic_provider=sim_traffic, clock=clock)

    # Still at stop A at 10:15; base travel to B is 30 min, sim factor 2.0 -> 60 min -> ETA 11:15 (45 min behind 10:30)
    state = svc.record_position("trip-live-1", poi_a.location.latitude, poi_a.location.longitude)
    assert state["status"] == "at_stop"
    assert state["next_poi_id"] == "poi_b"
    assert state["eta_next"] == "11:15"
    assert state["minutes_behind"] == 45


def test_between_days_and_finished():
    planner, _, _, _ = _build_fixture_repo(two_days=True)
    clock = FakeClock(datetime(2026, 11, 3, 19, 0))  # after day 1 daily_end_time (18:00)
    svc = LiveService(planner, clock=clock)

    s1 = svc.record_position("trip-live-1", 10.0800, 77.0500)
    assert s1["day"] == 1
    assert s1["status"] == "between_days"

    clock.set(datetime(2026, 11, 4, 19, 0))  # after day 2 daily_end_time
    s2 = svc.record_position("trip-live-1", 10.0800, 77.0500)
    assert s2["day"] == 2
    assert s2["status"] == "finished"
    assert s2["eta_next"] is None


def test_delay_proposal_triggered_once_after_10_min_with_45_min_cooldown():
    planner, poi_a, _, _ = _build_fixture_repo()
    clock = FakeClock(datetime(2026, 11, 3, 10, 20))  # at A -> ETA B is 10:50 -> 20 min behind
    calls: list[tuple] = []

    def fake_delay(itinerary_id: str, day: int, minutes: int, from_time: str) -> str:
        calls.append((itinerary_id, day, minutes, from_time))
        return f"p_delay_{len(calls)}"

    svc = LiveService(planner, clock=clock, delay_fn=fake_delay)

    # First ping: 20 min late, t=0 -> no proposal yet
    s0 = svc.record_position("trip-live-1", poi_a.location.latitude, poi_a.location.longitude)
    assert s0["minutes_behind"] == 20
    assert s0["pending_proposal_id"] is None
    assert len(calls) == 0

    # 5 min later: still < 10 min -> no proposal
    clock.advance(minutes=5)
    s5 = svc.record_position("trip-live-1", poi_a.location.latitude, poi_a.location.longitude)
    assert s5["pending_proposal_id"] is None
    assert len(calls) == 0

    # 10 min total (at 10:30): triggers 1 proposal
    clock.advance(minutes=5)
    s10 = svc.record_position("trip-live-1", poi_a.location.latitude, poi_a.location.longitude)
    assert s10["minutes_behind"] == 30
    assert s10["pending_proposal_id"] == "p_delay_1"
    assert calls == [("trip-live-1", 1, 30, "10:29")]

    # Second call 20 min later (inside 45 min cooldown): no new proposal
    clock.advance(minutes=20)
    s30 = svc.record_position("trip-live-1", poi_a.location.latitude, poi_a.location.longitude)
    assert len(calls) == 1
    assert s30["pending_proposal_id"] == "p_delay_1"

    # After 45 min cooldown (at +46 min from proposal): triggers second proposal
    clock.advance(minutes=26)
    s56 = svc.record_position("trip-live-1", poi_a.location.latitude, poi_a.location.longitude)
    assert len(calls) == 2
    assert s56["pending_proposal_id"] == "p_delay_2"


def test_delay_proposal_integrates_with_monitor_service(monkeypatch, data_dir):
    monkeypatch.setenv("ORBIS_DATA_DIR", str(data_dir))
    monkeypatch.setenv("WEATHER_MODE", "mock")
    monkeypatch.setenv("ROUTING_MODE", "haversine")
    monkeypatch.delenv("POI_DATA_FILE", raising=False)

    from backend.app.config import get_settings
    from backend.app.services.planner import PlannerService
    from backend.app.services.poi_repository import load_region_pois

    planner_real, poi_a, poi_b, _ = _build_fixture_repo()
    rows = load_region_pois("munnar", data_dir, None)
    real_a, real_b = rows[0], rows[1]
    stored = planner_real.repository.get("trip-live-1")
    stored.itinerary.daily_routes[1].visits[0].poi.id = real_a["poi_id"]
    stored.itinerary.daily_routes[1].visits[0].poi.name = real_a["name"]
    stored.itinerary.daily_routes[1].visits[0].poi.location = Location(real_a["latitude"], real_a["longitude"])
    stored.itinerary.daily_routes[1].visits[1].poi.id = real_b["poi_id"]
    stored.itinerary.daily_routes[1].visits[1].poi.name = real_b["name"]
    stored.itinerary.daily_routes[1].visits[1].poi.location = Location(real_b["latitude"], real_b["longitude"])
    stored.pois = [stored.itinerary.daily_routes[1].visits[0].poi, stored.itinerary.daily_routes[1].visits[1].poi]
    stored.travel_matrix = {
        ("__start__", real_a["poi_id"]): TravelInfo("__start__", real_a["poi_id"], 3.0, 15, TravelMode.DRIVING),
        (real_a["poi_id"], real_b["poi_id"]): TravelInfo(real_a["poi_id"], real_b["poi_id"], 5.0, 30, TravelMode.DRIVING),
    }
    repo = InMemoryItineraryRepository()
    repo.save(stored, source="plan", summary="real poi ids")
    planner_svc = PlannerService(get_settings(), repo)
    monitor = MonitorService(planner_svc, InMemoryMonitorStore())

    clock = FakeClock(datetime(2026, 11, 3, 10, 20))
    svc = LiveService(planner_svc, clock=clock, monitor=monitor)

    s0 = svc.record_position("trip-live-1", real_a["latitude"], real_a["longitude"])
    assert s0["pending_proposal_id"] is None

    clock.advance(minutes=10)
    s10 = svc.record_position("trip-live-1", real_a["latitude"], real_a["longitude"])
    assert s10["pending_proposal_id"] is not None
    proposals = monitor.store.list_proposals("trip-live-1", "pending")
    assert len(proposals) == 1
    assert proposals[0]["id"] == s10["pending_proposal_id"]
    assert proposals[0]["source"] == "user_delay"


def test_sim_mode_reads_positions_port_and_rejects_post():
    planner, poi_a, poi_b, _ = _build_fixture_repo()
    clock = FakeClock(datetime(2026, 11, 3, 9, 30))
    positions = InMemoryPositions()
    sink = ListEventSink()
    svc = LiveService(planner, clock=clock, positions=positions, event_sink=sink, runtime_mode="sim")

    with pytest.raises(LiveSimConflictError, match="This only works in Live mode."):
        svc.record_position("trip-live-1", poi_a.location.latitude, poi_a.location.longitude)

    positions.put(
        "trip-live-1",
        {"lat": poi_a.location.latitude, "lon": poi_a.location.longitude, "ts": "2026-11-03T09:30:00"},
    )
    state = svc.get_live_state("trip-live-1")
    assert state["status"] == "at_stop"
    assert state["current_poi_id"] == "poi_a"

    # Complete arrival at A, depart at 10:00, arrive at B at 10:47 -> simulated=True
    clock.set(datetime(2026, 11, 3, 9, 31))
    positions.put(
        "trip-live-1",
        {"lat": poi_a.location.latitude, "lon": poi_a.location.longitude, "ts": "2026-11-03T09:31:00"},
    )
    svc.get_live_state("trip-live-1")

    positions.put("trip-live-1", {"lat": 10.0889, "lon": 77.0800, "ts": "2026-11-03T10:00:00"})
    svc.get_live_state("trip-live-1")

    positions.put(
        "trip-live-1",
        {"lat": poi_b.location.latitude, "lon": poi_b.location.longitude, "ts": "2026-11-03T10:47:00"},
    )
    svc.get_live_state("trip-live-1")

    positions.put(
        "trip-live-1",
        {"lat": poi_b.location.latitude, "lon": poi_b.location.longitude, "ts": "2026-11-03T10:48:00"},
    )
    svc.get_live_state("trip-live-1")

    assert len(sink.events) == 1
    assert sink.events[0]["simulated"] is True


def test_leg_observation_60s_arrival_rule_and_47_min_observation():
    planner, poi_a, poi_b, _ = _build_fixture_repo()
    clock = FakeClock(datetime(2026, 11, 3, 9, 30))
    sink = ListEventSink()
    svc = LiveService(planner, clock=clock, event_sink=sink)

    # Two pings inside A for < 60s (30s apart) -> NOT an arrival
    svc.record_position("trip-live-1", poi_a.location.latitude, poi_a.location.longitude)
    clock.advance(seconds=30)
    svc.record_position("trip-live-1", poi_a.location.latitude, poi_a.location.longitude)
    # Leave A -> should NOT record departure from A because 60s rule wasn't met
    clock.advance(seconds=30)
    svc.record_position("trip-live-1", 10.0889, 77.0800)
    # Arrive at B for >= 60s -> no A->B leg emitted
    clock.set(datetime(2026, 11, 3, 10, 0))
    svc.record_position("trip-live-1", poi_b.location.latitude, poi_b.location.longitude)
    clock.advance(seconds=60)
    svc.record_position("trip-live-1", poi_b.location.latitude, poi_b.location.longitude)
    assert sink.events == []

    # Fresh trip: satisfy 60s at A, leave at 10:00, arrive B 47 min later (10:47), dwell 60s -> 1 observation
    planner2, poi_a, poi_b, _ = _build_fixture_repo("trip-live-2")
    clock2 = FakeClock(datetime(2026, 11, 3, 9, 30))
    sink2 = ListEventSink()
    svc2 = LiveService(planner2, clock=clock2, event_sink=sink2)

    svc2.record_position("trip-live-2", poi_a.location.latitude, poi_a.location.longitude)
    clock2.advance(seconds=60)
    svc2.record_position("trip-live-2", poi_a.location.latitude, poi_a.location.longitude)

    # Depart A at 10:00:00
    clock2.set(datetime(2026, 11, 3, 10, 0, 0))
    svc2.record_position("trip-live-2", 10.0889, 77.0800)

    # Arrive inside B at 10:47:00 (< 60s yet -> nothing emitted)
    clock2.set(datetime(2026, 11, 3, 10, 47, 0))
    svc2.record_position("trip-live-2", poi_b.location.latitude, poi_b.location.longitude)
    assert sink2.events == []

    # Second ping inside B at 10:48:00 (60s dwell) -> emits 1 observation
    clock2.set(datetime(2026, 11, 3, 10, 48, 0))
    svc2.record_position("trip-live-2", poi_b.location.latitude, poi_b.location.longitude)

    assert len(sink2.events) == 1
    assert sink2.events[0] == {
        "from_poi": "poi_a",
        "to_poi": "poi_b",
        "depart_ts": "2026-11-03T10:00:00",
        "minutes": 47.0,
        "osrm_minutes": 30.0,
        "simulated": False,
    }


def test_leg_observation_drops_outliers():
    # Outlier 1: < 2 minutes
    planner1, poi_a, poi_b, _ = _build_fixture_repo("trip-short")
    clock1 = FakeClock(datetime(2026, 11, 3, 9, 30))
    sink1 = ListEventSink()
    svc1 = LiveService(planner1, clock=clock1, event_sink=sink1)

    svc1.record_position("trip-short", poi_a.location.latitude, poi_a.location.longitude)
    clock1.advance(seconds=60)
    svc1.record_position("trip-short", poi_a.location.latitude, poi_a.location.longitude)
    clock1.set(datetime(2026, 11, 3, 10, 0))
    svc1.record_position("trip-short", 10.0889, 77.0800)
    clock1.set(datetime(2026, 11, 3, 10, 1))  # 1 min < 2 min
    svc1.record_position("trip-short", poi_b.location.latitude, poi_b.location.longitude)
    clock1.advance(seconds=60)
    svc1.record_position("trip-short", poi_b.location.latitude, poi_b.location.longitude)
    assert sink1.events == []

    # Outlier 2: > 5x osrm_minutes (osrm=30 -> >150 min)
    planner2, poi_a, poi_b, _ = _build_fixture_repo("trip-long")
    clock2 = FakeClock(datetime(2026, 11, 3, 9, 30))
    sink2 = ListEventSink()
    svc2 = LiveService(planner2, clock=clock2, event_sink=sink2)

    svc2.record_position("trip-long", poi_a.location.latitude, poi_a.location.longitude)
    clock2.advance(seconds=60)
    svc2.record_position("trip-long", poi_a.location.latitude, poi_a.location.longitude)
    clock2.set(datetime(2026, 11, 3, 10, 0))
    svc2.record_position("trip-long", 10.0889, 77.0800)
    clock2.set(datetime(2026, 11, 3, 12, 40))  # 160 min > 5 * 30 = 150
    svc2.record_position("trip-long", poi_b.location.latitude, poi_b.location.longitude)
    clock2.advance(seconds=60)
    svc2.record_position("trip-long", poi_b.location.latitude, poi_b.location.longitude)
    assert sink2.events == []


def test_delay_timer_resets_when_back_on_time():
    planner, poi_a, poi_b, _ = _build_fixture_repo()
    clock = FakeClock(datetime(2026, 11, 3, 10, 15))  # at A -> 15 min behind
    calls: list[tuple] = []
    svc = LiveService(
        planner,
        clock=clock,
        delay_fn=lambda iid, day, mins, ft: calls.append((iid, day, mins, ft)) or f"p_{len(calls)}",
    )

    # 15 min late at t=0
    svc.record_position("trip-live-1", poi_a.location.latitude, poi_a.location.longitude)
    assert calls == []

    # Catch up near B at t=5 min (on time -> resets late_since)
    clock.advance(minutes=5)
    svc.record_position("trip-live-1", poi_b.location.latitude - 0.002, poi_b.location.longitude)
    assert calls == []

    # Late again at A at t=6 min and t=12 min (only 6 min continuous -> no proposal)
    clock.advance(minutes=1)
    svc.record_position("trip-live-1", poi_a.location.latitude, poi_a.location.longitude)
    clock.advance(minutes=6)
    svc.record_position("trip-live-1", poi_a.location.latitude, poi_a.location.longitude)
    assert calls == []

    # At t=16 min (10 min continuous since t=6) -> triggers 1 proposal
    clock.advance(minutes=4)
    state = svc.record_position("trip-live-1", poi_a.location.latitude, poi_a.location.longitude)
    assert len(calls) == 1
    assert state["pending_proposal_id"] == "p_1"


def test_on_polyline_far_from_stops_is_between_stops_not_off_route():
    planner, poi_a, poi_b, _ = _build_fixture_repo()
    clock = FakeClock(datetime(2026, 11, 3, 10, 15))
    svc = LiveService(planner, clock=clock)

    # Confirm A first
    svc.record_position("trip-live-1", poi_a.location.latitude, poi_a.location.longitude)
    clock.advance(seconds=60)
    svc.record_position("trip-live-1", poi_a.location.latitude, poi_a.location.longitude)

    # Midpoint between A and B is ~2.5km from both A and B (>1km), but directly on day_route.geometry
    clock.set(datetime(2026, 11, 3, 10, 20))
    mid_lat = (poi_a.location.latitude + poi_b.location.latitude) / 2
    mid_lon = (poi_a.location.longitude + poi_b.location.longitude) / 2
    assert haversine_m((mid_lat, mid_lon), (poi_a.location.latitude, poi_a.location.longitude)) > OFF_ROUTE_M
    assert haversine_m((mid_lat, mid_lon), (poi_b.location.latitude, poi_b.location.longitude)) > OFF_ROUTE_M

    state = svc.record_position("trip-live-1", mid_lat, mid_lon)
    assert state["status"] == "between_stops"
    assert state["next_poi_id"] == "poi_b"


def test_brief_drive_past_intermediate_stop_preserves_leg():
    planner, poi_a, poi_b, _ = _build_fixture_repo()
    stored = planner.repository.get("trip-live-1")
    poi_mid = _make_poi("poi_mid", "Mid Tea Stall", 10.0889, 77.0820)
    v_a, v_b = stored.itinerary.daily_routes[1].visits
    v_mid = Visit(
        poi=poi_mid,
        arrival_time=datetime(2026, 11, 3, 10, 10),
        departure_time=datetime(2026, 11, 3, 10, 20),
        travel_time_from_previous=15,
        travel_distance_from_previous=2.5,
    )
    stored.itinerary.daily_routes[1].visits = [v_a, v_mid, v_b]
    stored.pois.append(poi_mid)
    stored.travel_matrix[("poi_a", "poi_b")] = TravelInfo("poi_a", "poi_b", 5.0, 30, TravelMode.DRIVING)
    repo = InMemoryItineraryRepository()
    repo.save(stored, source="plan", summary="3 stops")
    planner3 = SimpleNamespace(repository=repo, settings=SimpleNamespace(runtime_mode="live"))

    clock = FakeClock(datetime(2026, 11, 3, 9, 30))
    sink = ListEventSink()
    svc = LiveService(planner3, clock=clock, event_sink=sink)

    # Arrive A (>= 60s)
    svc.record_position("trip-live-1", poi_a.location.latitude, poi_a.location.longitude)
    clock.advance(seconds=60)
    svc.record_position("trip-live-1", poi_a.location.latitude, poi_a.location.longitude)

    # Leave A at 10:00
    clock.set(datetime(2026, 11, 3, 10, 0))
    svc.record_position("trip-live-1", 10.0889, 77.0700)

    # Pass through poi_mid for only 20s (<60s)
    clock.set(datetime(2026, 11, 3, 10, 15))
    svc.record_position("trip-live-1", poi_mid.location.latitude, poi_mid.location.longitude)
    clock.advance(seconds=20)
    svc.record_position("trip-live-1", poi_mid.location.latitude, poi_mid.location.longitude)
    clock.advance(seconds=20)
    svc.record_position("trip-live-1", 10.0889, 77.0900)

    # Arrive B at 10:47 for >= 60s
    clock.set(datetime(2026, 11, 3, 10, 47))
    svc.record_position("trip-live-1", poi_b.location.latitude, poi_b.location.longitude)
    clock.advance(seconds=60)
    svc.record_position("trip-live-1", poi_b.location.latitude, poi_b.location.longitude)

    assert len(sink.events) == 1
    assert sink.events[0]["from_poi"] == "poi_a"
    assert sink.events[0]["to_poi"] == "poi_b"
    assert sink.events[0]["minutes"] == 47.0

