"""Monitor v2 (Task Guide 2 v3, section 5): A the always-on loop and GET /api/monitor/status, B the decision score,
D failure handling.

The loop's single-step function is called directly; no test sleeps.
"""

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from backend.app.conditions.models import Forecast
from backend.app.conditions.weather import WeatherFetchError
from backend.app.monitor import config as monitor_config
from backend.app.monitor import loop as loop_module
from backend.app.monitor.decision import cost_terms, score
from backend.app.monitor.impact import ConditionSnapshot, Impact, ImpactGroup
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


# -- B. the decision score -------------------------------------------------------------

from backend.app.conditions.models import HourForecast  # noqa: E402
from backend.app.scheduling.models import VisitStatus  # noqa: E402

DAY = datetime(2026, 11, 3)


def _stored(*poi_ids, completed=()):
    visits = [SimpleNamespace(poi=SimpleNamespace(id=p), status=VisitStatus.COMPLETED if p in completed else VisitStatus.PLANNED)
              for p in poi_ids]
    return SimpleNamespace(itinerary=SimpleNamespace(daily_routes={1: SimpleNamespace(visits=visits)}))


def _rain_snapshot(pop):
    hours = [HourForecast(at=DAY.replace(hour=h), pop=pop if 11 <= h < 14 else 0, mm=1.0 if 11 <= h < 14 else 0.0)
             for h in range(24)]
    return ConditionSnapshot(forecast=Forecast(hours=hours))


def _impact(kind, poi, severity, h0=11, h1=14):
    return Impact(kind, poi, 1, severity, f"{kind} at {poi}", (DAY.replace(hour=h0), DAY.replace(hour=h1)), poi)


def _group(*impacts):
    return [ImpactGroup(1, impacts[0].kind, list(impacts), impacts[0].window)]


def _moved(poi, a, b):
    return {"action": "moved", "day": 1, "poi_id": poi, "name": poi, "from": a, "to": b, "detail": ""}


def test_cost_terms_from_changes():
    changes = [_moved("a", "09:00", "10:30"), _moved("b", "11:00", "11:20"),
               {"action": "removed", "poi_id": "c", "from": "12:00", "to": None},
               {"action": "removed", "poi_id": "d", "from": "13:00", "to": None},
               {"action": "added", "poi_id": "d", "from": None, "to": "16:00"}]
    assert cost_terms(changes) == {"moved": 2, "dropped": 1, "shift_minutes": 90}


def test_formula_numbers():
    # B = medium (2) x rain 2.0 x 90% = 3.6 ; C = 0.5 x 1 moved + 1.0 x 0 dropped + 0.5 x 60/60 = 1.0
    s = score(_group(_impact("rain", "a", "medium")), [_moved("a", "11:00", "12:00")], _rain_snapshot(90), _stored("a"))
    assert (s.benefit, s.cost, s.net, s.threshold, s.propose) == (3.6, 1.0, 2.6, 1.0, True)
    assert "rain (90% chance) at 1 stop" in s.decision_reason


def test_low_rain_at_one_stop_is_skipped():
    s = score(_group(_impact("rain", "a", "low")), [_moved("a", "11:00", "11:30"), _moved("b", "12:00", "12:30")],
              _rain_snapshot(60), _stored("a", "b"))
    # B = 1 x 2.0 x 0.6 = 1.2 ; C = 0.5 x 2 + 0.5 x 30/60 = 1.25 ; net -0.05 < 1.0
    assert s.propose is False and s.decision_reason.startswith("Not worth it")


EXPENSIVE = ([_moved(p, "09:00", "15:00") for p in "bcdefgh"]
             + [{"action": "removed", "poi_id": p, "from": "11:00", "to": None} for p in "ijklm"])
# B = 3 x 3.0 = 9 ; C = 0.5 x 7 + 1.0 x 5 + 0.5 x 360/60 = 11.5 ; net -2.5


def test_high_closure_of_a_planned_stop_is_always_proposed():
    s = score(_group(_impact("closure", "a", "high")), EXPENSIVE, None, _stored(*"abcdefghijklm"))
    assert (s.benefit, s.cost) == (9.0, 11.5)
    assert s.net < s.threshold and s.propose is True and "always proposed" in s.decision_reason


def test_closure_of_a_completed_stop_is_scored_normally():
    s = score(_group(_impact("closure", "a", "high")), EXPENSIVE, None, _stored(*"abcdefghijklm", completed={"a"}))
    assert s.propose is False


