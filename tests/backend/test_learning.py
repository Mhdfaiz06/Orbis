"""The learning job (Task Guide 2 v3, sections 6.3-6.4): a fixed set of 30 events with every expected number written
out, idempotence, simulated rows, the run / summary routes and scripts/simulate_trips.py."""

import importlib.util
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

import pytest

from backend.app.events.intake import take
from backend.app.events.store import InMemoryEventStore, PostgresEventStore
from learning import aggregate
from tests.monitor.conftest import TOKEN, client  # noqa: F401 (fixture)

ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 11, 30, 12, 0)  # a Monday; 2026-10-31 (trip 3) is a Saturday, exactly 30 days earlier


def _e(n, type_, install, trip, poi, ts, simulated=False, **extra):
    return {"install_id": install, "type": type_, "itinerary_id": trip, "poi_key": poi, "ts": ts,
            "simulated": simulated, "n": n, **extra}


def _leg(n, install, trip, a, b, depart, minutes, routing, simulated=False):
    return _e(n, "leg_completed", install, trip, b, depart, simulated, from_poi=a, depart_ts=depart, minutes=minutes,
              routing_minutes=routing)


NOV, OCT = "2026-11-30T", "2026-10-31T"
SIM = {"simulated": True}

EVENTS = [
    # trip t1, install i1, Monday 30 Nov (weight 1)
    _e(1, "stop_added", "i1", "t1", "a", NOV + "08:00"),
    _e(2, "stop_added", "i1", "t1", "b", NOV + "08:00"),
    _e(3, "stop_added", "i1", "t1", "c", NOV + "08:00"),
    _e(4, "stop_visited", "i1", "t1", "a", NOV + "10:00"),
    _leg(5, "i1", "t1", "a", "b", NOV + "10:30", 20, 15),        # 4th a->b sample of i1 that day: over the cap
    _e(6, "stop_visited", "i1", "t1", "b", NOV + "11:00"),
    _e(7, "stop_skipped", "i1", "t1", "c", NOV + "12:00"),
    _e(8, "proposal_declined", "i1", "t1", None, NOV + "12:30"),
    # trip t2, install i2, Monday 30 Nov
    _e(9, "stop_added", "i2", "t2", "a", NOV + "08:00"),
    _e(10, "stop_added", "i2", "t2", "b", NOV + "08:00"),
    _e(11, "stop_added", "i2", "t2", "d", NOV + "08:00"),
    _e(12, "stop_removed", "i2", "t2", "d", NOV + "08:30"),
    _e(13, "stop_visited", "i2", "t2", "a", NOV + "10:00"),
    _leg(14, "i2", "t2", "a", "b", NOV + "10:20", 30, 15),
    _e(15, "stop_visited", "i2", "t2", "b", NOV + "11:00"),
    _e(16, "proposal_accepted", "i2", "t2", None, NOV + "11:30"),
    # trip t3, install i3, Saturday 31 Oct (weight 0.5), simulated
    _e(17, "stop_added", "i3", "t3", "a", OCT + "08:00", **SIM),
    _e(18, "stop_added", "i3", "t3", "c", OCT + "08:00", **SIM),
    _e(19, "stop_visited", "i3", "t3", "a", OCT + "10:00", **SIM),
    _leg(20, "i3", "t3", "a", "c", OCT + "10:40", 1, 10, **SIM),     # under 2 min: dropped
    _leg(21, "i3", "t3", "a", "c", OCT + "10:45", 100, 10, **SIM),   # over 5x routing: dropped
    _leg(22, "i3", "t3", "a", "c", OCT + "10:50", 12, 10, **SIM),
    _e(23, "stop_visited", "i3", "t3", "c", OCT + "11:10", **SIM),
    # more a->b legs of i1 on 30 Nov: with #5 that makes 4; only the earliest 3 count
    _leg(24, "i1", "t1", "a", "b", NOV + "10:05", 24, 15),
    _leg(25, "i1", "t1", "a", "b", NOV + "10:10", 26, 15),
    _leg(26, "i1", "t1", "a", "b", NOV + "10:15", 28, 15),
    _e(27, "stop_visited", "i2", "t2", "c", NOV + "15:00"),
    _e(28, "stop_skipped", "i3", "t3", "a", OCT + "12:00", **SIM),
    _e(29, "stop_visited", "i3", "t3", "b", OCT + "12:00", **SIM),
    _e(30, "proposal_declined", "i3", "t3", None, OCT + "12:30", **SIM),
]

