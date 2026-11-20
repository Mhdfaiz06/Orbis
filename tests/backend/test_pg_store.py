"""Postgres itinerary repository, offline: a fake connection that answers the repository's own SQL.

This checks the repository logic (version chain, stale writes, assets, stops rows, fallback) and the
DDL file. It does NOT prove the SQL runs on a real Postgres; see PROGRESS.md for the live check.
"""

import json
import logging
import re
from contextlib import contextmanager
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

from backend.app.main import create_app
from backend.app.services.itinerary_store import InMemoryItineraryRepository, VersionConflict
from backend.app.services.pg_store import (
    SCHEMA_FILE,
    PostgresItineraryRepository,
    make_repository,
    stop_rows,
)

from .test_edit_api import PREFS

ROOT = Path(__file__).resolve().parents[2]


def _plain(value):
    value = getattr(value, "obj", value)
    return json.loads(json.dumps(value, default=str)) if isinstance(value, (dict, list)) else value


class FakeResult:
    def __init__(self, rows):
        self.rows = rows

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return self.rows


class FakePG:
    """Tables shared across connections, like one database."""

    def __init__(self, tables=("orbis_itineraries", "orbis_itinerary_assets", "orbis_itinerary_stops")):
        self.tables = set(tables)
        self.itineraries = {}
        self.assets = {}
        self.stops = []
        self.statements = []

    def connect(self, dsn):
        assert dsn == "postgresql://fake"
        return FakeConnection(self)


class FakeConnection:
    def __init__(self, db):
        self.db = db

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    @contextmanager
    def transaction(self):
        yield

    @contextmanager
    def cursor(self):
        yield self

    def executemany(self, sql, rows):
        assert sql.startswith("insert into orbis_itinerary_stops")
        self.db.stops.extend(rows)

    def execute(self, sql, params=()):
        db = self.db
        db.statements.append(sql)
        sql = " ".join(sql.split())

        if sql.startswith("select to_regclass"):
            name = params[0].split(".")[1]
            return FakeResult([(name if name in db.tables else None,)])

        if sql.startswith("select pg_advisory_xact_lock"):
            return FakeResult([(None,)])

        if sql.startswith("select max(version)"):
            versions = [v for (i, v) in db.itineraries if i == params[0]]
            return FakeResult([(max(versions) if versions else None,)])

        if sql.startswith("insert into orbis_itineraries"):
            iid, version, parent, trip, region, source, summary, payload, created = params
            assert (iid, version) not in db.itineraries, "primary key violation"
            db.itineraries[(iid, version)] = {"parent": parent, "source": source, "summary": summary,
                                              "payload": _plain(payload), "created_at": created}
            return FakeResult([])

        if sql.startswith("insert into orbis_itinerary_assets"):
            db.assets[params[0]] = tuple(_plain(p) for p in params[1:])
            return FakeResult([])

        if sql.startswith("select matrix, routing"):
            row = db.assets.get(params[0])
            return FakeResult([row] if row else [])

        if sql.startswith("select payload"):
            rows = sorted(((v, r) for (i, v), r in db.itineraries.items() if i == params[0]), key=lambda x: x[0])

            if "and version" in sql:
                rows = [x for x in rows if x[0] == params[1]]
            else:
                rows = rows[-1:]

            return FakeResult([(r["payload"],) for _, r in rows])

        if sql.startswith("select version, parent_version"):
            rows = sorted((v, r) for (i, v), r in db.itineraries.items() if i == params[0])
            return FakeResult([(v, r["parent"], r["created_at"], r["source"], r["summary"]) for v, r in rows])

        if sql.startswith("select version, created_at"):
            rows = sorted((v, r) for (i, v), r in db.itineraries.items() if i == params[0])
            return FakeResult([(v, r["created_at"]) for v, r in rows[-1:]])

        raise AssertionError(f"Unexpected SQL: {sql}")


@pytest.fixture
def fake_db(monkeypatch):
    db = FakePG()
    monkeypatch.setattr(psycopg, "connect", db.connect)
    return db


@pytest.fixture
def pg_client(monkeypatch, fake_db):
    monkeypatch.setenv("RECOMMENDER_MODE", "canned")
    monkeypatch.setenv("WEATHER_MODE", "mock")
    monkeypatch.setenv("ORBIS_DATA_DIR", str(ROOT / "data"))
    monkeypatch.delenv("POI_DATA_FILE", raising=False)
    monkeypatch.setenv("ALNS_ITERATIONS", "30")
    monkeypatch.setenv("ITINERARY_STORE", "postgres")
    monkeypatch.setenv("DATABASE_URL", "postgresql://fake")

    def start():
        return TestClient(create_app())

    return start


