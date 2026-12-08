"""Runtime ports and the mode switch (Task Guide 2 v3, section 4), with a fake simulator client (no HTTP)."""

from datetime import date, datetime, time, timedelta

import pytest

from backend.app.monitor.impact import analyse
from backend.app.runtime.mode import RuntimeState
from backend.app.runtime.sim import SimClient, SimUnavailable
from tests.monitor.conftest import MORNING, TOKEN, client, monitor, trip  # noqa: F401 (fixtures)


class FakeSim(SimClient):
    """Answers like the simulator service; records every call; can be 'down'."""

    def __init__(self) -> None:
        super().__init__("http://fake-sim")
        self.calls: list[str] = []
        self.down = False
        self.now = MORNING
        self.rain: dict[date, tuple[int, int]] = {}
        self.closures: list[dict] = []
        self.crowd: list[dict] = []

    def get(self, path, **params):
        self.calls.append(path)
        if self.down:
            raise SimUnavailable("The simulator is not reachable at http://fake-sim.")
        if path == "/sim/clock":
            return {"now": self.now.isoformat(), "speed": 60.0, "paused": False}
        if path == "/sim/weather/hourly":
            day = date.fromisoformat(params["date"])
            a, b = self.rain.get(day, (0, 0))
            return [{"at": datetime.combine(day, time(h)).isoformat(timespec="minutes"),
                     "condition": "rain" if a <= h < b else "clear",
                     "precipitation_mm": 2.5 if a <= h < b else 0.0,
                     "precipitation_probability": 80 if a <= h < b else 0,
                     "temperature_c": 22.0, "weather_code": 61 if a <= h < b else 0} for h in range(24)]
        if path == "/sim/closures":
            return self.closures
        if path == "/sim/crowd":
            return self.crowd
        if path == "/sim/traffic/windows":
            return []
        if path == "/sim/position":
            return None
        raise AssertionError(f"unexpected simulator path {path}")


@pytest.fixture
def fake(client):  # noqa: F811
    sim = FakeSim()
    client.app.state.runtime.client = sim
    return sim


def _sim(client):  # noqa: F811
    client.app.state.runtime.set_mode("sim")


def _first_day(monitor, trip):  # noqa: F811
    stored = monitor.repository.get(trip["itinerary_id"])
    return stored, stored.itinerary.trip_request.start_date


def test_sim_rain_window_makes_a_rain_impact(client, monitor, trip, fake):  # noqa: F811
    _sim(client)
    stored, day1 = _first_day(monitor, trip)
    fake.rain = {day1: (6, 21)}
    snap = monitor.snapshot(stored, MORNING)
    assert snap.forecast.source_for(day1) == "sim"
    assert any(i.kind == "rain" for i in analyse(stored.itinerary, snap, MORNING))


def test_live_mode_never_calls_the_simulator(client, monitor, trip, fake):  # noqa: F811
    stored, day1 = _first_day(monitor, trip)
    fake.rain = {day1: (6, 21)}
    snap = monitor.snapshot(stored, MORNING)
    assert fake.calls == []
    assert snap.forecast.source_for(day1) == "mock"
    assert not any(i.kind == "rain" for i in analyse(stored.itinerary, snap, MORNING))


def test_sim_closure_appears_in_snapshot_and_makes_an_impact(client, monitor, trip, fake):  # noqa: F811
    _sim(client)
    stored, day1 = _first_day(monitor, trip)
    first = stored.itinerary.daily_routes[1].visits[0]
    fake.closures = [{"id": "sim-closure-1", "region": "munnar", "poi_id": first.poi.id,
                      "from_ts": f"{day1}T00:00", "to_ts": f"{day1}T23:00", "reason": "landslide", "source": "sim"}]
    snap = monitor.snapshot(stored, MORNING)
    assert [c["id"] for c in snap.closures] == ["sim-closure-1"]
    closures = [i for i in analyse(stored.itinerary, snap, MORNING) if i.kind == "closure"]
    assert [i.poi_id for i in closures] == [first.poi.id]