def test_threshold_from_env(monkeypatch):
    monkeypatch.setenv("MONITOR_THRESHOLD", "3")
    s = score(_group(_impact("rain", "a", "medium")), [_moved("a", "11:00", "12:00")], _rain_snapshot(90), _stored("a"))
    assert s.threshold == 3.0 and s.propose is False


def test_proposal_carries_benefit_cost_and_why_now(client, monitor, trip):  # noqa: F811
    rain_over_two(monitor, trip["itinerary_id"])
    assert len(client.post("/api/monitor/tick", json={}, headers={"X-Monitor-Token": TOKEN}).json()["proposals_created"]) == 1
    (p,) = client.get("/api/proposals", params={"itinerary_id": trip["itinerary_id"], "status": "pending"}).json()
    assert p["benefit"] > 0 and p["cost"] >= 0 and p["benefit"] - p["cost"] >= 1.0
    assert "outweighs the change" in p["decision_reason"]
    assert "Why now: " in p["explanation"]


def test_not_worth_it_is_recorded_with_its_score_and_not_replanned(client, loop, monitor, trip, monkeypatch):  # noqa: F811
    monkeypatch.setenv("MONITOR_THRESHOLD", "100")
    rain_over_two(monitor, trip["itinerary_id"])
    out = loop.step()
    assert out["proposals_created"] == []
    (skip,) = out["skipped"]
    assert skip["reason"].startswith("not worth it: benefit ") and "< 100" in skip["reason"]
    assert any(w.startswith(f"{trip['itinerary_id']}: Not worth it") for w in out["warnings"])

    calls = []
    real_propose = monitor.propose
    monkeypatch.setattr(monitor, "propose", lambda *a, **k: calls.append(1) or real_propose(*a, **k))
    again = loop.step()
    assert again["skipped"][0]["reason"] == skip["reason"] and calls == []  # remembered, not replanned

    monkeypatch.setenv("MONITOR_THRESHOLD", "1")  # a lower threshold scores it again and proposes
    assert len(loop.step()["proposals_created"]) == 1


def test_closure_proposes_even_with_a_high_threshold(client, loop, monitor, trip, monkeypatch):  # noqa: F811
    monkeypatch.setenv("MONITOR_THRESHOLD", "100")
    stop, day = trip["days"][0]["visits"][1], trip["days"][0]["date"]
    client.post("/api/conditions/closures", json={"poi_id": stop["poi_id"], "from": f"{day}T00:00",
                                                  "to": f"{day}T23:59", "reason": "Road blocked"})
    out = loop.step()
    assert len(out["proposals_created"]) == 1
    (p,) = client.get("/api/proposals", params={"status": "pending"}).json()
    assert p["source"] == "monitor_closure" and "always proposed" in p["decision_reason"]


# -- C. learning from decisions (T7) ---------------------------------------------------------


def _decide(monitor, declined=0, accepted=0, source="monitor_rain", at=MORNING - timedelta(hours=1)):  # noqa: F811
    """Store decided proposals of one source directly (decisions on other itineraries count too)."""

    for n, status in enumerate(["declined"] * declined + ["accepted"] * accepted):
        monitor.store.add_proposal({
            "id": f"p_{source}_{len(monitor.store.list_proposals())}", "itinerary_id": f"other_{n}",
            "base_version": 1, "status": status, "source": source, "severity": "high", "signature": f"sig{n}",
            "created_at": (at - timedelta(minutes=5)).isoformat(), "expires_at": None,
            "decided_at": at.isoformat(), "impacts": []})


def test_four_decisions_leave_the_threshold_alone(monitor):  # noqa: F811
    _decide(monitor, declined=4)
    assert monitor.decision_stats("rain") == {"accepted": 0, "declined": 4}
    assert monitor.threshold_for("rain") == 1.0


def test_five_rain_declines_double_the_rain_threshold_only(monitor):  # noqa: F811
    _decide(monitor, declined=5)
    assert monitor.threshold_for("rain") == 2.0  # 1.0 x (1 + 5/5)
    assert monitor.threshold_for("closure") == 1.0
    assert monitor.decision_stats("closure") == {"accepted": 0, "declined": 0}


def test_four_declined_and_one_accepted(monitor):  # noqa: F811
    _decide(monitor, declined=4, accepted=1)
    assert monitor.threshold_for("rain") == 1.8  # 1.0 x (1 + 4/5)


