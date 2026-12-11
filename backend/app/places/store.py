"""Storage for curated places: orbis_place_curated (the cache), orbis_place_raw (raw payloads kept for audit), orbis_place_review
(audit of review actions), orbis_api_usage_daily (request counters behind the daily caps) and orbis_place_facts (every
value ever learned about a place, per field and source: the store "evolves", spec 11 follow-up).

Three versions: Postgres (ITINERARY_STORE=postgres; tables in backend/app/services/schema_orbis.sql), a local SQLite
file (the default otherwise, PLACES_DB_PATH, so details survive restarts) and memory (PLACES_STORE=memory, tests).

Fact history keeps values from free sources (our data, OpenStreetMap, Wikidata, official sites, reviews) for good.
Google values carry expires_at (at most 30 days after they were fetched, Google's caching terms) and are deleted by
purge_facts; only the Google place id is kept permanently (in the curated payload)."""

from __future__ import annotations

import json
import threading
from typing import Optional, Protocol


class PlaceStore(Protocol):
    def get(self, poi_id: str) -> Optional[dict]: ...
    def put(self, poi_id: str, payload: dict, requires_verification: bool, completeness: float, fetched_at: str,
            expires_at: str) -> None: ...
    def add_raw(self, poi_id: str, source: str, payload: dict, fetched_at: str) -> None: ...
    def raw(self, poi_id: str) -> list[dict]: ...
    def review_list(self, limit: int = 100) -> list[dict]: ...
    def add_review(self, row: dict) -> None: ...
    def reviews(self, poi_id: str) -> list[dict]: ...
    def usage_take(self, counter: str, day: str, limit: int) -> bool: ...
    def usage_count(self, counter: str, day: str) -> int: ...
    def ids(self) -> list[str]: ...
    def record_facts(self, poi_id: str, rows: list[dict]) -> None: ...
    def latest_facts(self, poi_id: str, now: str) -> dict[str, dict]: ...
    def fact_history(self, poi_id: str) -> list[dict]: ...
    def purge_facts(self, now: str) -> int: ...


def _fact_key(row: dict) -> tuple:
    return (row["field"], row["source"], json.dumps(row["value"], sort_keys=True, ensure_ascii=False))


def _latest(rows: list[dict], now: str) -> dict[str, dict]:
    """Per field, the most recently seen value that has not expired (Google rows expire; free sources do not)."""
    out: dict[str, dict] = {}
    for r in sorted(rows, key=lambda r: r["last_seen"]):
        if r.get("expires_at") and r["expires_at"] <= now:
            continue
        out[r["field"]] = r
    return out


class InMemoryPlaceStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._curated: dict[str, dict] = {}
        self._raw: list[dict] = []
        self._review: list[dict] = []
        self._usage: dict[tuple[str, str], int] = {}
        self._facts: dict[str, dict[tuple, dict]] = {}

    def record_facts(self, poi_id: str, rows: list[dict]) -> None:
        with self._lock:
            known = self._facts.setdefault(poi_id, {})
            for row in rows:
                key = _fact_key(row)
                if key in known:
                    known[key].update(last_seen=row["seen_at"], fetched_at=row.get("fetched_at"),
                                      expires_at=row.get("expires_at"))
                else:
                    known[key] = {"field": row["field"], "source": row["source"], "value": row["value"],
                                  "fetched_at": row.get("fetched_at"), "first_seen": row["seen_at"],
                                  "last_seen": row["seen_at"], "expires_at": row.get("expires_at")}

    def fact_history(self, poi_id: str) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._facts.get(poi_id, {}).values()]

    def latest_facts(self, poi_id: str, now: str) -> dict[str, dict]:
        return _latest(self.fact_history(poi_id), now)

    def purge_facts(self, now: str) -> int:
        with self._lock:
            gone = 0
            for known in self._facts.values():
                for key in [k for k, r in known.items() if r.get("expires_at") and r["expires_at"] <= now]:
                    del known[key]
                    gone += 1
            return gone

    def get(self, poi_id: str) -> Optional[dict]:
        with self._lock:
            row = self._curated.get(poi_id)
            return json.loads(json.dumps(row)) if row else None

    def ids(self) -> list[str]:
        with self._lock:
            return list(self._curated)

    def put(self, poi_id, payload, requires_verification, completeness, fetched_at, expires_at) -> None:
        with self._lock:
            self._curated[poi_id] = {"poi_id": poi_id, "payload": json.loads(json.dumps(payload)),
                                     "requires_verification": bool(requires_verification),
                                     "completeness": float(completeness), "fetched_at": fetched_at,
                                     "expires_at": expires_at}

    def add_raw(self, poi_id, source, payload, fetched_at) -> None:
        with self._lock:
            self._raw.append({"poi_id": poi_id, "source": source, "payload": payload, "fetched_at": fetched_at})

    def raw(self, poi_id: str) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._raw if r["poi_id"] == poi_id]

    def review_list(self, limit: int = 100) -> list[dict]:
        with self._lock:
            rows = [dict(r) for r in self._curated.values() if r["requires_verification"]]
        return sorted(rows, key=lambda r: r["fetched_at"], reverse=True)[:limit]

    def add_review(self, row: dict) -> None:
        with self._lock:
            self._review.append(dict(row))

    def reviews(self, poi_id: str) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._review if r["poi_id"] == poi_id]

    def usage_take(self, counter: str, day: str, limit: int) -> bool:
        with self._lock:
            n = self._usage.get((counter, day), 0)
            if n >= limit:
                return False
            self._usage[(counter, day)] = n + 1
            return True

    def usage_count(self, counter: str, day: str) -> int:
        with self._lock:
            return self._usage.get((counter, day), 0)


