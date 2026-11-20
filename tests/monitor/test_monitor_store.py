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
        self.proposals, self.closures, self.sql = {}, {}, []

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
            db.proposals[pid] = {"itinerary_id": cols[0], "status": cols[2], "payload": payload(cols[6]), "created": cols[7]}
            return FakeResult()

        if sql.startswith("update orbis_proposals"):
            *cols, pid = params
            if pid not in db.proposals:
                return FakeResult(rowcount=0)
            db.proposals[pid] = {"itinerary_id": cols[0], "status": cols[2], "payload": payload(cols[6]), "created": cols[7]}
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


def test_store_follows_the_itinerary_store():
    assert isinstance(make_monitor_store("memory"), InMemoryMonitorStore)
    assert isinstance(make_monitor_store("memory_fallback", "postgresql://x"), InMemoryMonitorStore)
    assert isinstance(make_monitor_store("postgres", "postgresql://x"), PostgresMonitorStore)