def test_learned_threshold_scales_the_base(monitor, monkeypatch):  # noqa: F811
    monkeypatch.setenv("MONITOR_THRESHOLD", "1.5")
    _decide(monitor, declined=2, accepted=4)
    assert monitor.threshold_for("rain") == 2.0  # 1.5 x (1 + 2/6)


def test_reset_brings_the_threshold_back_and_status_shows_it(client, monitor):  # noqa: F811
    _decide(monitor, declined=4, accepted=1)
    _decide(monitor, declined=5, source="monitor_fog")
    s = client.get("/api/monitor/status").json()
    assert set(s["thresholds"]) == set(monitor_config.KIND_WEIGHTS)
    assert s["thresholds"]["rain"] == 1.8 and s["thresholds"]["fog"] == 2.0 and s["thresholds"]["closure"] == 1.0
    assert s["decisions"]["rain"] == {"accepted": 1, "declined": 4}

    assert client.post("/api/monitor/thresholds/reset", json={"kind": "rain"}).status_code == 401
    assert client.post("/api/monitor/thresholds/reset", json={"kind": "snow"},
                       headers={"X-Monitor-Token": TOKEN}).status_code == 422

    r = client.post("/api/monitor/thresholds/reset", json={"kind": "rain"}, headers={"X-Monitor-Token": TOKEN})
    assert r.status_code == 200 and r.json()["reset"] == ["rain"] and r.json()["thresholds"]["rain"] == 1.0
    s = client.get("/api/monitor/status").json()
    assert s["thresholds"]["rain"] == 1.0 and s["decisions"]["rain"] == {"accepted": 0, "declined": 0}
    assert s["thresholds"]["fog"] == 2.0  # other kinds keep counting

    r = client.post("/api/monitor/thresholds/reset", json={}, headers={"X-Monitor-Token": TOKEN})
    assert sorted(r.json()["reset"]) == sorted(monitor_config.KIND_WEIGHTS)
    assert client.get("/api/monitor/status").json()["thresholds"]["fog"] == 1.0

    _decide(monitor, declined=5, at=MORNING + timedelta(hours=1))  # decisions after the reset count again
    assert client.get("/api/monitor/status").json()["thresholds"]["rain"] == 2.0


def test_learned_threshold_in_the_score(monitor):  # noqa: F811
    # B = medium (2) x rain 2.0 x 60% = 2.4 ; C = 0.5 x 1 moved + 0.5 x 60/60 = 1.0 ; net 1.4
    args = (_group(_impact("rain", "a", "medium")), [_moved("a", "11:00", "12:00")], _rain_snapshot(60), _stored("a"))
    assert score(*args, threshold_for=monitor.threshold_for).propose is True  # 1.4 >= 1.0
    _decide(monitor, declined=5)
    s = score(*args, threshold_for=monitor.threshold_for)
    assert s.threshold == 2.0 and s.propose is False and s.decision_reason.startswith("Not worth it")


def test_five_declines_turn_a_passing_rain_proposal_into_not_worth_it(loop, monitor, trip, monkeypatch):  # noqa: F811
    """End to end through the loop. The rain fixture nets about 5, above a doubled 1.0 too, so the base threshold here
    is 3: the proposal passes at 3, and after five declines the learned 6 stops it."""

    from backend.app.monitor.graph import run_check

    monkeypatch.setenv("MONITOR_THRESHOLD", "3")
    rain_over_two(monitor, trip["itinerary_id"])
    before = run_check(monitor, trip["itinerary_id"], MORNING, dry_run=True)
    assert before["proposal"] is not None and before["score"]["threshold"] == 3.0
    assert 3.0 <= before["score"]["net"] < 6.0

    _decide(monitor, declined=5)
    out = loop.step()
    assert out["proposals_created"] == []
    (skip,) = out["skipped"]
    assert skip["reason"].startswith("not worth it: ") and skip["reason"].endswith("< 6")
    assert loop.status()["thresholds"]["rain"] == 6.0


# -- E. closing-soon and predicted-delay triggers (T9) ----------------------------------------

from backend.app.monitor.graph import run_check  # noqa: E402
from backend.app.monitor.traffic import WEEKDAYS, closing_time  # noqa: E402
from backend.app.monitor.triggers import PredictedDelayImpact, closing_soon, predicted_delay  # noqa: E402

CLOSES = DAY.replace(hour=17)