class PostgresPlaceStore:
    def __init__(self, dsn: str, connect=None) -> None:
        import psycopg

        self._dsn = dsn
        self._connect = connect or psycopg.connect

    @staticmethod
    def _j(value) -> str:
        return json.dumps(value, ensure_ascii=False)

    def get(self, poi_id: str) -> Optional[dict]:
        with self._connect(self._dsn) as conn:
            row = conn.execute("select payload, requires_verification, completeness, fetched_at, expires_at "
                               "from orbis_place_curated where poi_id = %s", (poi_id,)).fetchone()
        if row is None:
            return None
        payload = row[0] if isinstance(row[0], dict) else json.loads(row[0])
        return {"poi_id": poi_id, "payload": payload, "requires_verification": row[1], "completeness": row[2],
                "fetched_at": str(row[3]).replace(" ", "T"), "expires_at": str(row[4]).replace(" ", "T")}

    def put(self, poi_id, payload, requires_verification, completeness, fetched_at, expires_at) -> None:
        with self._connect(self._dsn) as conn:
            conn.execute(
                "insert into orbis_place_curated (poi_id, payload, requires_verification, completeness, fetched_at, expires_at)"
                " values (%s, %s, %s, %s, %s, %s) on conflict (poi_id) do update set payload = excluded.payload,"
                " requires_verification = excluded.requires_verification, completeness = excluded.completeness,"
                " fetched_at = excluded.fetched_at, expires_at = excluded.expires_at",
                (poi_id, self._j(payload), requires_verification, completeness, fetched_at, expires_at))

    def ids(self) -> list[str]:
        with self._connect(self._dsn) as conn:
            return [r[0] for r in conn.execute("select poi_id from orbis_place_curated").fetchall()]

    def record_facts(self, poi_id: str, rows: list[dict]) -> None:
        with self._connect(self._dsn) as conn:
            for row in rows:
                conn.execute(
                    "insert into orbis_place_facts (poi_id, field, source, value, fetched_at, first_seen, last_seen, expires_at)"
                    " values (%s, %s, %s, %s, %s, %s, %s, %s) on conflict (poi_id, field, source, value_key) do update"
                    " set last_seen = excluded.last_seen, fetched_at = excluded.fetched_at, expires_at = excluded.expires_at",
                    (poi_id, row["field"], row["source"], self._j(row["value"]), row.get("fetched_at"), row["seen_at"],
                     row["seen_at"], row.get("expires_at")))

    def fact_history(self, poi_id: str) -> list[dict]:
        with self._connect(self._dsn) as conn:
            rows = conn.execute("select field, source, value, fetched_at, first_seen, last_seen, expires_at from"
                                " orbis_place_facts where poi_id = %s order by id", (poi_id,)).fetchall()
        keys = ("field", "source", "value", "fetched_at", "first_seen", "last_seen", "expires_at")
        return [dict(zip(keys, (r[0], r[1], r[2] if not isinstance(r[2], str) else json.loads(r[2]), *map(
            lambda v: None if v is None else str(v).replace(" ", "T"), r[3:])))) for r in rows]

    def latest_facts(self, poi_id: str, now: str) -> dict[str, dict]:
        return _latest(self.fact_history(poi_id), now)

    def purge_facts(self, now: str) -> int:
        with self._connect(self._dsn) as conn:
            return conn.execute("delete from orbis_place_facts where expires_at is not null and expires_at <= %s",
                                (now,)).rowcount

    def add_raw(self, poi_id, source, payload, fetched_at) -> None:
        with self._connect(self._dsn) as conn:
            conn.execute("insert into orbis_place_raw (poi_id, source, payload, fetched_at) values (%s, %s, %s, %s)",
                         (poi_id, source, self._j(payload), fetched_at))

    def raw(self, poi_id: str) -> list[dict]:
        with self._connect(self._dsn) as conn:
            rows = conn.execute("select source, payload, fetched_at from orbis_place_raw where poi_id = %s order by id",
                                (poi_id,)).fetchall()
        return [{"poi_id": poi_id, "source": r[0], "payload": r[1], "fetched_at": str(r[2]).replace(" ", "T")}
                for r in rows]

    def review_list(self, limit: int = 100) -> list[dict]:
        with self._connect(self._dsn) as conn:
            rows = conn.execute("select poi_id from orbis_place_curated where requires_verification "
                                "order by fetched_at desc limit %s", (limit,)).fetchall()
        return [r for r in (self.get(row[0]) for row in rows) if r]

    def add_review(self, row: dict) -> None:
        with self._connect(self._dsn) as conn:
            conn.execute("insert into orbis_place_review (poi_id, action, fields, note, at) values (%s, %s, %s, %s, %s)",
                         (row["poi_id"], row["action"], self._j(row.get("fields") or {}), row.get("note") or "", row["at"]))

    def reviews(self, poi_id: str) -> list[dict]:
        with self._connect(self._dsn) as conn:
            rows = conn.execute("select action, fields, note, at from orbis_place_review where poi_id = %s order by id",
                                (poi_id,)).fetchall()
        return [{"poi_id": poi_id, "action": r[0], "fields": r[1], "note": r[2], "at": str(r[3]).replace(" ", "T")}
                for r in rows]

    def usage_take(self, counter: str, day: str, limit: int) -> bool:
        with self._connect(self._dsn) as conn:
            row = conn.execute(
                "insert into orbis_api_usage_daily (counter, day, count) values (%s, %s, 1) on conflict (counter, day) do "
                "update set count = orbis_api_usage_daily.count + 1 where orbis_api_usage_daily.count < %s returning count",
                (counter, day, limit)).fetchone()
        return row is not None

    def usage_count(self, counter: str, day: str) -> int:
        with self._connect(self._dsn) as conn:
            row = conn.execute("select count from orbis_api_usage_daily where counter = %s and day = %s", (counter, day)).fetchone()
        return int(row[0]) if row else 0


