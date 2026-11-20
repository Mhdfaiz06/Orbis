"""Postgres (Supabase) itinerary repository: orbis_* tables only (schema_orbis.sql).

ITINERARY_STORE=postgres selects it; if DATABASE_URL is missing, the server is unreachable or the tables
are missing, make_repository() logs a warning and falls back to the in-memory store (the reason is kept
in `fallback_reason` for /api/health). The connection string is never logged.
"""

from __future__ import annotations

import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional
from zoneinfo import ZoneInfo

from .itinerary_store import (
    InMemoryItineraryRepository,
    ItineraryNotFound,
    StoredItinerary,
    assets_to_dict,
    from_dicts,
    payload_to_dict,
    stamp_new_version,
    version_row,
)

logger = logging.getLogger(__name__)

SCHEMA_FILE = Path(__file__).with_name("schema_orbis.sql")
STORES = ("memory", "postgres")
LOCAL_TZ = ZoneInfo(os.getenv("ORBIS_TIMEZONE", "Asia/Kolkata"))
REQUIRED_TABLES = ("orbis_itineraries", "orbis_itinerary_assets", "orbis_itinerary_stops")


def stop_rows(stored: StoredItinerary) -> list[tuple]:
    """Denormalised orbis_itinerary_stops rows (times are local to the region, stored with their offset)."""

    rows = []

    for day, route in sorted(stored.itinerary.daily_routes.items()):
        for order, visit in enumerate(route.visits):
            rows.append((
                stored.itinerary_id, stored.version, day, order, visit.poi.id,
                visit.arrival_time.replace(tzinfo=LOCAL_TZ), visit.departure_time.replace(tzinfo=LOCAL_TZ),
                visit.status.value, bool(visit.locked), visit.added_by,
            ))

    return rows


def assets_columns(stored: StoredItinerary) -> dict:
    """orbis_itinerary_assets columns; the matrix column also carries the matrix's point list."""

    assets = assets_to_dict(stored)
    return {
        "matrix": {"pairs": assets["travel_matrix"], "points": assets["points"]},
        "routing": assets["routing"],
        "selection": assets["selection"],
        "candidates": assets["candidates"],
    }


def assets_from_columns(matrix: dict, routing: Optional[dict], selection: Optional[dict], candidates: Optional[list]) -> dict:
    return {
        "travel_matrix": matrix.get("pairs", []),
        "points": matrix.get("points", []),
        "routing": routing or {},
        "selection": selection or {},
        "candidates": candidates or [],
    }


def _iso(value) -> Optional[str]:
    return value.isoformat() if isinstance(value, datetime) else value