def _one_stop(minutes_before_close):
    arrival = CLOSES - timedelta(minutes=minutes_before_close)
    visit = SimpleNamespace(poi=SimpleNamespace(id="a", name="Tea Museum"), status=VisitStatus.PLANNED,
                            arrival_time=arrival, departure_time=arrival + timedelta(minutes=20))
    itinerary = SimpleNamespace(daily_routes={1: SimpleNamespace(visits=[visit])})
    snapshot = ConditionSnapshot(forecast=Forecast(),
                                 metas={"a": {"opening_hours": {WEEKDAYS[DAY.weekday()]: [["09:00", "17:00"]]}}})
    return itinerary, snapshot


def test_closing_soon_fires_at_40_minutes_not_at_50():
    morning, horizon = DAY.replace(hour=7), DAY.replace(hour=23)
    (impact,) = closing_soon(*_one_stop(40), morning, horizon)
    assert (impact.kind, impact.severity, impact.poi_id) == ("delay", "medium", "a")
    assert impact.detail == "Arriving 16:20, 40 min before Tea Museum closes at 17:00"
    assert closing_soon(*_one_stop(50), morning, horizon) == []
    assert closing_soon(*_one_stop(45), morning, horizon) != []          # the limit itself counts
    assert closing_soon(*_one_stop(70), morning, horizon, minutes_behind=30) != []  # 30 min late: 40 left
    assert closing_soon(*_one_stop(40), DAY.replace(hour=17), horizon) == []        # already past


def _reading(at, behind, poi_id, eta=None):
    r = {"itinerary_id": "x", "at": at.isoformat(), "status": "travelling", "next_poi_id": poi_id,
         "minutes_behind": behind}
    if eta is not None:
        r["eta_next"] = eta.isoformat()
    return r


def test_predicted_delay_needs_a_rising_lateness_and_a_missed_closing():
    itinerary, snapshot = _one_stop(30)  # planned 16:30, closes 17:00
    t = DAY.replace(hour=15)
    rising_late = [_reading(t, 10, "a"), _reading(t + timedelta(minutes=5), 40, "a")]
    (impact,) = predicted_delay(itinerary, snapshot, rising_late, t)
    assert isinstance(impact, PredictedDelayImpact) and (impact.kind, impact.severity) == ("delay", "high")
    assert impact.detail.startswith("Running 40 min behind") and "after it closes at 17:00" in impact.detail
    assert impact.delay == {"day": 1, "minutes": 40, "from_time": "15:00"}

    assert predicted_delay(itinerary, snapshot, [_reading(t, 40, "a"), _reading(t, 40, "a")], t) == []  # not rising
    assert predicted_delay(itinerary, snapshot, [_reading(t, 5, "a"), _reading(t, 20, "a")], t) == []   # still open
    assert predicted_delay(itinerary, snapshot, rising_late[-1:], t) == []                              # one reading
    assert predicted_delay(itinerary, snapshot, [], t) == []                                            # no position
    eta = [_reading(t, 1, "a"), _reading(t, 2, "a", eta=CLOSES + timedelta(minutes=5))]
    assert len(predicted_delay(itinerary, snapshot, eta, t)) == 1  # the simulator's ETA wins over the planned time


def _last_stop_with_hours(monitor, stored):  # noqa: F811
    _, _, metas, _ = monitor.condition_inputs(stored)
    visits = stored.itinerary.daily_routes[1].visits
    stop = next(v for v in reversed(visits) if closing_time(metas.get(v.poi.id), v.arrival_time))
    return stop, closing_time(metas[stop.poi.id], stop.arrival_time)


def test_predicted_delay_from_a_rising_sim_position(client, monitor, trip):  # noqa: F811
    from tests.backend.test_runtime import FakeSim

    fake = FakeSim()
    client.app.state.runtime.client = fake
    client.app.state.runtime.set_mode("sim")
    iid = trip["itinerary_id"]
    stored = monitor.repository.get(iid)
    stop, closes = _last_stop_with_hours(monitor, stored)
    snap = monitor.snapshot(stored, MORNING)

    fake.position = None  # no traveller: the trigger does nothing
    assert monitor.trigger_impacts(stored, snap, MORNING) == ([], [])

    fake.position = _reading(MORNING, 10, stop.poi.id, eta=closes - timedelta(minutes=50))
    assert monitor.trigger_impacts(stored, snap, MORNING)[0] == []  # one reading is not a trend
    fake.position = _reading(MORNING + timedelta(minutes=2), 40, stop.poi.id, eta=closes + timedelta(minutes=20))
    impacts, _ = monitor.trigger_impacts(stored, snap, MORNING)
    assert [(i.kind, i.poi_id, i.severity) for i in impacts] == [("delay", stop.poi.id, "high")]

    state = run_check(monitor, iid, MORNING, dry_run=True)  # the same reading again: still rising, still predicted
    assert [i.poi_id for g in state["groups"] for i in g.impacts] == [stop.poi.id]
    assert state["score"] is not None and state["score"]["kind"] == "delay"
    if state["proposal"] is not None:
        assert state["proposal"]["reason"].startswith("Running 40 min behind")


