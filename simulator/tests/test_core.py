from datetime import datetime, timedelta

import pytest

from simulator.clock import Clock
from simulator.events import EventLog, WorldEvent
from simulator.tracker import Stop, Traveller

from .conftest import START, FakeReal

# -- clock ---------------------------------------------------------------------


def test_clock_runs_at_real_speed_by_default():
    real = FakeReal()
    c = Clock(start=START, real=real)
    real.advance(90)
    assert c.now() == START + timedelta(seconds=90)


def test_clock_speed_60_moves_an_hour_per_real_minute():
    real = FakeReal()
    c = Clock(start=START, speed=60, real=real)
    real.advance(60)
    assert c.now() == START + timedelta(hours=1)


def test_speed_change_keeps_elapsed_time():
    real = FakeReal()
    c = Clock(start=START, real=real)
    real.advance(60)
    c.set_speed(10)
    real.advance(60)
    assert c.now() == START + timedelta(minutes=1 + 10)


def test_pause_freezes_and_resume_continues():
    real = FakeReal()
    c = Clock(start=START, speed=60, real=real)
    real.advance(10)
    c.pause()
    frozen = c.now()
    real.advance(600)
    assert c.now() == frozen and c.paused
    c.resume()
    real.advance(1)
    assert c.now() == frozen + timedelta(minutes=1)


def test_jump_and_set():
    real = FakeReal()
    c = Clock(start=START, real=real)
    c.jump(30)
    assert c.now() == START + timedelta(minutes=30)
    c.set(datetime(2026, 12, 19, 7, 0))
    assert c.now() == datetime(2026, 12, 19, 7, 0)


@pytest.mark.parametrize("bad", [0, -1, 100000])
def test_bad_speed_rejected(bad):
    with pytest.raises(ValueError):
        Clock(start=START, speed=bad)


def test_clock_dict_shape():
    d = Clock(start=START, real=FakeReal()).to_dict()
    assert d == {"now": "2026-12-18T08:00:00", "speed": 1.0, "paused": False}


# -- events --------------------------------------------------------------------


def test_event_log_is_bounded():
    log = EventLog(limit=3)
    for i in range(5):
        log.add(WorldEvent("weather", f"e{i}", START, START))
    assert [e.message for e in log.items()] == ["e2", "e3", "e4"]


def test_unknown_event_kind_rejected():
    with pytest.raises(ValueError):
        WorldEvent("meteor", "x", START, START)


# -- traveller -----------------------------------------------------------------


def _stops():
    d = START.replace(hour=0)
    t = lambda h, m=0: d + timedelta(hours=h, minutes=m)  # noqa: E731
    return [
        Stop("a", 10.0, 77.0, t(9), t(10)),
        Stop("b", 10.1, 77.1, t(10, 30), t(11, 30)),
        Stop("c", 10.2, 77.2, t(12), t(13)),
    ]


def test_punctual_traveller_follows_plan():
    tr = Traveller("it1", _stops(), "punctual")
    p = tr.position(START.replace(hour=9, minute=30))
    assert p["status"] == "at_stop" and p["poi_id"] == "a" and p["minutes_behind"] == 0
    p = tr.position(START.replace(hour=10, minute=15))
    assert p["status"] == "travelling" and p["next_poi_id"] == "b"
    assert 10.0 < p["lat"] < 10.1
    assert tr.position(START.replace(hour=14))["status"] == "finished"
    assert tr.position(START.replace(hour=7))["status"] == "not_started"


def test_lingerer_falls_behind():
    tr = Traveller("it1", _stops(), "lingerer")
    # Stays 90 min at a (until 10:30), so arrives at b at 11:00: 30 min late.
    p = tr.position(START.replace(hour=11, minute=5))
    assert p["poi_id"] == "b" and p["minutes_behind"] == 30


def test_slow_driver_and_traffic_add_delay():
    slow = Traveller("it1", _stops(), "slow_driver")
    # 30 min leg x1.5 = 45 min: arrives b at 10:45.
    assert slow.position(START.replace(hour=10, minute=50))["minutes_behind"] == 15
    punctual = Traveller("it1", _stops(), "punctual")
    jam = lambda at: 2.0  # noqa: E731
    assert punctual.position(START.replace(hour=11), jam)["minutes_behind"] == 30


def test_bad_traveller_inputs():
    with pytest.raises(ValueError):
        Traveller("x", _stops(), "teleporter")
    with pytest.raises(ValueError):
        Traveller("x", [], "punctual")
    with pytest.raises(ValueError):
        Stop.from_dict({"poi_id": "a", "lat": 0, "lon": 0, "arrival": "2026-12-18T10:00", "departure": "2026-12-18T09:00"})


# spec 5: the traveller drives along the plan's road geometry and reports heading, speed, leg index and progress

def _road_trip():
    from datetime import datetime

    from simulator.tracker import Stop, Traveller

    d = datetime(2026, 12, 19)
    a = Stop("a", 10.00, 77.00, d.replace(hour=9), d.replace(hour=9))
    # an L-shaped road: east 0.01 deg, then north 0.01 deg (straight a->b would go north-east)
    b = Stop("b", 10.01, 77.01, d.replace(hour=10), d.replace(hour=11), path=((77.0, 10.0), (77.01, 10.0), (77.01, 10.01)))
    return Traveller("t1", [a, b]), d


def test_traveller_follows_the_road_not_a_straight_line():
    t, d = _road_trip()
    quarter = t.position(d.replace(hour=9, minute=15))
    assert quarter["status"] == "travelling" and quarter["on_road"] is True
    assert abs(quarter["lat"] - 10.0) < 1e-6 and 77.004 < quarter["lon"] < 77.006  # on the east-going part
    assert abs(quarter["heading"] - 90) < 1 and quarter["leg_index"] == 0 and quarter["progress"] == 0.25
    three_q = t.position(d.replace(hour=9, minute=45))
    assert abs(three_q["lon"] - 77.01) < 1e-6 and abs(three_q["heading"]) < 1  # now heading north
    assert 2.0 < three_q["speed_kmh"] < 2.4  # about 2.2 km in an hour


def test_still_positions_have_no_heading():
    t, d = _road_trip()
    assert t.position(d.replace(hour=8))["heading"] is None
    at = t.position(d.replace(hour=10, minute=30))
    assert at["status"] == "at_stop" and at["speed_kmh"] == 0.0 and at["leg_index"] == 1