UPDATED = NOW.isoformat()


def _stats(poi, month, adds=0.0, removes=0.0, skips=0.0, visits=0.0):
    return {"poi_key": poi, "month": month, "adds": adds, "removes": removes, "skips": skips, "visits": visits,
            "updated_at": UPDATED}


EXPECTED = {
    "place_stats": [
        _stats("a", "2026-10-01", adds=0.5, skips=0.5, visits=0.5),
        _stats("a", "2026-11-01", adds=2.0, visits=2.0),
        _stats("b", "2026-10-01", visits=0.5),
        _stats("b", "2026-11-01", adds=2.0, visits=2.0),
        _stats("c", "2026-10-01", adds=0.5, visits=0.5),
        _stats("c", "2026-11-01", adds=1.0, skips=1.0, visits=1.0),
        _stats("d", "2026-11-01", adds=1.0, removes=1.0),
    ],
    "co_visits": [  # visited: t1 {a, b}, t2 {a, b, c}, t3 {a, b, c}
        {"poi_a": "a", "poi_b": "b", "count": 3.0, "updated_at": UPDATED},
        {"poi_a": "a", "poi_b": "c", "count": 2.0, "updated_at": UPDATED},
        {"poi_a": "b", "poi_b": "c", "count": 2.0, "updated_at": UPDATED},
    ],
    "leg_stats": [  # a->b: 24, 26, 28 (i1, capped at 3) and 30 (i2); a->c: only the 12 min leg survives
        {"from_poi": "a", "to_poi": "b", "hour_bucket": 10, "day_type": "weekday", "median": 27.0, "p90": 30.0,
         "ratio": 1.8, "n": 4},
        {"from_poi": "a", "to_poi": "c", "hour_bucket": 10, "day_type": "weekend", "median": 12.0, "p90": 12.0,
         "ratio": 1.2, "n": 1},
    ],
    "place_peak": [
        {"poi_key": "a", "weekday": 0, "hour": 10, "level": 1.0, "n": 2},
        {"poi_key": "a", "weekday": 5, "hour": 10, "level": 0.5, "n": 1},
        {"poi_key": "b", "weekday": 0, "hour": 11, "level": 1.0, "n": 2},
        {"poi_key": "b", "weekday": 5, "hour": 12, "level": 0.5, "n": 1},
        {"poi_key": "c", "weekday": 0, "hour": 15, "level": 1.0, "n": 1},
        {"poi_key": "c", "weekday": 5, "hour": 11, "level": 1.0, "n": 1},
    ],
}


@pytest.fixture
def store():
    s = InMemoryEventStore()
    intake = take(EVENTS, simulated_default=False)
    assert len(intake.events) == 30 and len(intake.legs) == 8 and intake.skipped == []
    s.add_events(intake.events, intake.legs)
    return s


def test_thirty_events_give_the_known_numbers(store):
    result = aggregate.run(store, now=NOW)
    assert store.stats() == EXPECTED
    assert result["rows"] == {"place_stats": 7, "co_visits": 3, "leg_stats": 2, "place_peak": 6}
    assert result["events"] == 30 and result["ran_at"] == UPDATED


def test_running_twice_gives_the_same_tables(store):
    aggregate.run(store, now=NOW)
    first = store.stats()
    aggregate.run(store, now=NOW)
    assert store.stats() == first == EXPECTED


def test_simulated_rows_are_counted_and_flagged(store):
    result = aggregate.run(store, now=NOW)
    assert result["simulated_events"] == 10
    events = store.list_events()
    assert {e["itinerary_id"] for e in events if e["simulated"]} == {"t3"}
    assert [leg["simulated"] for leg in store.list_legs() if leg["to_poi"] == "c"] == [True, True, True]
    s = aggregate.summary(store)
    assert (s["trips"], s["events"], s["simulated_share"]) == (3, 30, 0.3333)
    assert s["last_run"]["simulated_events"] == 10


