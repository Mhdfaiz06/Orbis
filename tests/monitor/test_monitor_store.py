"""Monitor stores: the in-memory one, and the Postgres one against a fake connection (no live database)."""

from contextlib import contextmanager

import pytest

from backend.app.monitor.store import (
    ClosureNotFound,
    InMemoryMonitorStore,
    PostgresMonitorStore,
    ProposalNotFound,
    make_monitor_store,
)


class FakeResult:
    def __init__(self, rows=(), rowcount=1):
        self.rows, self.rowcount = list(rows), rowcount

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return self.rows


class FakeDB:
    def __init__(self):
        self.proposals, self.closures, self.resets, self.sql = {}, {}, {}, []

    def connect(self, dsn):
        assert dsn == "postgresql://fake"
        return FakeConn(self)


class FakeConn:
    def __init__(self, db):
        self.db = db

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=()):
        db = self.db
        db.sql.append(sql)
        sql = " ".join(sql.split())
        payload = lambda v: getattr(v, "obj", v)

        if sql.startswith("insert into orbis_proposals"):
            *cols, pid = params
            db.proposals[pid] = {"itinerary_id": cols[0], "status": cols[2], "source": cols[3], "payload": payload(cols[6]),
                                 "created": cols[7], "decided": cols[9]}
            return FakeResult()

        if sql.startswith("update orbis_proposals"):
            *cols, pid = params
            if pid not in db.proposals:
                return FakeResult(rowcount=0)
            db.proposals[pid] = {"itinerary_id": cols[0], "status": cols[2], "source": cols[3], "payload": payload(cols[6]),
                                 "created": cols[7], "decided": cols[9]}
            return FakeResult()

        if sql.startswith("select payload from orbis_proposals where id"):
            row = db.proposals.get(params[0])
            return FakeResult([(row["payload"],)] if row else [])

        if sql.startswith("select payload from orbis_proposals"):
            rows = sorted(db.proposals.values(), key=lambda r: r["created"])
            if "itinerary_id = %s" in sql:
                rows = [r for r in rows if r["itinerary_id"] == params[0]]
            if "status = %s" in sql:
                rows = [r for r in rows if r["status"] == params[-1]]
            return FakeResult([(r["payload"],) for r in rows])

        if sql.startswith("insert into orbis_closures"):
            db.closures[params[0]] = params
            return FakeResult()

        if sql.startswith("select id, region, poi_id"):
            rows = [r for r in db.closures.values() if not params or r[1] == params[0]]
            return FakeResult(rows)

        if sql.startswith("delete from orbis_closures"):
            return FakeResult(rowcount=1 if db.closures.pop(params[0], None) else 0)

        if sql.startswith("select status, count(*) from orbis_proposals"):
            rows = [r for r in db.proposals.values() if r["source"] == params[0] and r["status"] in ("accepted", "declined")]
            if "decided_at > %s" in sql:
                rows = [r for r in rows if r["decided"] is not None and r["decided"] > params[1]]
            counts = {}
            for r in rows:
                counts[r["status"]] = counts.get(r["status"], 0) + 1
            return FakeResult(list(counts.items()))

        if sql.startswith("insert into orbis_threshold_resets"):
            db.resets[params[0]] = params[1]
            return FakeResult()

        if sql.startswith("select kind, reset_at from orbis_threshold_resets"):
            return FakeResult(list(db.resets.items()))

        raise AssertionError(f"unexpected SQL {sql}")


def proposal(pid, status="pending", created="2026-11-03T07:00:00", itinerary="it1"):
    return {"id": pid, "itinerary_id": itinerary, "base_version": 1, "status": status, "source": "monitor_rain",
            "severity": "high", "signature": "rain:day1:a,b:10-12", "created_at": created,
            "expires_at": "2026-11-03T10:05:00", "decided_at": None, "impacts": []}


@pytest.fixture(params=["memory", "postgres"])
def store(request):
    if request.param == "memory":
        return InMemoryMonitorStore()

    db = FakeDB()
    return PostgresMonitorStore("postgresql://fake", connect=db.connect)


def test_proposal_round_trip_and_filters(store):
    store.add_proposal(proposal("p1"))
    store.add_proposal(proposal("p2", created="2026-11-03T08:00:00", itinerary="it2"))
    updated = {**proposal("p1"), "status": "declined"}
    store.update_proposal(updated)

    assert store.get_proposal("p1")["status"] == "declined"
    assert [p["id"] for p in store.list_proposals()] == ["p1", "p2"]
    assert [p["id"] for p in store.list_proposals("it2", "pending")] == ["p2"]
    assert store.list_proposals("it1", "pending") == []

    with pytest.raises(ProposalNotFound):
        store.get_proposal("nope")

    with pytest.raises(ProposalNotFound):
        store.update_proposal(proposal("nope"))


def test_closures_round_trip(store):
    closure = {"id": "c1", "region": "munnar", "poi_id": "munnar_001", "from_ts": "2026-11-03T00:00:00",
               "to_ts": "2026-11-03T23:59:00", "reason": "Landslide", "source": "manual"}
    store.add_closure(closure)

    assert store.list_closures("munnar") == [closure]
    assert store.list_closures("alleppey") == []
    store.delete_closure("c1")

    with pytest.raises(ClosureNotFound):
        store.delete_closure("c1")


def test_decision_counts_and_resets(store):
    def decided(pid, status, at, source="monitor_rain"):
        return {**proposal(pid, status), "source": source, "decided_at": at}

    store.add_proposal(decided("p1", "declined", "2026-11-03T08:00:00"))
    store.add_proposal(decided("p2", "declined", "2026-11-03T09:00:00"))
    store.add_proposal(decided("p3", "accepted", "2026-11-03T10:00:00"))
    store.add_proposal(decided("p4", "declined", "2026-11-03T10:00:00", source="monitor_closure"))
    store.add_proposal(proposal("p5"))  # pending: not a decision

    assert store.decision_counts("monitor_rain") == {"accepted": 1, "declined": 2}
    assert store.decision_counts("monitor_rain", "2026-11-03T08:00:00") == {"accepted": 1, "declined": 1}
    assert store.decision_counts("monitor_fog") == {"accepted": 0, "declined": 0}

    assert store.threshold_resets() == {}
    store.set_threshold_reset("rain", "2026-11-03T09:30:00")
    store.set_threshold_reset("rain", "2026-11-03T09:45:00")
    assert store.threshold_resets() == {"rain": "2026-11-03T09:45:00"}


def test_store_follows_the_itinerary_store():
    assert isinstance(make_monitor_store("memory"), InMemoryMonitorStore)
    assert isinstance(make_monitor_store("memory_fallback", "postgresql://x"), InMemoryMonitorStore)
    assert isinstance(make_monitor_store("postgres", "postgresql://x"), PostgresMonitorStore)
