"""Unit tests for M1 SignalStore (JsonSignalStore, PgSignalStore, validation, expiry, schema)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from backend.app.signals import (
    JsonSignalStore,
    PgSignalStore,
    SignalStoreError,
    make_signal_store,
    make_signal_store_with_status,
    seed_snapshot_to_pg,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_PATH = REPO_ROOT / "fetch_engine" / "schema.sql"


class _FakeResult:
    def __init__(self, rows):
        self._rows = rows

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return self._rows


class _FakePG:
    def __init__(self, tables=("orbis_place_signals", "orbis_place_season")):
        self.tables = set(tables)
        self.signals: dict[tuple[str, str], tuple] = {}
        self.season: dict[tuple[str, int], tuple] = {}

    def connect(self, dsn: str):
        assert dsn == "postgresql://fake"
        return _FakeConn(self)


class _FakeConn:
    def __init__(self, db: _FakePG):
        self.db = db

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql: str, params=()):
        q = " ".join(sql.split())
        if "SELECT to_regclass('public.orbis_place_season')" in q:
            return _FakeResult([("orbis_place_season" if "orbis_place_season" in self.db.tables else None,)])
        if "SELECT to_regclass(%s)" in q:
            name = params[0].split(".")[-1]
            return _FakeResult([(name if name in self.db.tables else None,)])
        if "FROM orbis_place_signals WHERE poi_key = %s AND source = %s" in q:
            row = self.db.signals.get((params[0], params[1]))
            return _FakeResult([row] if row else [])
        if "FROM orbis_place_signals WHERE poi_key = %s" in q:
            rows = [v for (k, _), v in self.db.signals.items() if k == params[0]]
            return _FakeResult(rows)
        if "SELECT poi_key, source, fetched_at FROM orbis_place_signals" in q:
            rows = [(r[0], r[1], r[6]) for r in self.db.signals.values()]
            return _FakeResult(rows)
        if "SELECT poi_key, month FROM orbis_place_season" in q:
            rows = [(k, m) for (k, m) in self.db.season.keys()]
            return _FakeResult(rows)
        if q.endswith("FROM orbis_place_signals"):
            return _FakeResult(list(self.db.signals.values()))
        if "FROM orbis_place_season WHERE poi_key = %s" in q:
            rows = [
                (m, r[2], r[3], r[4], r[5], r[6])
                for (k, m), r in sorted(self.db.season.items())
                if k == params[0]
            ]
            return _FakeResult(rows)
        if "FROM orbis_place_season ORDER BY poi_key, month" in q:
            rows = [
                (k, m, r[2], r[3], r[4], r[5], r[6])
                for (k, m), r in sorted(self.db.season.items())
            ]
            return _FakeResult(rows)
        if q.startswith("INSERT INTO orbis_place_signals"):
            poi_key, source = params[0], params[1]
            self.db.signals[(poi_key, source)] = params
            return _FakeResult([])
        if q.startswith("INSERT INTO orbis_place_season"):
            poi_key, month = params[0], params[1]
            self.db.season[(poi_key, month)] = params
            return _FakeResult([])
        raise AssertionError(f"Unexpected SQL: {q}")


def test_schema_defines_place_signals_and_place_season():
    sql = SCHEMA_PATH.read_text(encoding="utf-8")
    for required in (
        "CREATE TABLE IF NOT EXISTS orbis_place_signals",
        "poi_key      TEXT NOT NULL",
        "rating       DOUBLE PRECISION",
        "rating_count INTEGER",
        "price_level  SMALLINT",
        "season_note  TEXT",
        "PRIMARY KEY (poi_key, source)",
        "CREATE TABLE IF NOT EXISTS orbis_place_season",
        "ALTER TABLE orbis_place_signals ENABLE ROW LEVEL SECURITY",
    ):
        assert required in sql


def test_json_store_returns_row_and_none_for_unknown(tmp_path):
    fixed_now = datetime(2026, 12, 11, 10, 0, tzinfo=timezone.utc)
    store = JsonSignalStore(tmp_path / "signals_snapshot.json", clock=lambda: fixed_now)

    assert store.get("munnar_missing") is None

    saved = store.upsert({
        "poi_key": "osm:node/123",
        "poi_id": "munnar_012",
        "source": "google",
        "rating": 4.6,
        "rating_count": 12400,
        "price_level": "PRICE_LEVEL_INEXPENSIVE",
        "season_note": "Best in Dec-Feb",
    })
    assert saved["stale"] is False
    assert saved["price_level"] == 1
    assert saved["expires_at"] == (fixed_now + timedelta(days=30)).isoformat(timespec="seconds")

    got = store.get("osm:node/123")
    assert got is not None
    assert got["rating"] == 4.6
    assert got["rating_count"] == 12400
    assert got["price_level"] == 1
    assert got["stale"] is False

    # Fallback lookup by poi_id finds the canonical record without duplication.
    by_id = store.get("munnar_012")
    assert by_id is not None
    assert by_id["poi_key"] == "osm:node/123"


def test_expired_row_is_flagged_stale_but_still_returned(tmp_path):
    now = [datetime(2026, 12, 11, 10, 0, tzinfo=timezone.utc)]
    store = JsonSignalStore(tmp_path / "signals_snapshot.json", clock=lambda: now[0])

    store.upsert({
        "poi_key": "munnar_005",
        "source": "google",
        "rating": 4.4,
        "rating_count": 820,
        "fetched_at": "2026-11-01T10:00:00+00:00",
        "expires_at": "2026-12-01T10:00:00+00:00",
    })

    got = store.get("munnar_005")
    assert got is not None
    assert got["stale"] is True
    assert got["rating"] == 4.4


def test_missing_metrics_stay_none_and_invalid_values_raise(tmp_path):
    store = JsonSignalStore(tmp_path / "signals_snapshot.json")

    saved = store.upsert({"poi_id": "munnar_099", "source": "osm"})
    assert saved["poi_key"] == "munnar_099"
    assert saved["rating"] is None
    assert saved["rating_count"] is None
    assert saved["price_level"] is None

    with pytest.raises(SignalStoreError):
        store.upsert({"poi_key": "x", "source": "google", "rating": 5.5})
    with pytest.raises(SignalStoreError):
        store.upsert({"poi_key": "x", "source": "google", "rating": True})
    with pytest.raises(SignalStoreError):
        store.upsert({"poi_key": "x", "source": "google", "rating_count": -1})
    with pytest.raises(SignalStoreError):
        store.upsert({"poi_key": "x", "source": "unknown_src"})


def test_corrupted_snapshot_raises_cleanly(tmp_path):
    bad_file = tmp_path / "signals_snapshot.json"
    bad_file.write_text("{not-json", encoding="utf-8")
    store = JsonSignalStore(bad_file)
    with pytest.raises(SignalStoreError):
        store.get("munnar_001")


def test_no_network_calls_when_reading_store(tmp_path, monkeypatch):
    import httpx

    def boom(*args, **kwargs):
        raise AssertionError("SignalStore read must never make network calls")

    monkeypatch.setattr(httpx, "get", boom)
    monkeypatch.setattr(httpx, "post", boom)

    store = JsonSignalStore(tmp_path / "signals_snapshot.json")
    store.upsert({"poi_key": "munnar_012", "source": "google", "rating": 4.6, "rating_count": 500})
    assert store.get("munnar_012")["rating"] == 4.6
    assert store.get("missing") is None


def test_pg_store_upsert_read_and_stale(tmp_path):
    now = datetime(2026, 12, 11, 10, 0, tzinfo=timezone.utc)
    pg = _FakePG()
    store = PgSignalStore("postgresql://fake", connect=pg.connect, clock=lambda: now)
    store.check()

    store.upsert({
        "poi_key": "osm:way/42",
        "source": "google",
        "rating": 4.5,
        "rating_count": 300,
        "price_level": 2,
        "season": [{"month": 12, "hazard": 0.1, "hazard_level": "low", "demand_index": 0.9, "source": "web"}],
        "fetched_at": "2026-10-01T00:00:00+00:00",
        "expires_at": "2026-10-31T00:00:00+00:00",
    })
    got = store.get("osm:way/42")
    assert got is not None
    assert got["rating"] == 4.5
    assert got["stale"] is True
    assert got["season"] == [{
        "month": 12,
        "hazard": 0.1,
        "hazard_level": "low",
        "demand_index": 0.9,
        "source": "web",
    }]
    bulk = store.load_all()
    assert bulk["osm:way/42"]["rating"] == 4.5
    assert bulk["osm:way/42"]["stale"] is True
    assert store.get("unknown_poi") is None

    # Adding a web season row keeps google priority while preserving season_note when google lacked one.
    store.upsert({
        "poi_key": "osm:way/99",
        "source": "web",
        "season_note": "Low weather hazard Jan-Mar.",
        "fetched_at": "2026-12-10T00:00:00+00:00",
        "expires_at": "2027-01-09T00:00:00+00:00",
    })
    store.upsert({
        "poi_key": "osm:way/99",
        "source": "google",
        "rating": 4.4,
        "rating_count": 510,
        "fetched_at": "2026-12-11T00:00:00+00:00",
        "expires_at": "2027-01-10T00:00:00+00:00",
    })
    merged_pg = store.get("osm:way/99")
    assert merged_pg is not None
    assert merged_pg["source"] == "google"
    assert merged_pg["rating"] == 4.4
    assert merged_pg["season_note"] == "Low weather hazard Jan-Mar."
    assert store.load_all()["osm:way/99"]["season_note"] == "Low weather hazard Jan-Mar."


def test_make_signal_store_follows_itinerary_store_rule(tmp_path, monkeypatch):
    monkeypatch.setenv("ITINERARY_STORE", "memory")
    s1 = make_signal_store(snapshot_path=tmp_path / "snap.json")
    assert isinstance(s1, JsonSignalStore)

    pg = _FakePG()
    monkeypatch.setenv("ITINERARY_STORE", "postgres")
    s2, kind, warning = make_signal_store_with_status(
        dsn="postgresql://fake",
        snapshot_path=tmp_path / "snap.json",
        connect=pg.connect,
    )
    assert isinstance(s2, PgSignalStore)
    assert kind == "postgres"
    assert warning is None

    # Falls back to JSON snapshot safely if tables are missing.
    broken_pg = _FakePG(tables=())
    s3, kind3, warning3 = make_signal_store_with_status(
        dsn="postgresql://fake",
        snapshot_path=tmp_path / "snap.json",
        connect=broken_pg.connect,
    )
    assert isinstance(s3, JsonSignalStore)
    assert kind3 == "memory_fallback"
    assert warning3 is not None


def test_seed_snapshot_to_pg_migrates_without_duplicates_and_preserves_existing(tmp_path):
    snap_path = tmp_path / "signals_snapshot.json"
    snap = JsonSignalStore(snap_path, clock=lambda: datetime(2026, 12, 11, 10, 0, tzinfo=timezone.utc))
    snap.upsert({
        "poi_key": "munnar_001",
        "source": "web",
        "season_note": "Low weather hazard: Jan, Feb.",
        "season": [
            {"month": 1, "hazard": 0.02, "hazard_level": "low", "demand_index": 0.85, "source": "web"},
            {"month": 7, "hazard": 0.72, "hazard_level": "high", "demand_index": 0.25, "source": "web"},
        ],
    })
    snap.upsert({
        "poi_key": "munnar_012",
        "source": "web",
        "season_note": "Closed Feb, Mar.",
        "season": [{"month": 12, "hazard": 0.1, "hazard_level": "low", "demand_index": 0.95, "source": "web"}],
    })
    snap.upsert({
        "poi_key": "munnar_012",
        "source": "google",
        "rating": 4.6,
        "rating_count": 3200,
        "price_level": 1,
        "fetched_at": "2026-12-10T10:00:00+00:00",
        "expires_at": "2027-01-09T10:00:00+00:00",
    })

    pg = _FakePG()
    pg_store = PgSignalStore("postgresql://fake", connect=pg.connect, clock=lambda: datetime(2026, 12, 15, 10, 0, tzinfo=timezone.utc))
    # Pre-seed newer google row for munnar_012 to verify existing fresher data is preserved.
    pg_store.upsert({
        "poi_key": "munnar_012",
        "source": "google",
        "rating": 4.7,
        "rating_count": 3500,
        "fetched_at": "2026-12-12T10:00:00+00:00",
        "expires_at": "2027-01-11T10:00:00+00:00",
    })

    dry = seed_snapshot_to_pg(pg_store, snapshot_path=snap_path, dry_run=True)
    assert dry["dry_run"] is True
    assert dry["signals_inserted"] == 2  # munnar_001 web + munnar_012 web
    assert dry["signals_preserved"] == 1  # munnar_012 google (newer in DB)
    assert dry["season_inserted"] == 3
    assert len(pg.signals) == 1
    assert len(pg.season) == 0

    seeded = seed_snapshot_to_pg(pg_store, snapshot_path=snap_path, dry_run=False)
    assert seeded["signals_inserted"] == 2
    assert seeded["signals_preserved"] == 1
    assert seeded["season_inserted"] == 3
    assert len(pg.signals) == 3
    assert len(pg.season) == 3

    got_12 = pg_store.get("munnar_012")
    assert got_12 is not None
    assert got_12["source"] == "google"
    assert got_12["rating"] == 4.7
    assert got_12["rating_count"] == 3500
    assert got_12["season_note"] == "Closed Feb, Mar."
    assert len(got_12["season"]) == 1

    # Re-running is idempotent with zero duplicates and zero overwrites.
    second = seed_snapshot_to_pg(pg_store, snapshot_path=snap_path, dry_run=False)
    assert second["signals_inserted"] == 0
    assert second["signals_updated"] == 0
    assert second["signals_preserved"] == 3
    assert second["season_inserted"] == 0
    assert second["season_preserved"] == 3
    assert len(pg.signals) == 3
    assert len(pg.season) == 3

    # Dry-run preflight works cleanly even before orbis_place_signals/orbis_place_season tables exist.
    unmigrated = _FakePG(tables=())
    unmigrated_store = PgSignalStore("postgresql://fake", connect=unmigrated.connect)
    preflight = seed_snapshot_to_pg(unmigrated_store, snapshot_path=snap_path, dry_run=True)
    assert preflight["missing_tables"] == ["orbis_place_signals", "orbis_place_season"]
    assert preflight["signals_inserted"] == 3
    assert preflight["season_inserted"] == 3
    assert preflight["duplicates_or_conflicts"] == 0
    assert preflight["validation_errors"] == []