def test_sim_crowd_joins_the_place_profile(client, monitor, trip, fake):  # noqa: F811
    _sim(client)
    stored, day1 = _first_day(monitor, trip)
    poi_id = stored.itinerary.daily_routes[1].visits[0].poi.id
    fake.crowd = [{"id": "sim-crowd-1", "poi_id": poi_id, "from": f"{day1}T10:00", "to": f"{day1}T12:00",
                   "level": "high", "source": "sim"}]
    _, _, metas, _ = monitor.condition_inputs(stored)
    assert {"level": "high", "from": "10:00", "to": "12:00", "days": ("mon", "tue", "wed", "thu", "fri", "sat", "sun")[day1.weekday()],
            "source": "sim"} in metas[poi_id]["crowd_profile"]


def test_unreachable_simulator_skips_the_trip(client, monitor, trip, fake):  # noqa: F811
    _sim(client)
    fake.down = True
    r = client.post("/api/monitor/tick", json={}, headers={"X-Monitor-Token": TOKEN})
    assert r.status_code == 200, r.text
    assert {"itinerary_id": trip["itinerary_id"], "reason": "simulator unreachable"} in r.json()["skipped"]


def test_unreachable_simulator_clock_gives_503(client, monitor, trip, fake):  # noqa: F811
    _sim(client)
    monitor.clock = client.app.state.runtime.now  # the real wiring: time comes from the simulator
    fake.down = True
    r = client.post("/api/monitor/tick", json={}, headers={"X-Monitor-Token": TOKEN})
    assert r.status_code == 503
    body = r.json()["error"]
    assert body["code"] == "unavailable"
    assert {"itinerary_id": trip["itinerary_id"], "reason": "simulator unreachable"} in body["details"]["skipped"]
    r = client.get(f"/api/itineraries/{trip['itinerary_id']}/conditions")
    assert r.status_code == 503 and r.json()["error"]["code"] == "unavailable"


def test_sim_clock_drives_the_monitor(client, monitor, fake):  # noqa: F811
    _sim(client)
    monitor.clock = client.app.state.runtime.now
    fake.now = datetime(2026, 12, 18, 11, 30)
    assert monitor.clock() == datetime(2026, 12, 18, 11, 30)


def test_mode_switch_and_report(client, fake):  # noqa: F811
    assert client.get("/api/mode").json()["mode"] == "live"
    r = client.post("/api/mode", json={"mode": "sim"})
    assert r.status_code == 200 and r.json()["mode"] == "sim" and r.json()["sim_reachable"] is True
    assert client.get("/api/mode").json()["mode"] == "sim"
    fake.down = True
    r = client.post("/api/mode", json={"mode": "sim"})
    assert r.json()["sim_reachable"] is False and "warning" in r.json()
    assert client.post("/api/mode", json={"mode": "live"}).json()["mode"] == "live"
    assert client.post("/api/mode", json={"mode": "chaos"}).status_code == 422


def test_switching_mode_clears_monitor_caches(client, monitor, trip, fake):  # noqa: F811
    stored, _ = _first_day(monitor, trip)
    monitor.condition_inputs(stored)
    assert monitor._defaults is not None
    _sim(client)
    assert monitor._defaults is None


def test_weather_endpoint_reads_the_simulator_in_sim_mode(client, fake):  # noqa: F811
    _sim(client)
    fake.rain = {date(2026, 11, 3): (11, 14)}
    r = client.get("/api/weather", params={"lat": 10.08, "lon": 77.06, "day": "2026-11-03"})
    assert r.status_code == 200, r.text
    assert r.json()["provider"] == "sim" and r.json()["condition"] == "rain"
    fake.down = True
    assert client.get("/api/weather", params={"lat": 10.08, "lon": 77.06, "day": "2026-11-03"}).status_code == 503


def test_runtime_from_env(monkeypatch):
    monkeypatch.setenv("RUNTIME_MODE", "sim")
    monkeypatch.setenv("SIM_URL", "http://sim:9000/")
    monkeypatch.setenv("SIM_TIMEOUT_S", "1.5")
    state = RuntimeState.from_env()
    assert (state.mode, state.sim_url, state.sim_timeout_s) == ("sim", "http://sim:9000", 1.5)
    monkeypatch.setenv("RUNTIME_MODE", "dream")
    with pytest.raises(ValueError):
        RuntimeState.from_env()
    monkeypatch.delenv("RUNTIME_MODE")
    assert RuntimeState.from_env().mode == "live"


def test_real_http_client_turns_failure_into_sim_unavailable():
    with pytest.raises(SimUnavailable):
        SimClient("http://127.0.0.1:9", timeout=0.5).get("/sim/clock")
