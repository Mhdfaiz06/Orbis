"""EventStore: trip_events and leg_observations, the learning tables the job recomputes (place_stats, co_visits,
leg_stats, place_peak) and the learning_runs log; in memory or in Postgres (chosen like make_monitor_store).

Events are dicts {id, install_id, type, itinerary_id, poi_key, ts, payload, simulated, received_at}; leg observations
{id, install_id, from_poi, to_poi, depart_ts, minutes, routing_minutes, simulated}. Times are naive Kerala local ISO
strings in Python; Postgres stores them with the +05:30 offset (like the monitor store).
"""

from __future__ import annotations

import threading
from copy import deepcopy
from datetime import date, datetime
from pathlib import Path
from typing import Callable, Optional, Protocol

from ..monitor.config import IST, local_now

LEARNING_SCHEMA_FILE = Path(__file__).with_name("schema_learning.sql")
LEARNING_TABLES = ("trip_events", "place_stats", "co_visits", "leg_observations", "leg_stats", "place_peak",
                   "learning_runs")

# The tables the learning job recomputes in full, with their columns in insert order.
STAT_COLUMNS = {
    "place_stats": ("poi_key", "month", "adds", "removes", "skips", "visits", "updated_at"),
    "co_visits": ("poi_a", "poi_b", "count", "updated_at"),
    "leg_stats": ("from_poi", "to_poi", "hour_bucket", "day_type", "median", "p90", "ratio", "n"),
    "place_peak": ("poi_key", "weekday", "hour", "level", "n"),
}

EVENT_TYPES = ("stop_added", "stop_removed", "stop_skipped", "stop_visited", "leg_completed", "proposal_accepted",
               "proposal_declined")


class EventStore(Protocol):
    def add_events(self, events: list[dict], legs: list[dict]) -> None: ...
    def list_events(self) -> list[dict]: ...
    def list_legs(self) -> list[dict]: ...
    def replace_stats(self, tables: dict[str, list[dict]], run: dict) -> None: ...
    def stats(self) -> dict[str, list[dict]]: ...
    def last_run(self) -> Optional[dict]: ...


def _aware(value: Optional[str]) -> Optional[datetime]:
    return None if not value else datetime.fromisoformat(value).replace(tzinfo=IST)


def _local(value) -> Optional[str]:
    if value is None:
        return None

    if isinstance(value, datetime) and value.tzinfo is not None:
        value = value.astimezone(IST).replace(tzinfo=None)

    return value.isoformat() if isinstance(value, datetime) else str(value)


class InMemoryEventStore:
    def __init__(self) -> None:
        self._events: list[dict] = []
        self._legs: list[dict] = []
        self._stats: dict[str, list[dict]] = {name: [] for name in STAT_COLUMNS}
        self._runs: list[dict] = []
        self._lock = threading.Lock()

    def add_events(self, events: list[dict], legs: list[dict]) -> None:
        received = local_now().isoformat()

        with self._lock:
            for event in events:
                self._events.append({**deepcopy(event), "id": len(self._events) + 1,
                                     "received_at": event.get("received_at") or received})

            for leg in legs:
                self._legs.append({**dict(leg), "id": len(self._legs) + 1})

    def list_events(self) -> list[dict]:
        with self._lock:
            return deepcopy(self._events)

    def list_legs(self) -> list[dict]:
        with self._lock:
            return [dict(leg) for leg in self._legs]

    def replace_stats(self, tables: dict[str, list[dict]], run: dict) -> None:
        with self._lock:
            self._stats = {name: [dict(r) for r in tables.get(name, [])] for name in STAT_COLUMNS}
            self._runs.append(deepcopy(run))

    def stats(self) -> dict[str, list[dict]]:
        with self._lock:
            return {name: [dict(r) for r in rows] for name, rows in self._stats.items()}

    def last_run(self) -> Optional[dict]:
        with self._lock:
            return deepcopy(self._runs[-1]) if self._runs else None


def _db_value(column: str, value):
    """Learning rows hold ISO strings for dates and times; Postgres gets real dates and +05:30 timestamps."""

    if value is None:
        return None

    if column == "month":
        return date.fromisoformat(str(value)[:10])

    if column == "updated_at":
        return _aware(value)

    return value


