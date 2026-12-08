"""Monitor v2 (Task Guide 2 v3, section 5). Part A: the always-on loop and GET /api/monitor/status.

The loop's single-step function is called directly; no test sleeps.
"""

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from backend.app.monitor import loop as loop_module
from backend.app.monitor.loop import MonitorLoop
from backend.app.runtime.mode import RuntimeState
from tests.backend.test_edit_api import PREFS
from tests.backend.test_runtime import FakeSim
from tests.monitor.conftest import MORNING, TOKEN, client, monitor, rain_over_two, trip  # noqa: F401 (fixtures)


class FakeReal:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


@pytest.fixture
def loop(client):  # noqa: F811
    return client.app.state.monitor_loop


# -- A. the loop step ----------------------------------------------------------------


def test_step_twice_proposes_once_and_updates_status(loop, monitor, trip):  # noqa: F811
    rain_over_two(monitor, trip["itinerary_id"])

    first = loop.step()
    assert first["checked"] == 1 and len(first["proposals_created"]) == 1 and first["error"] is None

    second = loop.step()
    assert second["proposals_created"] == []
    assert second["skipped"] == [{"itinerary_id": trip["itinerary_id"], "reason": "already proposed"}]

    s = loop.status()
    assert (s["ticks"], s["itineraries_checked"], s["proposals_created"], s["last_error"]) == (2, 1, 1, None)
    assert s["last_checked_now"] == MORNING.isoformat()


def test_step_only_checks_trips_inside_the_lookahead(loop, monitor, trip):  # noqa: F811
    assert loop.active_ids(MORNING) == [trip["itinerary_id"]]
    assert loop.active_ids(MORNING + timedelta(days=30)) == []
    assert loop.active_ids(MORNING - timedelta(days=30)) == []
    assert loop.step(now=MORNING + timedelta(days=30))["checked"] == 0


def test_loop_survives_an_exception_in_one_trip(client, loop, monitor, trip, monkeypatch):  # noqa: F811
    other = client.post("/api/plan", json={"preferences": PREFS, "region": "munnar"}).json()["itinerary"]["itinerary_id"]
    rain_over_two(monitor, trip["itinerary_id"])
    real_check = loop_module.run_check

    def flaky(service, itinerary_id, now, **kw):
        if itinerary_id == other:
            raise RuntimeError("boom")
        return real_check(service, itinerary_id, now, **kw)

    monkeypatch.setattr(loop_module, "run_check", flaky)
    out = loop.step()
    assert out["checked"] == 2
    assert len(out["proposals_created"]) == 1
    assert {"itinerary_id": other, "reason": "error: RuntimeError: boom"} in out["skipped"]
    assert "boom" in loop.status()["last_error"]
    assert loop.step()["checked"] == 2  # and the next step runs as usual


def test_unreachable_simulator_is_recorded_not_raised(client, loop, monitor, trip):  # noqa: F811
    fake = FakeSim()
    fake.down = True
    runtime = client.app.state.runtime
    runtime.client = fake
    runtime.set_mode("sim")
    monitor.clock = runtime.now

    out = loop.step()
    assert out["now"] is None and "not reachable" in out["error"]
    assert out["skipped"] == [{"itinerary_id": trip["itinerary_id"], "reason": "simulator unreachable"}]
    s = loop.status()
    assert s["mode"] == "sim" and "not reachable" in s["last_error"]


# -- status endpoint and the tick route -------------------------------------------------


def test_status_endpoint(client, monitor, trip):  # noqa: F811
    s = client.get("/api/monitor/status").json()
    assert {"running", "last_tick_at", "last_error", "itineraries_checked", "proposals_created", "mode"} <= set(s)
    assert s["running"] is False and s["autorun"] is False and s["last_tick_at"] is None and s["mode"] == "live"

    rain_over_two(monitor, trip["itinerary_id"])
    r = client.post("/api/monitor/tick", json={}, headers={"X-Monitor-Token": TOKEN})
    assert r.status_code == 200 and len(r.json()["proposals_created"]) == 1

    s = client.get("/api/monitor/status").json()
    assert s["last_trigger"] == "api" and s["proposals_created"] == 1 and s["itineraries_checked"] == 1
    assert s["seconds_since_last_tick"] is not None and s["seconds_since_last_tick"] < 60


# -- the background thread ----------------------------------------------------------------


def _empty_monitor():
    return SimpleNamespace(repository=SimpleNamespace(ids=lambda: []), clock=lambda: MORNING)


def test_autorun_false_disables_the_loop(monkeypatch):
    monkeypatch.setenv("MONITOR_AUTORUN", "false")
    loop = MonitorLoop(_empty_monitor())
    assert loop.start() is False and loop.running is False


def test_autorun_true_starts_and_stops(monkeypatch):
    monkeypatch.setenv("MONITOR_AUTORUN", "true")
    monkeypatch.setenv("MONITOR_INTERVAL_S", "3600")
    loop = MonitorLoop(_empty_monitor())
    try:
        assert loop.start() is True and loop.running is True
    finally:
        loop.stop()
    assert loop.running is False


def test_due_after_the_interval(monkeypatch):
    monkeypatch.setenv("MONITOR_INTERVAL_S", "60")
    real = FakeReal()
    loop = MonitorLoop(_empty_monitor(), real=real)
    assert loop.due() == "loop"           # never ran
    loop.step()
    real.t += 30
    assert loop.due() is None
    real.t += 30
    assert loop.due() == "loop"
    assert loop.wait_s() == 60


def test_sim_clock_jump_triggers_a_step(monkeypatch):
    monkeypatch.setenv("MONITOR_INTERVAL_S", "60")
    fake, real = FakeSim(), FakeReal()
    fake.now = datetime(2026, 12, 18, 9, 0)
    runtime = RuntimeState("sim", client=fake)
    loop = MonitorLoop(_empty_monitor(), runtime, real=real)
    loop.step()
    assert loop.due() is None             # first look at the simulator clock: baseline only
    assert loop.wait_s() == 2.0           # sim mode polls the clock every 2 s

    real.t += 2                           # speed 60: 2 real s = 2 virtual min, as expected
    fake.now += timedelta(minutes=2)
    assert loop.due() is None

    real.t += 2                           # +1 h in 2 real seconds: a jump (panel "+1 h")
    fake.now += timedelta(hours=1)
    assert loop.due() == "clock_jump"

    fake.down = True                      # unreachable simulator: no jump, no crash
    real.t += 2
    assert loop.due() is None