def test_job_on_thirty_events_is_fast(store):
    started = time.perf_counter()
    result = aggregate.run(store, now=NOW)
    assert time.perf_counter() - started < 2.0 and result["took_ms"] < 2000


def test_decay_halves_every_thirty_days():
    assert aggregate.weight(datetime(2026, 11, 30, 23, 59), NOW) == 1.0
    assert aggregate.weight(datetime(2026, 10, 31, 0, 1), NOW) == 0.5
    assert aggregate.weight(datetime(2026, 10, 1), NOW) == 0.25


# -- routes and the simulate_trips script ---------------------------------------------------------


def _simulate_trips():
    spec = importlib.util.spec_from_file_location("simulate_trips", ROOT / "scripts" / "simulate_trips.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_run_needs_the_monitor_token(client):  # noqa: F811
    assert client.post("/api/learning/run").status_code == 401
    r = client.post("/api/learning/run", headers={"X-Monitor-Token": TOKEN})
    assert r.status_code == 200
    body = r.json()
    assert body["rows"] == {"place_stats": 0, "co_visits": 0, "leg_stats": 0, "place_peak": 0}
    assert isinstance(body["took_ms"], int)


def test_summary_after_simulate_trips_is_all_simulated(client):  # noqa: F811
    assert client.get("/api/learning/summary").json() == {"trips": 0, "events": 0, "simulated_share": 0.0,
                                                          "last_run": None}
    sim = _simulate_trips()
    events = sim.simulate(trips=20, seed=3, start=datetime(2026, 11, 1))
    assert all(e["simulated"] for e in events) and len({e["itinerary_id"] for e in events}) == 20
    sent = sim.send(events, "", client)
    assert sent == {"events": len(events), "accepted": len(events), "skipped": 0}

    run = client.post("/api/learning/run", headers={"X-Monitor-Token": TOKEN}).json()
    assert run["simulated_events"] == run["events"] == len(events) and run["rows"]["place_stats"] > 0
    s = client.get("/api/learning/summary").json()
    assert s["simulated_share"] == 1.0 and s["trips"] == 20 and s["events"] == len(events)
    assert s["last_run"]["rows"] == run["rows"]


def test_module_entry_point_runs(monkeypatch, capsys):
    monkeypatch.setenv("ITINERARY_STORE", "memory")
    assert aggregate.main([]) == 0
    assert '"place_stats": 0' in capsys.readouterr().out


# -- Postgres store against a fake connection ---------------------------------------------------


class FakeConn:
    def __init__(self, log):
        self.log = log

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    @contextmanager
    def transaction(self):
        self.log.append(("begin", ()))
        yield
        self.log.append(("commit", ()))

    def execute(self, sql, params=()):
        self.log.append((" ".join(sql.split()), params))
        return self


def test_postgres_replace_swaps_every_table_in_one_transaction(store):
    log = []
    pg = PostgresEventStore("postgresql://fake", connect=lambda dsn: FakeConn(log))
    tables = aggregate.compute(store.list_events(), store.list_legs(), NOW)
    pg.replace_stats(tables, {"ran_at": UPDATED, "took_ms": 3, "rows": {}, "events": 30, "simulated_events": 10})
    statements = [sql for sql, _ in log]
    assert statements[0] == "begin" and statements[-1] == "commit"
    assert [s for s in statements if s.startswith("delete")] == [
        "delete from place_stats", "delete from co_visits", "delete from leg_stats", "delete from place_peak"]
    inserts = [s.split(" (")[0] for s in statements if s.startswith("insert")]
    assert inserts.count("insert into place_stats") == 7 and inserts[-1] == "insert into learning_runs"
    month = next(p for s, p in log if s.startswith("insert into place_stats"))[1]
    assert month.isoformat() == "2026-10-01"  # a real date for the date column