def test_plan_edit_and_versions_survive_a_restart(pg_client, fake_db):
    with pg_client() as client:
        assert client.get("/api/health").json()["itinerary_store"] == "postgres"
        trip = client.post("/api/plan", json={"preferences": PREFS, "region": "munnar"}).json()["itinerary"]
        iid = trip["itinerary_id"]
        stop = trip["days"][0]["visits"][0]
        edited = client.post(f"/api/itineraries/{iid}/edit", json={
            "base_version": 1, "op": "remove_stop", "day": 1, "poi_id": stop["poi_id"], "reason": "been_there"})
        assert edited.status_code == 200 and edited.json()["status"] == "applied"

    with pg_client() as client:
        head = client.get(f"/api/itineraries/{iid}").json()
        v1 = client.get(f"/api/itineraries/{iid}", params={"version": 1}).json()

        assert head["version"] == 2 and stop["poi_id"] not in {v["poi_id"] for d in head["days"] for v in d["visits"]}
        assert v1["days"] == trip["days"]
        assert [v["source"] for v in client.get(f"/api/itineraries/{iid}/versions").json()] == ["plan", "user_edit"]
        assert client.app.state.planner.repository.get(iid).rejected == {stop["poi_id"]}

        undo = client.post(f"/api/itineraries/{iid}/undo", json={"base_version": 2})
        assert undo.status_code == 200 and undo.json()["itinerary"]["days"] == trip["days"]

    assert len(fake_db.assets) == 1
    assert {row[1] for row in fake_db.stops} == {1, 2, 3}


def test_stale_write_is_refused(fake_db, monkeypatch):
    repo = PostgresItineraryRepository("postgresql://fake")
    stored = _plan_one(repo, monkeypatch)
    stale = repo.get(stored.itinerary_id)
    repo.save(repo.get(stored.itinerary_id), source="user_edit", summary="first")

    with pytest.raises(VersionConflict) as caught:
        repo.save(stale, source="user_edit", summary="second")

    assert caught.value.head_version == 2
    assert [v["version"] for v in repo.versions(stored.itinerary_id)] == [1, 2]


def test_stop_rows_carry_the_local_offset(fake_db, monkeypatch):
    repo = PostgresItineraryRepository("postgresql://fake")
    stored = _plan_one(repo, monkeypatch)
    rows = stop_rows(stored)

    assert rows and all(r[5].utcoffset().total_seconds() == 5.5 * 3600 for r in rows)
    assert [r[3] for r in rows if r[2] == 1] == list(range(len(stored.itinerary.daily_routes[1].visits)))


def _plan_one(repo, monkeypatch):
    from backend.app.config import get_settings
    from backend.app.services.planner import PlannerService
    from recommender.models import UserPreferences

    monkeypatch.setenv("RECOMMENDER_MODE", "canned")
    monkeypatch.setenv("ORBIS_DATA_DIR", str(ROOT / "data"))
    monkeypatch.delenv("POI_DATA_FILE", raising=False)
    monkeypatch.setenv("ALNS_ITERATIONS", "20")
    planner = PlannerService(get_settings(), repo)
    return planner.plan(UserPreferences(**{**PREFS, "number_of_days": 1}), "munnar").stored


# fallback

def test_memory_is_the_default(monkeypatch):
    monkeypatch.delenv("ITINERARY_STORE", raising=False)
    repo, kind, reason = make_repository()
    assert isinstance(repo, InMemoryItineraryRepository) and kind == "memory" and reason is None


def test_unknown_store_is_rejected():
    with pytest.raises(ValueError):
        make_repository("mongo")


def test_missing_database_url_falls_back_with_a_warning(monkeypatch, caplog):
    monkeypatch.delenv("DATABASE_URL", raising=False)

    with caplog.at_level(logging.WARNING):
        repo, kind, reason = make_repository("postgres")

    assert isinstance(repo, InMemoryItineraryRepository) and kind == "memory_fallback"
    assert "DATABASE_URL" in reason and "falling back" in caplog.text


def test_unreachable_database_falls_back_without_leaking_the_url(caplog):
    secret = "postgresql://user:s3cret-pass@db.example:5432/postgres"

    def refuse(dsn):
        raise psycopg.OperationalError("connection refused")

    with caplog.at_level(logging.WARNING):
        repo, kind, reason = make_repository("postgres", secret, connect=refuse)

    assert kind == "memory_fallback" and "OperationalError" in reason
    assert "s3cret" not in caplog.text and "s3cret" not in reason


def test_missing_tables_fall_back_and_say_how_to_fix_it():
    db = FakePG(tables=())
    repo, kind, reason = make_repository("postgres", "postgresql://fake", connect=db.connect)

    assert kind == "memory_fallback" and "apply_orbis_schema" in reason


# DDL

def test_schema_only_touches_orbis_tables_and_enables_rls():
    sql = SCHEMA_FILE.read_text(encoding="utf-8").lower()
    created = re.findall(r"create table if not exists (\w+)", sql)
    secured = re.findall(r"alter table (\w+) enable row level security", sql)

    assert created and all(t.startswith("orbis_") for t in created)
    assert sorted(created) == sorted(secured)
    assert all(t.startswith("orbis_") for t in re.findall(r"\breferences (\w+)", sql))
    assert all(t.startswith("orbis_") for t in re.findall(r"\b(?:on|alter table|into|update) (\w+)", sql) if "_" in t)
    assert not re.search(r"\b(drop|truncate|delete from|create policy)\b", sql)
    assert not re.search(r"\b(pois|kerala_districts)\b", sql)