class PostgresEventStore:
    """trip_events and leg_observations (schema_learning.sql). Tested against a fake connection only."""

    def __init__(self, dsn: str, connect: Optional[Callable] = None) -> None:
        import psycopg

        self._dsn = dsn
        self._connect = connect or psycopg.connect

    @staticmethod
    def _json(value):
        from psycopg.types.json import Jsonb

        return Jsonb(value)

    def add_events(self, events: list[dict], legs: list[dict]) -> None:
        with self._connect(self._dsn) as conn:
            for e in events:
                conn.execute(
                    "insert into trip_events (install_id, type, itinerary_id, poi_key, ts, payload, simulated)"
                    " values (%s, %s, %s, %s, %s, %s, %s)",
                    (e["install_id"], e["type"], e.get("itinerary_id"), e.get("poi_key"), _aware(e["ts"]),
                     self._json(e.get("payload") or {}), bool(e.get("simulated"))),
                )

            for leg in legs:
                conn.execute(
                    "insert into leg_observations (install_id, from_poi, to_poi, depart_ts, minutes, routing_minutes,"
                    " simulated) values (%s, %s, %s, %s, %s, %s, %s)",
                    (leg["install_id"], leg["from_poi"], leg["to_poi"], _aware(leg["depart_ts"]), leg["minutes"],
                     leg.get("routing_minutes"), bool(leg.get("simulated"))),
                )

    def list_events(self) -> list[dict]:
        with self._connect(self._dsn) as conn:
            rows = conn.execute(
                "select id, install_id, type, itinerary_id, poi_key, ts, payload, simulated, received_at"
                " from trip_events order by id"
            ).fetchall()

        return [{"id": r[0], "install_id": r[1], "type": r[2], "itinerary_id": r[3], "poi_key": r[4],
                 "ts": _local(r[5]), "payload": r[6] or {}, "simulated": bool(r[7]), "received_at": _local(r[8])}
                for r in rows]

    def list_legs(self) -> list[dict]:
        with self._connect(self._dsn) as conn:
            rows = conn.execute(
                "select id, install_id, from_poi, to_poi, depart_ts, minutes, routing_minutes, simulated"
                " from leg_observations order by id"
            ).fetchall()

        return [{"id": r[0], "install_id": r[1], "from_poi": r[2], "to_poi": r[3], "depart_ts": _local(r[4]),
                 "minutes": r[5], "routing_minutes": r[6], "simulated": bool(r[7])} for r in rows]

    def replace_stats(self, tables: dict[str, list[dict]], run: dict) -> None:
        """Swap every learning table in one transaction (the job recomputes them in full), then log the run."""

        with self._connect(self._dsn) as conn:
            with conn.transaction():
                for name, columns in STAT_COLUMNS.items():
                    conn.execute(f"delete from {name}")
                    sql = (f"insert into {name} ({', '.join(columns)})"
                           f" values ({', '.join(['%s'] * len(columns))})")

                    for row in tables.get(name, []):
                        conn.execute(sql, tuple(_db_value(c, row.get(c)) for c in columns))

                conn.execute(
                    "insert into learning_runs (ran_at, took_ms, rows, events, simulated_events)"
                    " values (%s, %s, %s, %s, %s)",
                    (_aware(run["ran_at"]), run["took_ms"], self._json(run["rows"]), run["events"],
                     run["simulated_events"]),
                )

    def stats(self) -> dict[str, list[dict]]:
        out = {}

        with self._connect(self._dsn) as conn:
            for name, columns in STAT_COLUMNS.items():
                rows = conn.execute(f"select {', '.join(columns)} from {name}").fetchall()
                out[name] = [{c: (_local(v) if c in ("month", "updated_at") else v) for c, v in zip(columns, r)}
                             for r in rows]

        return out

    def last_run(self) -> Optional[dict]:
        with self._connect(self._dsn) as conn:
            row = conn.execute("select ran_at, took_ms, rows, events, simulated_events from learning_runs"
                               " order by id desc limit 1").fetchone()

        if row is None:
            return None

        return {"ran_at": _local(row[0]), "took_ms": row[1], "rows": row[2], "events": row[3],
                "simulated_events": row[4]}


def make_event_store(itinerary_store_kind: str, dsn: Optional[str] = None) -> EventStore:
    """Postgres when the itineraries are in Postgres; memory otherwise (including memory_fallback)."""

    if itinerary_store_kind == "postgres" and dsn:
        return PostgresEventStore(dsn)

    return InMemoryEventStore()


def apply_learning_schema(dsn: str, connect: Optional[Callable] = None) -> list[str]:
    """Run schema_learning.sql (idempotent). Returns the learning tables that exist afterwards."""

    import psycopg

    sql = LEARNING_SCHEMA_FILE.read_text(encoding="utf-8")

    with (connect or psycopg.connect)(dsn) as conn:
        with conn.transaction():
            conn.execute(sql)

        rows = conn.execute(
            "select table_name from information_schema.tables where table_schema = 'public' "
            "and table_name = any(%s) order by table_name", (list(LEARNING_TABLES),)
        ).fetchall()

    return [r[0] for r in rows]