class PostgresItineraryRepository:
    def __init__(self, dsn: str, connect: Optional[Callable] = None) -> None:
        import psycopg

        self._dsn = dsn
        self._connect = connect or psycopg.connect

    def _conn(self):
        return self._connect(self._dsn)

    @staticmethod
    def _json(value):
        from psycopg.types.json import Jsonb

        return Jsonb(value)

    def check(self) -> None:
        """Raise RuntimeError unless the orbis tables exist (run scripts/apply_orbis_schema.py first)."""

        with self._conn() as conn:
            missing = [t for t in REQUIRED_TABLES
                       if conn.execute("select to_regclass(%s)", (f"public.{t}",)).fetchone()[0] is None]

        if missing:
            raise RuntimeError(f"Missing tables {', '.join(missing)}; run python scripts/apply_orbis_schema.py.")

    def _assets(self, conn, itinerary_id: str) -> dict:
        row = conn.execute(
            "select matrix, routing, selection, candidates from orbis_itinerary_assets where itinerary_id = %s",
            (itinerary_id,),
        ).fetchone()
        return assets_from_columns(*row) if row else {}

    def get(self, itinerary_id: str, version: Optional[int] = None) -> StoredItinerary:
        with self._conn() as conn:
            if version is None:
                row = conn.execute(
                    "select payload from orbis_itineraries where itinerary_id = %s order by version desc limit 1",
                    (itinerary_id,),
                ).fetchone()
            else:
                row = conn.execute(
                    "select payload from orbis_itineraries where itinerary_id = %s and version = %s",
                    (itinerary_id, version),
                ).fetchone()

            if row is None:
                raise ItineraryNotFound(itinerary_id if version is None else f"{itinerary_id} version {version}")

            return from_dicts(row[0], self._assets(conn, itinerary_id))

    def _write_assets(self, conn, stored: StoredItinerary) -> None:
        cols = assets_columns(stored)
        conn.execute(
            "insert into orbis_itinerary_assets (itinerary_id, matrix, routing, selection, candidates) "
            "values (%s, %s, %s, %s, %s) on conflict (itinerary_id) do update set matrix = excluded.matrix, "
            "routing = excluded.routing, selection = excluded.selection, candidates = excluded.candidates",
            (stored.itinerary_id, self._json(cols["matrix"]), self._json(cols["routing"]),
             self._json(cols["selection"]), self._json(cols["candidates"])),
        )

    def save(self, stored: StoredItinerary, *, source: str, summary: str) -> int:
        with self._conn() as conn:
            with conn.transaction():
                # Serialise writers per itinerary so the head check and the insert are atomic.
                conn.execute("select pg_advisory_xact_lock(hashtext(%s))", (stored.itinerary_id,))
                head = conn.execute(
                    "select max(version) from orbis_itineraries where itinerary_id = %s", (stored.itinerary_id,)
                ).fetchone()[0]
                version = stamp_new_version(stored, head, source, summary)
                conn.execute(
                    "insert into orbis_itineraries (itinerary_id, version, parent_version, trip_code, region, source, "
                    "summary, payload, created_at) values (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (stored.itinerary_id, version, stored.parent_version, stored.trip_code, stored.region, source,
                     summary, self._json(payload_to_dict(stored)), stored.created_at),
                )

                with conn.cursor() as cur:
                    cur.executemany(
                        "insert into orbis_itinerary_stops (itinerary_id, version, day, stop_order, poi_id, arrival, "
                        "departure, status, locked, added_by) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                        stop_rows(stored),
                    )

                self._write_assets(conn, stored)

        return version

    def save_assets(self, stored: StoredItinerary) -> None:
        with self._conn() as conn:
            with conn.transaction():
                self._write_assets(conn, stored)

    def versions(self, itinerary_id: str) -> list[dict]:
        with self._conn() as conn:
            rows = conn.execute(
                "select version, parent_version, created_at, source, summary from orbis_itineraries "
                "where itinerary_id = %s order by version",
                (itinerary_id,),
            ).fetchall()

        if not rows:
            raise ItineraryNotFound(itinerary_id)

        return [version_row({"version": v, "parent_version": p, "created_at": _iso(c), "source": s, "summary": m or ""})
                for v, p, c, s, m in rows]

    def head(self, itinerary_id: str) -> int:
        return self.head_info(itinerary_id)["version"]

    def ids(self) -> list[str]:
        """Itineraries the monitor should watch (status active)."""

        with self._conn() as conn:
            rows = conn.execute(
                "select distinct itinerary_id from orbis_itineraries where status = 'active' order by itinerary_id"
            ).fetchall()

        return [r[0] for r in rows]

    def head_info(self, itinerary_id: str) -> dict:
        with self._conn() as conn:
            row = conn.execute(
                "select version, created_at from orbis_itineraries where itinerary_id = %s order by version desc limit 1",
                (itinerary_id,),
            ).fetchone()

        if row is None:
            raise ItineraryNotFound(itinerary_id)

        return {"version": row[0], "updated_at": _iso(row[1])}


def make_repository(store: Optional[str] = None, dsn: Optional[str] = None,
                    connect: Optional[Callable] = None) -> tuple[object, str, Optional[str]]:
    """(repository, kind, fallback_reason). kind is memory | postgres | memory_fallback."""

    store = (store or os.getenv("ITINERARY_STORE") or "memory").strip().lower()

    if store not in STORES:
        raise ValueError(f"Unknown ITINERARY_STORE '{store}'. Expected one of: {', '.join(STORES)}.")

    if store == "memory":
        return InMemoryItineraryRepository(), "memory", None

    dsn = dsn or os.getenv("DATABASE_URL")

    if not dsn:
        reason = "ITINERARY_STORE=postgres but DATABASE_URL is not set"
    else:
        import psycopg

        try:
            repository = PostgresItineraryRepository(dsn, connect)
            repository.check()
            return repository, "postgres", None
        except (psycopg.Error, OSError, RuntimeError) as e:
            reason = f"Postgres itinerary store unavailable ({type(e).__name__}: {e})"

    logger.warning("%s; falling back to the in-memory store (itineraries are lost on restart).", reason)
    return InMemoryItineraryRepository(), "memory_fallback", reason


def apply_schema(dsn: str, connect: Optional[Callable] = None) -> list[str]:
    """Run schema_orbis.sql (idempotent). Returns the orbis_* tables that exist afterwards."""

    import psycopg

    sql = SCHEMA_FILE.read_text(encoding="utf-8")

    with (connect or psycopg.connect)(dsn) as conn:
        with conn.transaction():
            conn.execute(sql)

        rows = conn.execute(
            "select table_name from information_schema.tables where table_schema = 'public' "
            "and table_name like 'orbis\\_%%' order by table_name"
        ).fetchall()

    return [r[0] for r in rows]