def test_live_phone_positions_are_a_stub(client, monitor, trip):  # noqa: F811
    stored = monitor.repository.get(trip["itinerary_id"])
    assert client.app.state.runtime.positions().latest(trip["itinerary_id"]) is None
    assert monitor.trigger_impacts(stored, monitor.snapshot(stored, MORNING), MORNING) == ([], [])


# -- D. failure handling -------------------------------------------------------------------


def test_stale_forecast_skips_the_check(loop, monitor, trip):  # noqa: F811
    def stale(stored, dates, today):
        f = Forecast()
        f.fetched_at = monitor_config.local_now() - timedelta(hours=4)
        return f

    monitor.forecast_provider = stale
    out = loop.step()
    assert out["skipped"][0]["reason"].startswith("forecast unavailable: Forecast is stale")
    assert any("stale" in w for w in out["warnings"])
    assert "stale" in loop.status()["last_error"]


def test_forecast_port_failure_skips_the_check(client, loop, monitor, trip):  # noqa: F811
    def broken(stored, dates, today):
        raise WeatherFetchError("Open-Meteo request failed: timeout")

    monitor.forecast_provider = broken
    out = loop.step()
    assert out["skipped"] == [{"itinerary_id": trip["itinerary_id"],
                               "reason": "forecast unavailable: Forecast unavailable: Open-Meteo request failed: timeout"}]
    assert "Open-Meteo" in loop.status()["last_error"]
    r = client.post(f"/api/itineraries/{trip['itinerary_id']}/check")
    assert r.status_code == 503 and r.json()["error"]["code"] == "unavailable"


def test_fresh_forecast_is_used(loop, monitor, trip):  # noqa: F811
    def fresh(stored, dates, today):
        f = Forecast()
        f.fetched_at = monitor_config.local_now() - timedelta(minutes=30)
        return f

    monitor.forecast_provider = fresh
    assert loop.step()["skipped"][0]["reason"] == "no impact"


def test_two_triggers_on_one_stop_make_one_proposal(client, loop, monitor, trip):  # noqa: F811
    """Rain on a stop, then the traveller reports a delay over the same stops: one pending proposal, and the loop does
    not replace the traveller's delay proposal with the rain one again (they never take turns)."""

    iid = trip["itinerary_id"]
    (_, hit) = rain_over_two(monitor, iid)
    rained = next(d for d in trip["days"] for v in d["visits"] if v["poi_id"] == hit[0])

    def pending():
        return client.get("/api/proposals", params={"itinerary_id": iid, "status": "pending"}).json()

    assert len(loop.step()["proposals_created"]) == 1
    assert [p["source"] for p in pending()] == ["monitor_rain"]

    first = rained["visits"][0]
    r = client.post(f"/api/itineraries/{iid}/delay", json={"minutes": 40, "from_time": first["arrival"], "day": rained["day"]})
    assert r.status_code == 200 and r.json()["status"] == "proposal"
    assert [p["source"] for p in pending()] == ["user_delay"]

    for _ in range(2):  # the next loop steps keep the one pending proposal
        out = loop.step()
        assert out["proposals_created"] == []
        assert out["skipped"][0]["reason"].startswith("already proposed")
        assert [p["source"] for p in pending()] == ["user_delay"]


def test_proposal_for_a_changed_trip_is_stale_at_accept(client, loop, monitor, trip):  # noqa: F811
    iid = trip["itinerary_id"]
    rain_over_two(monitor, iid)
    (pid,) = loop.step()["proposals_created"]
    first = trip["days"][0]["visits"][0]
    applied = client.post(f"/api/itineraries/{iid}/delay",
                          json={"minutes": 20, "from_time": first["arrival"], "day": 1, "commit": True}).json()
    assert applied["version"] == 2

    r = client.post(f"/api/proposals/{pid}/accept", json={"base_version": 1})
    assert r.status_code == 409
    statuses = {p["id"]: p["status"] for p in client.get("/api/proposals", params={"itinerary_id": iid}).json()}
    assert statuses[pid] == "superseded"
