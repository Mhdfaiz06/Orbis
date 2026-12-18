"""Place signal storage: SignalStore interface, JsonSignalStore (offline snapshot), and PgSignalStore.

Follows the ITINERARY_STORE convention (memory/snapshot vs postgres). Reading from a SignalStore never
performs network calls, never guesses missing numeric fields (unknown stays None), and returns expired
rows flagged with ``stale=True``.
"""

from __future__ import annotations

import json
import logging
import math
import os
import threading
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Optional, Protocol

logger = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_SNAPSHOT_PATH = REPO_ROOT / "data" / "signals_snapshot.json"
DEFAULT_TTL_DAYS = 30
STORES = ("memory", "postgres")
VALID_SOURCES = ("google", "wikidata", "osm", "llm", "web")
SOURCE_PRIORITY = ("google", "wikidata", "osm", "web", "llm")
REQUIRED_TABLES = ("orbis_place_signals",)

_PRICE_LEVEL_MAP = {
    "PRICE_LEVEL_UNSPECIFIED": None,
    "PRICE_LEVEL_FREE": 0,
    "PRICE_LEVEL_INEXPENSIVE": 1,
    "PRICE_LEVEL_MODERATE": 2,
    "PRICE_LEVEL_EXPENSIVE": 3,
    "PRICE_LEVEL_VERY_EXPENSIVE": 4,
}


class SignalStoreError(ValueError):
    """Raised when a signal record or snapshot payload is invalid."""


