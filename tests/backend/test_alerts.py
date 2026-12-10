"""Spec 9: alerts from located events, the monitor watching the navigated trip, and each stop's own weather."""

from datetime import date, datetime, timedelta

from backend.app.conditions.models import Forecast, HourForecast, point_key
from backend.app.monitor.alerts import compute_alerts, route_ahead
from backend.app.monitor.loop import MonitorLoop

from .conftest import plan

NOW = datetime(2026, 12, 10, 10, 0)


def ev(id_, kind, lat, lon, radius, start_min=0, minutes=120, label=None, severity=2):
    s = NOW + timedelta(minutes=start_min)
    return {"id": id_, "kind": kind, "label": label or kind, "lat": lat, "lon": lon, "radius_m": radius,
            "start": s.isoformat(), "end": (s + timedelta(minutes=minutes)).isoformat(), "severity": severity}


STOPS = [
    {"poi_id": "a", "name": "Tea Museum", "lat": 10.10, "lon": 77.10, "arrive": NOW + timedelta(minutes=20), "leave": NOW + timedelta(minutes=80)},
    {"poi_id": "b", "name": "Mattupetty Dam", "lat": 10.20, "lon": 77.10, "arrive": NOW + timedelta(minutes=110), "leave": NOW + timedelta(minutes=170)},
]
VEHICLE = {"lat": 10.0, "lon": 77.10, "vehicle": True, "eta_next": (NOW + timedelta(minutes=20)).isoformat()}
LEGS = [{"to_poi_id": "a", "geometry": {"coordinates": [[77.10, 10.0 + i * 0.01] for i in range(11)]}},
        {"to_poi_id": "b", "geometry": {"coordinates": [[77.10, 10.10 + i * 0.01] for i in range(11)]}}]


def test_alerts_for_the_vehicle_the_route_ahead_and_a_stop_only():
    ahead = route_ahead(LEGS, STOPS, VEHICLE, 15)
    events = [
        ev("e1", "heavy_rain", 10.0, 77.10, 1000, label="Heavy rain"),              # over the car now
        ev("e2", "road_closed", 10.05, 77.10, 300, start_min=5, label="Road closed"),  # 5.5 km ahead, in 5 min
        ev("e3", "rain", 10.20, 77.10, 1500, start_min=100, label="Rain"),          # over stop b at its time
        ev("e4", "traffic_jam", 11.0, 78.0, 1500),                                  # far away: nothing
        ev("e5", "road_closed", 10.05, 77.10, 300, start_min=300),                  # starts after the look-ahead
    ]
    pending = [{"id": "p1", "changes": [{"poi_id": "b"}]}]
    alerts = compute_alerts(events, STOPS, ahead, VEHICLE, NOW, pending)
    by = {a["event_id"]: a for a in alerts}
    assert set(by) == {"e1", "e2", "e3"}
    assert by["e1"]["affects"] == "vehicle" and by["e1"]["kind"] == "weather" and by["e1"]["starts_in_min"] == 0
    assert by["e2"]["affects"] == "route" and by["e2"]["kind"] == "closure" and by["e2"]["actions"] == ["reroute", "wait", "replan"]
    assert by["e3"]["affects"] == "stop" and by["e3"]["stop_ids"] == ["b"] and by["e3"]["proposal_id"] == "p1"
    assert by["e3"]["title"] == "Rain at Mattupetty Dam" and "from 11:40" in by["e3"]["detail"]


def test_rain_elsewhere_or_after_the_visit_does_not_alert():
    events = [ev("x", "rain", 10.20, 77.10, 1500, start_min=200)]  # over b, but after its visit ends
    assert compute_alerts(events, STOPS, route_ahead(LEGS, STOPS, VEHICLE, 15), VEHICLE, NOW, []) == []


def test_watch_puts_the_navigated_trip_first(client):
    trip = plan(client, number_of_days=1)["itinerary"]["itinerary_id"]
    plan(client, number_of_days=1)  # an older trip also dated in the window
    loop = client.app.state.monitor_loop
    now = datetime(2026, 11, 3, 9, 0)
    assert len(loop.active_ids(now)) == 2
    assert client.post("/api/monitor/watch", json={"itinerary_id": trip}).json()["watching"] == [trip]
    assert loop.active_ids(now) == [trip], "only the trip being navigated"
    assert client.get("/api/monitor/status").json()["watching"] == [trip]


def test_alerts_endpoint_is_empty_in_live_and_404_for_an_unknown_trip(client):
    trip = plan(client, number_of_days=1)["itinerary"]["itinerary_id"]
    assert client.get("/api/alerts", params={"itinerary_id": trip}).json() == []
    assert client.get("/api/alerts", params={"itinerary_id": "nope"}).status_code == 404


def test_each_stop_reads_its_own_weather():
    wet = HourForecast(at=datetime(2026, 12, 10, 11), pop=95, mm=10.0, code=65, visibility_m=20000, temp_c=19, wind_kmh=None)
    dry = HourForecast(at=datetime(2026, 12, 10, 11), pop=0, mm=0.0, code=0, visibility_m=20000, temp_c=24, wind_kmh=None)
    f = Forecast(hours=[dry], source_by_date={date(2026, 12, 10): "sim"})
    f.points[point_key(10.20, 77.10)] = Forecast(hours=[wet])
    assert f.at_point(10.201, 77.099).hours == [wet], "inside the rain's grid cell"
    assert f.at_point(10.10, 77.10).hours == [dry], "elsewhere: the trip-wide forecast"
    assert point_key(10.024, 77.026) == (10.0, 77.05)


def test_a_watch_lapses_without_a_heartbeat(client):
    trip = plan(client, number_of_days=1)["itinerary"]["itinerary_id"]
    loop = client.app.state.monitor_loop
    clock = [1000.0]
    loop._real = lambda: clock[0]
    loop.watch(trip)
    clock[0] += MonitorLoop.WATCH_TTL_S - 1
    assert loop.watching() == [trip]
    clock[0] += 2
    assert loop.watching() == [], "the app stopped navigating: the trip drops out"
