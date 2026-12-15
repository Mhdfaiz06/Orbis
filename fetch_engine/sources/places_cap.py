"""Shared persistent daily API quota tracking for M1 Google Places scripts.

Reuses ``DailyCap`` and the ``PLACES_DAILY_CAP`` / ``google_places`` counter convention
from ``backend.app.places``. Persists counts in a local JSON file under ``.fetch_cache/``
(overridable via ``PLACES_USAGE_FILE`` or explicit path) so repeated runs of
``match_google_places.py`` and ``fetch_signals.py`` share the same daily budget.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from datetime import date
from pathlib import Path
from typing import Any, Callable, Optional

from backend.app.places.caps import DailyCap
from backend.app.places.store import PostgresPlaceStore

from .. import config

logger = logging.getLogger(__name__)

PLACES_USAGE_COUNTER = "google_places"
DEFAULT_PLACES_DAILY_CAP = 200
USAGE_FILENAME = "places_daily_usage.json"


def default_usage_path() -> Path:
    env_file = (os.getenv("PLACES_USAGE_FILE") or "").strip()
    if env_file:
        return Path(env_file)
    return Path(config.CACHE_DIR) / USAGE_FILENAME


def resolve_places_daily_cap(limit: Optional[int] = None) -> int:
    if limit is not None:
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 0:
            raise ValueError(f"PLACES_DAILY_CAP must be a non-negative integer, got {limit!r}.")
        return limit
    raw = (os.getenv("PLACES_DAILY_CAP") or "").strip()
    if not raw:
        return DEFAULT_PLACES_DAILY_CAP
    try:
        parsed = int(raw)
    except ValueError as exc:
        raise ValueError(f"PLACES_DAILY_CAP must be a non-negative integer, got {raw!r}.") from exc
    if parsed < 0:
        raise ValueError(f"PLACES_DAILY_CAP must be a non-negative integer, got {raw!r}.")
    return parsed


class JsonDailyUsageStore:
    """Thread-safe, file-backed usage store implementing ``usage_take`` and ``usage_count``."""

    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = Path(path) if path is not None else default_usage_path()
        self._lock = threading.Lock()

    def _read_unlocked(self) -> dict[str, dict[str, int]]:
        if not self.path.exists():
            return {}
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"Invalid daily usage file {self.path}: {exc}") from exc
        if not isinstance(payload, dict):
            raise ValueError(f"Invalid daily usage file {self.path}: expected JSON object.")
        raw_days = payload.get("days") if isinstance(payload.get("days"), dict) else {}
        days: dict[str, dict[str, int]] = {}
        for day, counters in raw_days.items():
            if not isinstance(counters, dict):
                continue
            cleaned: dict[str, int] = {}
            for k, v in counters.items():
                if isinstance(v, int) and not isinstance(v, bool) and v >= 0:
                    cleaned[str(k)] = v
            days[str(day)] = cleaned
        return days

    def _write_unlocked(self, days: dict[str, dict[str, int]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        doc: dict[str, Any] = {"version": 1, "days": dict(sorted(days.items()))}
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(doc, indent=2, sort_keys=True), encoding="utf-8")
        tmp.replace(self.path)

    def usage_count(self, counter: str, day: str) -> int:
        with self._lock:
            days = self._read_unlocked()
            return int(days.get(day, {}).get(counter, 0))

    def usage_take(self, counter: str, day: str, limit: int) -> bool:
        with self._lock:
            days = self._read_unlocked()
            day_map = days.setdefault(day, {})
            current = int(day_map.get(counter, 0))
            if current >= limit:
                return False
            day_map[counter] = current + 1
            self._write_unlocked(days)
            return True


def _postgres_usage_store_available(dsn: str, connect: Optional[Callable] = None) -> Optional[PostgresPlaceStore]:
    try:
        if connect is None:
            import psycopg

            conn_ctx = psycopg.connect(dsn)
        else:
            conn_ctx = connect(dsn)
        with conn_ctx as conn:
            row = conn.execute("select to_regclass('public.orbis_api_usage_daily')").fetchone()
            if row and row[0] is not None:
                return PostgresPlaceStore(dsn, connect=connect)
    except Exception as exc:
        logger.warning(
            "Postgres daily usage counter unavailable (%s: %s); using local file store.",
            type(exc).__name__,
            exc,
        )
    return None


def make_places_daily_cap(
    *,
    usage_store: Any = None,
    usage_path: Optional[Path] = None,
    limit: Optional[int] = None,
    today: Callable[[], date] = date.today,
    use_db: bool = False,
    dsn: Optional[str] = None,
    connect: Optional[Callable] = None,
) -> DailyCap:
    """Create a ``DailyCap`` backed by Postgres (when enabled & migrated) or shared local JSON."""

    cap_limit = resolve_places_daily_cap(limit)
    store = usage_store
    if store is None:
        resolved_dsn = (dsn or os.getenv("DATABASE_URL") or "").strip()
        want_pg = use_db or (os.getenv("ITINERARY_STORE") or "").strip().lower() == "postgres"
        if want_pg and resolved_dsn:
            store = _postgres_usage_store_available(resolved_dsn, connect=connect)
    if store is None:
        store = JsonDailyUsageStore(usage_path)
    return DailyCap(store, PLACES_USAGE_COUNTER, cap_limit, today=today)