class SignalStore(Protocol):
    def get(self, poi_key: str) -> Optional[dict]: ...
    def upsert(self, row: dict) -> dict: ...


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_ts(value: Any, field_name: str) -> datetime:
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str) and value.strip():
        raw = value.strip()
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(raw)
        except ValueError as exc:
            raise SignalStoreError(f"Invalid ISO timestamp for '{field_name}': {value!r}.") from exc
    else:
        raise SignalStoreError(f"'{field_name}' must be an ISO timestamp or datetime, got {value!r}.")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _format_ts(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def resolve_poi_key(row: dict) -> str:
    """Resolve the canonical identifier: prefer ``poi_key``, fall back to ``key`` or ``poi_id``."""

    for field in ("poi_key", "key", "poi_id"):
        val = row.get(field)
        if isinstance(val, str) and val.strip():
            return val.strip()
    raise SignalStoreError("Signal row must include a non-empty 'poi_key' (or fallback 'poi_id').")


def normalize_rating(value: Any) -> Optional[float]:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SignalStoreError(f"rating must be a number in [0, 5] or None, got {value!r}.")
    num = float(value)
    if not math.isfinite(num) or not (0.0 <= num <= 5.0):
        raise SignalStoreError(f"rating must be between 0 and 5, got {value!r}.")
    return round(num, 2)


def normalize_rating_count(value: Any) -> Optional[int]:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise SignalStoreError(f"rating_count must be a non-negative integer or None, got {value!r}.")
    if value < 0:
        raise SignalStoreError(f"rating_count cannot be negative, got {value!r}.")
    return value


def normalize_price_level(value: Any) -> Optional[int]:
    if value is None:
        return None
    if isinstance(value, str):
        key = value.strip().upper()
        if not key:
            return None
        if key in _PRICE_LEVEL_MAP:
            return _PRICE_LEVEL_MAP[key]
        raise SignalStoreError(f"Unknown Google price_level {value!r}.")
    if isinstance(value, bool) or not isinstance(value, int) or not (0 <= value <= 4):
        raise SignalStoreError(f"price_level must be an integer in [0, 4], Google enum, or None, got {value!r}.")
    return value


def normalize_season(season: Any) -> Optional[list[dict]]:
    """Validate optional monthly season/hazard entries (months 1..12)."""

    if season is None:
        return None
    if isinstance(season, dict):
        items = [{"month": int(k), **v} for k, v in season.items()]
    elif isinstance(season, list):
        items = [dict(item) for item in season]
    else:
        raise SignalStoreError("season must be a list of monthly entries, a month map, or None.")

    cleaned: list[dict] = []
    seen_months: set[int] = set()
    for item in items:
        month = item.get("month")
        if isinstance(month, bool) or not isinstance(month, int) or not (1 <= month <= 12):
            raise SignalStoreError(f"season month must be an integer 1..12, got {month!r}.")
        if month in seen_months:
            raise SignalStoreError(f"Duplicate season entry for month {month}.")
        seen_months.add(month)

        demand = item.get("demand_index")
        if demand is not None:
            if isinstance(demand, bool) or not isinstance(demand, (int, float)):
                raise SignalStoreError(f"demand_index must be in [0, 1] or None, got {demand!r}.")
            demand_val = float(demand)
            if not math.isfinite(demand_val) or not (0.0 <= demand_val <= 1.0):
                raise SignalStoreError(f"demand_index must be in [0, 1], got {demand!r}.")
            demand = round(demand_val, 4)

        hazard = item.get("hazard")
        if hazard is not None:
            if isinstance(hazard, bool) or not isinstance(hazard, (int, float)):
                raise SignalStoreError(f"hazard must be in [0, 1] or None, got {hazard!r}.")
            hazard_val = float(hazard)
            if not math.isfinite(hazard_val) or not (0.0 <= hazard_val <= 1.0):
                raise SignalStoreError(f"hazard must be in [0, 1], got {hazard!r}.")
            hazard = round(hazard_val, 4)

        hazard_level = item.get("hazard_level")
        if hazard_level is not None and hazard_level not in ("low", "medium", "high"):
            raise SignalStoreError(f"hazard_level must be low|medium|high or None, got {hazard_level!r}.")

        entry = {
            "month": month,
            "hazard": hazard,
            "hazard_level": hazard_level,
            "demand_index": demand,
            "source": str(item.get("source") or "estimate").strip(),
        }
        if "demand_estimated" in item:
            entry["demand_estimated"] = bool(item["demand_estimated"])
        if "closed" in item:
            entry["closed"] = bool(item["closed"])
        if item.get("source_url"):
            entry["source_url"] = str(item["source_url"]).strip()
        cleaned.append(entry)

    cleaned.sort(key=lambda r: r["month"])
    return cleaned


def normalize_signal_row(
    row: dict,
    *,
    now: Optional[datetime] = None,
    ttl_days: int = DEFAULT_TTL_DAYS,
) -> dict:
    """Validate and normalize a signal payload; missing metrics remain None."""

    if not isinstance(row, dict):
        raise SignalStoreError("Signal row must be a dict.")
    poi_key = resolve_poi_key(row)
    source = str(row.get("source") or "").strip().lower()
    if source not in VALID_SOURCES:
        raise SignalStoreError(f"source must be one of {VALID_SOURCES}, got {row.get('source')!r}.")

    current = now.astimezone(timezone.utc) if now else _utc_now()
    fetched_dt = _parse_ts(row["fetched_at"], "fetched_at") if row.get("fetched_at") is not None else current
    expires_dt = (
        _parse_ts(row["expires_at"], "expires_at")
        if row.get("expires_at") is not None
        else fetched_dt + timedelta(days=ttl_days)
    )

    note = row.get("season_note")
    if note is not None:
        note = str(note).strip() or None

    normalized: dict[str, Any] = {
        "poi_key": poi_key,
        "source": source,
        "rating": normalize_rating(row.get("rating")),
        "rating_count": normalize_rating_count(row.get("rating_count")),
        "price_level": normalize_price_level(row.get("price_level")),
        "season_note": note,
        "fetched_at": _format_ts(fetched_dt),
        "expires_at": _format_ts(expires_dt),
    }

    poi_id = row.get("poi_id")
    if isinstance(poi_id, str) and poi_id.strip():
        normalized["poi_id"] = poi_id.strip()

    name = row.get("name")
    if isinstance(name, str) and name.strip():
        normalized["name"] = name.strip()

    season = normalize_season(row.get("season"))
    if season is not None:
        normalized["season"] = season

    return normalized


def is_stale(row: dict, now: Optional[datetime] = None) -> bool:
    expires_raw = row.get("expires_at")
    if expires_raw is None:
        return True
    current = now.astimezone(timezone.utc) if now else _utc_now()
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    return _parse_ts(expires_raw, "expires_at") <= current


def _source_rank(source: str) -> int:
    try:
        return SOURCE_PRIORITY.index(source)
    except ValueError:
        return len(SOURCE_PRIORITY)


class JsonSignalStore:
    """File-backed offline signal store reading/writing ``data/signals_snapshot.json``."""

    def __init__(
        self,
        path: Optional[Path] = None,
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        self.path = Path(path) if path is not None else DEFAULT_SNAPSHOT_PATH
        self._clock = clock
        self._lock = threading.Lock()
        # read-only cache of the parsed file, keyed by (mtime, size): a plan in a district with thousands of places
        # asked for each place's entry and re-read (and deep-copied) the whole file every time (18 Dec: 330 s)
        self._cache: Optional[tuple[tuple[float, int], dict[str, dict], dict[str, str]]] = None

    def _cached_signals_unlocked(self) -> tuple[dict[str, dict], dict[str, str]]:
        """(signals, poi_id -> key) for reading only; callers copy what they hand out."""
        if not self.path.exists():
            return {}, {}
        st = self.path.stat()
        stamp = (st.st_mtime, st.st_size)
        if self._cache is None or self._cache[0] != stamp:
            signals, _ = self._read_file_unlocked()
            by_poi = {}
            for key, entry in signals.items():
                pid = entry.get("poi_id")
                if isinstance(pid, str) and pid not in by_poi:
                    by_poi[pid] = key
            self._cache = (stamp, signals, by_poi)
        return self._cache[1], self._cache[2]

    def _read_file_unlocked(self) -> tuple[dict[str, dict], Optional[dict]]:
        if not self.path.exists():
            return {}, None
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise SignalStoreError(f"Snapshot file {self.path} is not valid JSON: {exc}") from exc

        metadata: Optional[dict] = None
        if isinstance(payload, dict) and isinstance(payload.get("signals"), dict):
            raw_signals = payload["signals"]
            if isinstance(payload.get("metadata"), dict):
                metadata = deepcopy(payload["metadata"])
        elif isinstance(payload, dict):
            raw_signals = payload
        else:
            raise SignalStoreError(f"Snapshot file {self.path} must contain a JSON object.")

        cleaned: dict[str, dict] = {}
        for key, entry in raw_signals.items():
            if not isinstance(entry, dict):
                raise SignalStoreError(f"Snapshot entry for {key!r} must be an object.")
            cleaned[str(key)] = deepcopy(entry)
        return cleaned, metadata

    def _read_snapshot_unlocked(self) -> dict[str, dict]:
        cleaned, _ = self._read_file_unlocked()
        return cleaned

    def _write_snapshot_unlocked(self, signals: dict[str, dict], metadata: Optional[dict] = None) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        doc: dict[str, Any] = {
            "version": 1,
            "updated_at": _format_ts(self._clock()),
        }
        if metadata is not None:
            doc["metadata"] = deepcopy(metadata)
        doc["signals"] = dict(sorted(signals.items()))
        self.path.write_text(json.dumps(doc, indent=2, ensure_ascii=False), encoding="utf-8")

    def get_metadata(self) -> Optional[dict]:
        with self._lock:
            _, metadata = self._read_file_unlocked()
            return deepcopy(metadata)

    def load_all(self, *, now: Optional[datetime] = None) -> dict[str, dict]:
        """Read all cached signal entries offline in a single file pass (no network calls)."""

        check_now = now or self._clock()
        with self._lock:
            signals, _ = self._read_file_unlocked()

        out: dict[str, dict] = {}
        for key, raw in signals.items():
            entry = deepcopy(raw)
            by_source = entry.get("sources")
            if isinstance(by_source, dict) and by_source:
                best_src = min(by_source, key=_source_rank)
                chosen = deepcopy(by_source[best_src])
                if "season" not in chosen and "season" in entry:
                    chosen["season"] = deepcopy(entry["season"])
                if not chosen.get("season_note"):
                    chosen["season_note"] = next(
                        (s.get("season_note") for s in by_source.values() if s.get("season_note")),
                        entry.get("season_note"),
                    )
                if "poi_id" not in chosen and entry.get("poi_id"):
                    chosen["poi_id"] = entry["poi_id"]
            else:
                chosen = entry
            chosen["stale"] = is_stale(chosen, now=check_now)
            out[key] = chosen
            if chosen.get("poi_id") and chosen["poi_id"] not in out:
                out[chosen["poi_id"]] = chosen
        return out

    def set_metadata(self, metadata: dict) -> None:
        with self._lock:
            signals, _ = self._read_file_unlocked()
            self._write_snapshot_unlocked(signals, metadata=metadata)

    def _resolve_entry_key(self, signals: dict[str, dict], identifier: str) -> Optional[str]:
        if identifier in signals:
            return identifier
        for key, entry in signals.items():
            if entry.get("poi_id") == identifier:
                return key
        return None

    def get(self, poi_key: str, *, source: Optional[str] = None, now: Optional[datetime] = None) -> Optional[dict]:
        if not isinstance(poi_key, str) or not poi_key.strip():
            return None
        identifier = poi_key.strip()
        with self._lock:
            signals, by_poi = self._cached_signals_unlocked()
            matched_key = identifier if identifier in signals else by_poi.get(identifier)
            if matched_key is None:
                return None
            entry = deepcopy(signals[matched_key])

        by_source = entry.get("sources")
        if isinstance(by_source, dict) and by_source:
            if source is not None:
                if source not in by_source:
                    return None
                chosen = deepcopy(by_source[source])
            else:
                best_src = min(by_source, key=_source_rank)
                chosen = deepcopy(by_source[best_src])
            if "season" not in chosen and "season" in entry:
                chosen["season"] = deepcopy(entry["season"])
            if source is None and not chosen.get("season_note"):
                chosen["season_note"] = next(
                    (s.get("season_note") for s in by_source.values() if s.get("season_note")),
                    entry.get("season_note"),
                )
            if "poi_id" not in chosen and entry.get("poi_id"):
                chosen["poi_id"] = entry["poi_id"]
        else:
            if source is not None and entry.get("source") != source:
                return None
            chosen = entry

        chosen["stale"] = is_stale(chosen, now=now or self._clock())
        return chosen

    def upsert(self, row: dict) -> dict:
        now = self._clock()
        clean = normalize_signal_row(row, now=now)
        poi_key = clean["poi_key"]

        with self._lock:
            signals, metadata = self._read_file_unlocked()
            existing_key = self._resolve_entry_key(signals, poi_key)
            if existing_key is None and clean.get("poi_id"):
                existing_key = self._resolve_entry_key(signals, clean["poi_id"])

            target_key = existing_key or poi_key
            existing = signals.get(target_key)
            sources_map: dict[str, dict] = {}
            preserved_season = clean.get("season")
            preserved_season_note = clean.get("season_note")
            preserved_poi_id = clean.get("poi_id")

            if existing is not None:
                if preserved_season is None and existing.get("season") is not None:
                    preserved_season = deepcopy(existing["season"])
                if not preserved_season_note and existing.get("season_note"):
                    preserved_season_note = existing["season_note"]
                if not preserved_poi_id and existing.get("poi_id"):
                    preserved_poi_id = existing["poi_id"]
                if isinstance(existing.get("sources"), dict):
                    sources_map = deepcopy(existing["sources"])
                elif existing.get("source"):
                    legacy = {k: v for k, v in existing.items() if k != "sources"}
                    sources_map[existing["source"]] = legacy

            source_entry = {k: v for k, v in clean.items() if k != "season"}
            sources_map[clean["source"]] = source_entry

            best_src = min(sources_map, key=_source_rank)
            merged = deepcopy(sources_map[best_src])
            if preserved_poi_id:
                merged["poi_id"] = preserved_poi_id
            if not merged.get("season_note") and preserved_season_note:
                merged["season_note"] = preserved_season_note
            if preserved_season is not None:
                merged["season"] = preserved_season
            if len(sources_map) > 1:
                merged["sources"] = sources_map

            signals[target_key] = merged
            self._write_snapshot_unlocked(signals, metadata=metadata)

        result = deepcopy(clean)
        if preserved_season is not None and "season" not in result:
            result["season"] = preserved_season
        result["stale"] = is_stale(result, now=now)
        return result


class PgSignalStore:
    """Postgres-backed signal store using ``orbis_place_signals`` (and optional ``orbis_place_season``)."""

    def __init__(
        self,
        dsn: str,
        connect: Optional[Callable] = None,
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        if connect is None:
            import psycopg

            self._connect = psycopg.connect
        else:
            self._connect = connect
        self._dsn = dsn
        self._clock = clock

    def check(self) -> None:
        with self._connect(self._dsn) as conn:
            missing = [
                t for t in REQUIRED_TABLES
                if conn.execute("SELECT to_regclass(%s)", (f"public.{t}",)).fetchone()[0] is None
            ]
        if missing:
            raise RuntimeError(f"Missing signal tables: {', '.join(missing)}. Run fetch_engine schema migration first.")

    def get(self, poi_key: str, *, source: Optional[str] = None, now: Optional[datetime] = None) -> Optional[dict]:
        if not isinstance(poi_key, str) or not poi_key.strip():
            return None
        key = poi_key.strip()
        with self._connect(self._dsn) as conn:
            if source is not None:
                rows = conn.execute(
                    "SELECT poi_key, source, rating, rating_count, price_level, season_note, fetched_at, expires_at "
                    "FROM orbis_place_signals WHERE poi_key = %s AND source = %s",
                    (key, source),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT poi_key, source, rating, rating_count, price_level, season_note, fetched_at, expires_at "
                    "FROM orbis_place_signals WHERE poi_key = %s",
                    (key,),
                ).fetchall()

            if not rows:
                return None

            chosen = min(rows, key=lambda r: _source_rank(str(r[1])))
            season_rows = []
            has_season_table = conn.execute("SELECT to_regclass('public.orbis_place_season')").fetchone()
            if has_season_table and has_season_table[0] is not None:
                season_rows = conn.execute(
                    "SELECT month, hazard, hazard_level, demand_index, source, source_url "
                    "FROM orbis_place_season WHERE poi_key = %s ORDER BY month",
                    (key,),
                ).fetchall()

        fetched_at = _format_ts(_parse_ts(chosen[6], "fetched_at"))
        expires_at = _format_ts(_parse_ts(chosen[7], "expires_at"))
        season_note = chosen[5] or next((r[5] for r in rows if r[5]), None)
        out: dict[str, Any] = {
            "poi_key": chosen[0],
            "source": chosen[1],
            "rating": float(chosen[2]) if chosen[2] is not None else None,
            "rating_count": int(chosen[3]) if chosen[3] is not None else None,
            "price_level": int(chosen[4]) if chosen[4] is not None else None,
            "season_note": season_note,
            "fetched_at": fetched_at,
            "expires_at": expires_at,
        }
        if season_rows:
            out["season"] = [
                {
                    "month": int(s[0]),
                    "hazard": float(s[1]) if s[1] is not None else None,
                    "hazard_level": s[2],
                    "demand_index": float(s[3]) if s[3] is not None else None,
                    "source": s[4],
                    **({"source_url": s[5]} if s[5] else {}),
                }
                for s in season_rows
            ]
        out["stale"] = is_stale(out, now=now or self._clock())
        return out

    def load_all(self, *, now: Optional[datetime] = None) -> dict[str, dict]:
        """Load all rows from orbis_place_signals (and orbis_place_season) in bulk offline."""

        check_now = now or self._clock()
        with self._connect(self._dsn) as conn:
            sig_rows = conn.execute(
                "SELECT poi_key, source, rating, rating_count, price_level, season_note, fetched_at, expires_at "
                "FROM orbis_place_signals"
            ).fetchall()
            season_by_key: dict[str, list[dict]] = {}
            has_season_table = conn.execute("SELECT to_regclass('public.orbis_place_season')").fetchone()
            if has_season_table and has_season_table[0] is not None:
                for s in conn.execute(
                    "SELECT poi_key, month, hazard, hazard_level, demand_index, source, source_url "
                    "FROM orbis_place_season ORDER BY poi_key, month"
                ).fetchall():
                    season_by_key.setdefault(s[0], []).append({
                        "month": int(s[1]),
                        "hazard": float(s[2]) if s[2] is not None else None,
                        "hazard_level": s[3],
                        "demand_index": float(s[4]) if s[4] is not None else None,
                        "source": s[5],
                        **({"source_url": s[6]} if s[6] else {}),
                    })

        grouped: dict[str, list[tuple]] = {}
        for r in sig_rows:
            grouped.setdefault(r[0], []).append(r)

        out: dict[str, dict] = {}
        for key, rows in grouped.items():
            chosen = min(rows, key=lambda r: _source_rank(str(r[1])))
            season_note = chosen[5] or next((r[5] for r in rows if r[5]), None)
            item: dict[str, Any] = {
                "poi_key": chosen[0],
                "source": chosen[1],
                "rating": float(chosen[2]) if chosen[2] is not None else None,
                "rating_count": int(chosen[3]) if chosen[3] is not None else None,
                "price_level": int(chosen[4]) if chosen[4] is not None else None,
                "season_note": season_note,
                "fetched_at": _format_ts(_parse_ts(chosen[6], "fetched_at")),
                "expires_at": _format_ts(_parse_ts(chosen[7], "expires_at")),
            }
            if key in season_by_key:
                item["season"] = season_by_key[key]
            item["stale"] = is_stale(item, now=check_now)
            out[key] = item
        return out

    def upsert(self, row: dict) -> dict:
        now = self._clock()
        clean = normalize_signal_row(row, now=now)
        with self._connect(self._dsn) as conn:
            conn.execute(
                "INSERT INTO orbis_place_signals (poi_key, source, rating, rating_count, price_level, season_note, fetched_at, expires_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) "
                "ON CONFLICT (poi_key, source) DO UPDATE SET "
                "rating = EXCLUDED.rating, rating_count = EXCLUDED.rating_count, "
                "price_level = EXCLUDED.price_level, season_note = EXCLUDED.season_note, "
                "fetched_at = EXCLUDED.fetched_at, expires_at = EXCLUDED.expires_at",
                (
                    clean["poi_key"],
                    clean["source"],
                    clean["rating"],
                    clean["rating_count"],
                    clean["price_level"],
                    clean["season_note"],
                    clean["fetched_at"],
                    clean["expires_at"],
                ),
            )
            if clean.get("season"):
                for item in clean["season"]:
                    conn.execute(
                        "INSERT INTO orbis_place_season (poi_key, month, hazard, hazard_level, demand_index, source, source_url, updated_at) "
                        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) "
                        "ON CONFLICT (poi_key, month) DO UPDATE SET "
                        "hazard = EXCLUDED.hazard, hazard_level = EXCLUDED.hazard_level, "
                        "demand_index = EXCLUDED.demand_index, source = EXCLUDED.source, "
                        "source_url = EXCLUDED.source_url, updated_at = EXCLUDED.updated_at",
                        (
                            clean["poi_key"],
                            item["month"],
                            item.get("hazard"),
                            item.get("hazard_level"),
                            item.get("demand_index"),
                            item.get("source", "estimate"),
                            item.get("source_url"),
                            clean["fetched_at"],
                        ),
                    )

        clean["stale"] = is_stale(clean, now=now)
        return clean


def seed_snapshot_to_pg(
    pg_store: PgSignalStore,
    *,
    snapshot_path: Optional[Path] = None,
    snapshot_store: Optional[JsonSignalStore] = None,
    preserve_existing: bool = True,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Safely migrate/seed cached JSON signals and monthly season rows into PostgreSQL without duplicates."""

    json_store = snapshot_store or JsonSignalStore(snapshot_path, clock=pg_store._clock)
    raw_signals, _ = json_store._read_file_unlocked()

    now = pg_store._clock()
    signal_writes: list[dict[str, Any]] = []
    season_writes: list[tuple[str, dict[str, Any], str]] = []

    signals_inserted = 0
    signals_updated = 0
    signals_preserved = 0
    season_inserted = 0
    season_updated = 0
    season_preserved = 0

    with pg_store._connect(pg_store._dsn) as conn:
        missing = [
            t
            for t in ("orbis_place_signals", "orbis_place_season")
            if (row := conn.execute("SELECT to_regclass(%s)", (f"public.{t}",)).fetchone()) is None or row[0] is None
        ]
        if missing and not dry_run:
            raise RuntimeError(
                f"Missing signal tables: {', '.join(missing)}. Run fetch_engine schema migration first."
            )

        existing_signals: dict[tuple[str, str], datetime] = {}
        if "orbis_place_signals" not in missing:
            for row in conn.execute("SELECT poi_key, source, fetched_at FROM orbis_place_signals").fetchall():
                existing_signals[(str(row[0]), str(row[1]))] = _parse_ts(row[2], "fetched_at")

        existing_seasons: set[tuple[str, int]] = set()
        if "orbis_place_season" not in missing:
            existing_seasons = {
                (str(row[0]), int(row[1]))
                for row in conn.execute("SELECT poi_key, month FROM orbis_place_season").fetchall()
            }

        seen_snapshot_sig_pks: set[tuple[str, str]] = set()
        seen_snapshot_season_pks: set[tuple[str, int]] = set()
        duplicates_or_conflicts = 0
        validation_errors: list[str] = []

        for snap_key, entry in raw_signals.items():
            try:
                poi_key = resolve_poi_key({**entry, "poi_key": entry.get("poi_key") or snap_key})
            except SignalStoreError as exc:
                validation_errors.append(f"{snap_key}: {exc}")
                continue
            by_source = entry.get("sources")
            if isinstance(by_source, dict) and by_source:
                raw_source_rows = [
                    {
                        **dict(src_entry),
                        "poi_key": src_entry.get("poi_key") or poi_key,
                        "season_note": src_entry.get("season_note") or entry.get("season_note"),
                    }
                    for src_entry in by_source.values()
                    if isinstance(src_entry, dict)
                ]
            else:
                raw_source_rows = [{**dict(entry), "poi_key": poi_key}]

            newest_ts = _format_ts(now)
            newest_dt: Optional[datetime] = None
            for raw_row in raw_source_rows:
                try:
                    clean = normalize_signal_row(raw_row, now=now)
                except SignalStoreError as exc:
                    validation_errors.append(f"{poi_key}: {exc}")
                    continue
                incoming_dt = _parse_ts(clean["fetched_at"], "fetched_at")
                if newest_dt is None or incoming_dt > newest_dt:
                    newest_dt = incoming_dt
                    newest_ts = clean["fetched_at"]

                sig_pk = (clean["poi_key"], clean["source"])
                if sig_pk in seen_snapshot_sig_pks:
                    duplicates_or_conflicts += 1
                    continue
                seen_snapshot_sig_pks.add(sig_pk)

                existing_dt = existing_signals.get(sig_pk)
                if existing_dt is not None:
                    if preserve_existing and existing_dt >= incoming_dt:
                        signals_preserved += 1
                        continue
                    signals_updated += 1
                else:
                    signals_inserted += 1
                existing_signals[sig_pk] = incoming_dt
                signal_writes.append(clean)

            try:
                season_list = normalize_season(entry.get("season"))
            except SignalStoreError as exc:
                validation_errors.append(f"{poi_key} season: {exc}")
                season_list = None
            if season_list:
                for item in season_list:
                    season_pk = (poi_key, int(item["month"]))
                    if season_pk in seen_snapshot_season_pks:
                        duplicates_or_conflicts += 1
                        continue
                    seen_snapshot_season_pks.add(season_pk)
                    if season_pk in existing_seasons:
                        if preserve_existing:
                            season_preserved += 1
                            continue
                        season_updated += 1
                    else:
                        season_inserted += 1
                    existing_seasons.add(season_pk)
                    season_writes.append((poi_key, item, newest_ts))

        if not dry_run and validation_errors:
            raise SignalStoreError(f"Snapshot validation failed: {validation_errors[0]}")

        if not dry_run:
            for clean in signal_writes:
                conn.execute(
                    "INSERT INTO orbis_place_signals (poi_key, source, rating, rating_count, price_level, season_note, fetched_at, expires_at) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) "
                    "ON CONFLICT (poi_key, source) DO UPDATE SET "
                    "rating = EXCLUDED.rating, rating_count = EXCLUDED.rating_count, "
                    "price_level = EXCLUDED.price_level, season_note = EXCLUDED.season_note, "
                    "fetched_at = EXCLUDED.fetched_at, expires_at = EXCLUDED.expires_at",
                    (
                        clean["poi_key"],
                        clean["source"],
                        clean["rating"],
                        clean["rating_count"],
                        clean["price_level"],
                        clean["season_note"],
                        clean["fetched_at"],
                        clean["expires_at"],
                    ),
                )
            for s_key, item, updated_at in season_writes:
                conn.execute(
                    "INSERT INTO orbis_place_season (poi_key, month, hazard, hazard_level, demand_index, source, source_url, updated_at) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) "
                    "ON CONFLICT (poi_key, month) DO UPDATE SET "
                    "hazard = EXCLUDED.hazard, hazard_level = EXCLUDED.hazard_level, "
                    "demand_index = EXCLUDED.demand_index, source = EXCLUDED.source, "
                    "source_url = EXCLUDED.source_url, updated_at = EXCLUDED.updated_at",
                    (
                        s_key,
                        item["month"],
                        item.get("hazard"),
                        item.get("hazard_level"),
                        item.get("demand_index"),
                        item.get("source", "estimate"),
                        item.get("source_url"),
                        updated_at,
                    ),
                )

    return {
        "dry_run": dry_run,
        "preserve_existing": preserve_existing,
        "missing_tables": missing,
        "total_snapshot_entries": len(raw_signals),
        "signals_inserted": signals_inserted,
        "signals_updated": signals_updated,
        "signals_preserved": signals_preserved,
        "season_inserted": season_inserted,
        "season_updated": season_updated,
        "season_preserved": season_preserved,
        "duplicates_or_conflicts": duplicates_or_conflicts,
        "validation_errors": validation_errors,
    }


def make_signal_store_with_status(
    store: Optional[str] = None,
    dsn: Optional[str] = None,
    snapshot_path: Optional[Path] = None,
    connect: Optional[Callable] = None,
) -> tuple[SignalStore, str, Optional[str]]:
    """Select JsonSignalStore or PgSignalStore using the ITINERARY_STORE rule."""

    kind = (store or os.getenv("ITINERARY_STORE") or "memory").strip().lower()
    if kind not in STORES:
        raise ValueError(f"Unknown ITINERARY_STORE '{kind}'. Expected one of: {', '.join(STORES)}.")

    if kind == "memory":
        return JsonSignalStore(snapshot_path), "memory", None

    resolved_dsn = (dsn or os.getenv("DATABASE_URL") or "").strip()
    if not resolved_dsn:
        reason = "ITINERARY_STORE=postgres but DATABASE_URL is not set"
    else:
        try:
            pg_store = PgSignalStore(resolved_dsn, connect=connect)
            pg_store.check()
            return pg_store, "postgres", None
        except Exception as exc:
            reason = f"Postgres signal store unavailable ({type(exc).__name__}: {exc})"

    logger.warning("%s; falling back to JsonSignalStore (%s).", reason, snapshot_path or DEFAULT_SNAPSHOT_PATH)
    return JsonSignalStore(snapshot_path), "memory_fallback", reason


def make_signal_store(
    store: Optional[str] = None,
    dsn: Optional[str] = None,
    snapshot_path: Optional[Path] = None,
    connect: Optional[Callable] = None,
) -> SignalStore:
    signal_store, _, _ = make_signal_store_with_status(
        store=store,
        dsn=dsn,
        snapshot_path=snapshot_path,
        connect=connect,
    )
    return signal_store
