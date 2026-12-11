"""Storage for curated places: orbis_place_curated (the cache), orbis_place_raw (raw payloads kept for audit), orbis_place_review
(audit of review actions) and orbis_api_usage_daily (request counters behind the daily caps). Memory and Postgres versions;
the Postgres tables are in backend/app/services/schema_orbis.sql (applied by scripts/apply_orbis_schema.py)."""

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


class InMemoryPlaceStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._curated: dict[str, dict] = {}
        self._raw: list[dict] = []
        self._review: list[dict] = []
        self._usage: dict[tuple[str, str], int] = {}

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


def make_place_store(store_kind: str, dsn: Optional[str] = None) -> PlaceStore:
    if store_kind == "postgres" and dsn:
        return PostgresPlaceStore(dsn)
    return InMemoryPlaceStore()