class SqlitePlaceStore(InMemoryPlaceStore):
    """The place store in one local SQLite file (no Postgres): curated records, raw audit, reviews, usage counters and
    the fact history survive restarts, so a place looked up once is not looked up again after a restart."""

    def __init__(self, path) -> None:
        from pathlib import Path

        self.path = Path(path)
        self._lock = threading.Lock()
        self._ready = False

    def _conn(self):
        import sqlite3
        from contextlib import closing

        if not self._ready:  # created on first use, so importing the app never writes a file
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(self.path, timeout=5)) as c, c:
                c.executescript(
                    "create table if not exists orbis_place_curated (poi_id text primary key, payload text not null,"
                    " requires_verification integer not null default 0, completeness real not null default 0,"
                    " fetched_at text not null, expires_at text not null);"
                    "create table if not exists orbis_place_raw (id integer primary key autoincrement, poi_id text,"
                    " source text, payload text, fetched_at text);"
                    "create table if not exists orbis_place_review (id integer primary key autoincrement, poi_id text,"
                    " action text, fields text, note text, at text);"
                    "create table if not exists orbis_api_usage_daily (counter text not null, day text not null,"
                    " count integer not null default 0, primary key (counter, day));"
                    "create table if not exists orbis_place_facts (id integer primary key autoincrement,"
                    " poi_id text not null, field text not null, source text not null, value text not null,"
                    " fetched_at text, first_seen text not null, last_seen text not null, expires_at text);"
                    "create unique index if not exists orbis_place_facts_key on orbis_place_facts"
                    " (poi_id, field, source, value);")
            self._ready = True
        return _SqliteConn(self.path)

    def get(self, poi_id):
        with self._lock, self._conn() as c:
            row = c.execute("select payload, requires_verification, completeness, fetched_at, expires_at "
                            "from orbis_place_curated where poi_id = ?", (poi_id,)).fetchone()
        if row is None:
            return None
        return {"poi_id": poi_id, "payload": json.loads(row[0]), "requires_verification": bool(row[1]),
                "completeness": row[2], "fetched_at": row[3], "expires_at": row[4]}

    def ids(self):
        with self._lock, self._conn() as c:
            return [r[0] for r in c.execute("select poi_id from orbis_place_curated").fetchall()]

    def put(self, poi_id, payload, requires_verification, completeness, fetched_at, expires_at):
        with self._lock, self._conn() as c:
            c.execute("insert into orbis_place_curated (poi_id, payload, requires_verification, completeness, fetched_at,"
                      " expires_at) values (?, ?, ?, ?, ?, ?) on conflict (poi_id) do update set payload = excluded.payload,"
                      " requires_verification = excluded.requires_verification, completeness = excluded.completeness,"
                      " fetched_at = excluded.fetched_at, expires_at = excluded.expires_at",
                      (poi_id, json.dumps(payload, ensure_ascii=False), int(bool(requires_verification)),
                       float(completeness), fetched_at, expires_at))

    def add_raw(self, poi_id, source, payload, fetched_at):
        with self._lock, self._conn() as c:
            c.execute("insert into orbis_place_raw (poi_id, source, payload, fetched_at) values (?, ?, ?, ?)",
                      (poi_id, source, json.dumps(payload, ensure_ascii=False), fetched_at))

    def raw(self, poi_id):
        with self._lock, self._conn() as c:
            rows = c.execute("select source, payload, fetched_at from orbis_place_raw where poi_id = ? order by id",
                             (poi_id,)).fetchall()
        return [{"poi_id": poi_id, "source": r[0], "payload": json.loads(r[1]), "fetched_at": r[2]} for r in rows]

    def review_list(self, limit=100):
        with self._lock, self._conn() as c:
            ids = [r[0] for r in c.execute("select poi_id from orbis_place_curated where requires_verification = 1 "
                                           "order by fetched_at desc limit ?", (limit,)).fetchall()]
        return [r for r in (self.get(i) for i in ids) if r]

    def add_review(self, row):
        with self._lock, self._conn() as c:
            c.execute("insert into orbis_place_review (poi_id, action, fields, note, at) values (?, ?, ?, ?, ?)",
                      (row["poi_id"], row["action"], json.dumps(row.get("fields") or {}), row.get("note") or "", row["at"]))

    def reviews(self, poi_id):
        with self._lock, self._conn() as c:
            rows = c.execute("select action, fields, note, at from orbis_place_review where poi_id = ? order by id",
                             (poi_id,)).fetchall()
        return [{"poi_id": poi_id, "action": r[0], "fields": json.loads(r[1]), "note": r[2], "at": r[3]} for r in rows]

    def usage_take(self, counter, day, limit):
        with self._lock, self._conn() as c:
            row = c.execute("select count from orbis_api_usage_daily where counter = ? and day = ?", (counter, day)).fetchone()
            if (row[0] if row else 0) >= limit:
                return False
            c.execute("insert into orbis_api_usage_daily (counter, day, count) values (?, ?, 1) on conflict (counter, day)"
                      " do update set count = count + 1", (counter, day))
            return True

    def usage_count(self, counter, day):
        with self._lock, self._conn() as c:
            row = c.execute("select count from orbis_api_usage_daily where counter = ? and day = ?", (counter, day)).fetchone()
        return int(row[0]) if row else 0

    def record_facts(self, poi_id, rows):
        with self._lock, self._conn() as c:
            for row in rows:
                value = json.dumps(row["value"], sort_keys=True, ensure_ascii=False)
                c.execute("insert into orbis_place_facts (poi_id, field, source, value, fetched_at, first_seen, last_seen,"
                          " expires_at) values (?, ?, ?, ?, ?, ?, ?, ?) on conflict (poi_id, field, source, value) do update"
                          " set last_seen = excluded.last_seen, fetched_at = excluded.fetched_at,"
                          " expires_at = excluded.expires_at",
                          (poi_id, row["field"], row["source"], value, row.get("fetched_at"), row["seen_at"],
                           row["seen_at"], row.get("expires_at")))

    def fact_history(self, poi_id):
        with self._lock, self._conn() as c:
            rows = c.execute("select field, source, value, fetched_at, first_seen, last_seen, expires_at from"
                             " orbis_place_facts where poi_id = ? order by id", (poi_id,)).fetchall()
        keys = ("field", "source", "value", "fetched_at", "first_seen", "last_seen", "expires_at")
        return [{**dict(zip(keys, r)), "value": json.loads(r[2])} for r in rows]

    def latest_facts(self, poi_id, now):
        return _latest(self.fact_history(poi_id), now)

    def purge_facts(self, now):
        with self._lock, self._conn() as c:
            return c.execute("delete from orbis_place_facts where expires_at is not null and expires_at <= ?",
                             (now,)).rowcount


class _SqliteConn:
    """Commits and closes when the block ends."""

    def __init__(self, path) -> None:
        import sqlite3

        self.c = sqlite3.connect(path, timeout=5)

    def __enter__(self):
        return self.c

    def __exit__(self, kind, value, tb):
        try:
            self.c.commit() if kind is None else self.c.rollback()
        finally:
            self.c.close()


def make_place_store(store_kind: str, dsn: Optional[str] = None) -> PlaceStore:
    import os

    if store_kind == "postgres" and dsn:
        return PostgresPlaceStore(dsn)
    if (os.getenv("PLACES_STORE") or "").strip().lower() == "memory":
        return InMemoryPlaceStore()
    return SqlitePlaceStore(os.getenv("PLACES_DB_PATH") or ".state/places.sqlite3")
