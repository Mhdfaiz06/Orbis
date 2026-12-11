"""Monthly Google Places budget per SKU tier, persisted so a restart never resets it.

Two tables (Postgres: backend/app/services/schema_orbis.sql; otherwise one SQLite file, PLACES_LEDGER_PATH):
  orbis_places_usage (month, tier, count, last_call_at)       month in Kerala time, "2026-12"
  orbis_places_calls (ts, place_id, groups, tier, trigger, status, ms)   every call and every refusal; no secrets

Caps (defaults under Google's global free quotas, see PHASE_G_REPORT.md step 0):
  PLACES_MONTHLY_CAP_HIGH  700   Enterprise (hours, rating, contact)      free quota 1,000
  PLACES_MONTHLY_CAP_MID   3500  Pro (status, display name, maps link)    free quota 5,000
  PLACES_MONTHLY_CAP_LOW   8000  Essentials (location, address, types)    free quota 10,000
IDs Only (Text Search with places.id) is free and unlimited: logged, never capped.
A daily soft cap of monthly / 30 x 2 stops one busy day from using up the month. When the month's high-tier use passes
PLACES_TIGHT_PCT (default 80 %), only active-trip triggers may still call (plan commit, day of travel).
At a cap no call is made; the caller serves cache or free data and gets the reason.
"""

from __future__ import annotations

import math
import os
import sqlite3
from contextlib import closing
import threading
from calendar import monthrange
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Optional, Protocol

from .fields import ATMOSPHERE, ENTERPRISE, ESSENTIALS, IDS_ONLY, PRO

KERALA = timezone(timedelta(hours=5, minutes=30))

# Budget classes: which cap a tier counts against.
HIGH, MID, LOW, FREE = "high", "mid", "low", "free"
CLASS_OF_TIER = {ATMOSPHERE: HIGH, ENTERPRISE: HIGH, PRO: MID, ESSENTIALS: LOW, IDS_ONLY: FREE}
CLASS_LABEL = {HIGH: "Enterprise (hours, rating, contact)", MID: "Pro (status, name, Maps link)",
               LOW: "Essentials (location, address)", FREE: "IDs only (free)"}
DEFAULT_CAPS = {HIGH: 700, MID: 3500, LOW: 8000}
FREE_QUOTA = {HIGH: 1000, MID: 5000, LOW: 10000}

# Triggers (policy.py) that may still call when the budget is tight.
PRIORITY_TRIGGERS = frozenset({"plan_commit", "day_of_travel"})

# Refusal reasons returned to callers (and shown in the app).
BUDGET_PAUSED, DAILY_CAP, BUDGET_TIGHT = "budget_paused", "daily_cap", "budget_tight"


def _env_int(name: str, default: int) -> int:
    try:
        return int((os.getenv(name) or "").strip() or default)
    except ValueError:
        return default


def kerala_now() -> datetime:
    return datetime.now(KERALA).replace(tzinfo=None, microsecond=0)


class Ledger(Protocol):
    def take(self, month: str, day: str, klass: str, cap: int, day_cap: int, at: str) -> Optional[str]: ...
    def used(self, month: str) -> dict[str, int]: ...
    def used_on(self, day: str) -> dict[str, int]: ...
    def log(self, row: dict) -> None: ...
    def calls(self, limit: int = 50) -> list[dict]: ...


class MemoryLedger:
    """Tests only: same rules, lost on restart."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._usage: dict[tuple[str, str], int] = {}
        self._calls: list[dict] = []

    def take(self, month, day, klass, cap, day_cap, at):
        with self._lock:
            if self._usage.get((month, klass), 0) >= cap:
                return BUDGET_PAUSED
            if self._day(day, klass) >= day_cap:
                return DAILY_CAP
            self._usage[(month, klass)] = self._usage.get((month, klass), 0) + 1
            self._usage[(day, klass)] = self._usage.get((day, klass), 0) + 1
            return None

    def _day(self, day, klass):
        return self._usage.get((day, klass), 0)

    def used(self, month):
        with self._lock:
            return {k: n for (m, k), n in self._usage.items() if m == month}

    def used_on(self, day):
        with self._lock:
            return {k: n for (d, k), n in self._usage.items() if d == day}

    def log(self, row):
        with self._lock:
            self._calls.append(dict(row))

    def calls(self, limit=50):
        with self._lock:
            return [dict(r) for r in self._calls[-limit:]][::-1]


class _Conn:
    """A SQLite connection that commits and closes when the block ends (the plain one stays open on Windows)."""

    def __init__(self, path: Path) -> None:
        self.c = sqlite3.connect(path, timeout=5)

    def __enter__(self):
        return self.c

    def __exit__(self, kind, value, tb):
        try:
            if kind is None:
                self.c.commit()
            else:
                self.c.rollback()
        finally:
            self.c.close()


class SqliteLedger:
    """The ledger in one local SQLite file (memory itinerary store): survives restarts on this machine."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()
        self._ready = False

    def _conn(self):
        if not self._ready:  # created on first use, so importing the app never writes a file
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._ready = True
            with closing(sqlite3.connect(self.path, timeout=5)) as c, c:
                self._create(c)
        return _Conn(self.path)

    @staticmethod
    def _create(c) -> None:
        c.execute("create table if not exists orbis_places_usage (month text not null, tier text not null, "
                  "count integer not null default 0, last_call_at text, primary key (month, tier))")
        c.execute("create table if not exists orbis_places_calls (id integer primary key autoincrement, "
                  "ts text not null, place_id text, groups text, tier text, trigger text, status text, ms integer)")

    def take(self, month, day, klass, cap, day_cap, at):
        with self._lock, self._conn() as c:
            row = c.execute("select count from orbis_places_usage where month = ? and tier = ?", (month, klass)).fetchone()
            if (row[0] if row else 0) >= cap:
                return BUDGET_PAUSED
            drow = c.execute("select count from orbis_places_usage where month = ? and tier = ?", (day, klass)).fetchone()
            if (drow[0] if drow else 0) >= day_cap:
                return DAILY_CAP
            for key in (month, day):  # the day row uses the same table with a "YYYY-MM-DD" key
                c.execute("insert into orbis_places_usage (month, tier, count, last_call_at) values (?, ?, 1, ?) "
                          "on conflict (month, tier) do update set count = count + 1, last_call_at = excluded.last_call_at",
                          (key, klass, at))
            return None

    def used(self, month):
        with self._lock, self._conn() as c:
            return dict(c.execute("select tier, count from orbis_places_usage where month = ?", (month,)).fetchall())

    def used_on(self, day):
        return self.used(day)

    def log(self, row):
        with self._lock, self._conn() as c:
            c.execute("insert into orbis_places_calls (ts, place_id, groups, tier, trigger, status, ms) values (?, ?, ?, ?, ?, ?, ?)",
                      (row["ts"], row.get("place_id"), row.get("groups"), row.get("tier"), row.get("trigger"),
                       row.get("status"), row.get("ms")))

    def calls(self, limit=50):
        with self._lock, self._conn() as c:
            rows = c.execute("select ts, place_id, groups, tier, trigger, status, ms from orbis_places_calls "
                             "order by id desc limit ?", (limit,)).fetchall()
        keys = ("ts", "place_id", "groups", "tier", "trigger", "status", "ms")
        return [dict(zip(keys, r)) for r in rows]


class PostgresLedger:
    def __init__(self, dsn: str, connect=None) -> None:
        import psycopg

        self._dsn = dsn
        self._connect = connect or psycopg.connect

    def take(self, month, day, klass, cap, day_cap, at):
        with self._connect(self._dsn) as conn:
            for key, limit, reason in ((month, cap, BUDGET_PAUSED), (day, day_cap, DAILY_CAP)):
                conn.execute("insert into orbis_places_usage (month, tier, count) values (%s, %s, 0) "
                             "on conflict (month, tier) do nothing", (key, klass))
                row = conn.execute("select count from orbis_places_usage where month = %s and tier = %s for update",
                                   (key, klass)).fetchone()
                if row[0] >= limit:
                    conn.rollback()
                    return reason
            conn.execute("update orbis_places_usage set count = count + 1, last_call_at = %s "
                         "where tier = %s and month in (%s, %s)", (at, klass, month, day))
        return None

    def used(self, month):
        with self._connect(self._dsn) as conn:
            return dict(conn.execute("select tier, count from orbis_places_usage where month = %s", (month,)).fetchall())

    def used_on(self, day):
        return self.used(day)

    def log(self, row):
        with self._connect(self._dsn) as conn:
            conn.execute("insert into orbis_places_calls (ts, place_id, groups, tier, trigger, status, ms) "
                         "values (%s, %s, %s, %s, %s, %s, %s)",
                         (row["ts"], row.get("place_id"), row.get("groups"), row.get("tier"), row.get("trigger"),
                          row.get("status"), row.get("ms")))

    def calls(self, limit=50):
        with self._connect(self._dsn) as conn:
            rows = conn.execute("select ts, place_id, groups, tier, trigger, status, ms from orbis_places_calls "
                                "order by id desc limit %s", (limit,)).fetchall()
        keys = ("ts", "place_id", "groups", "tier", "trigger", "status", "ms")
        return [dict(zip(keys, (str(v) if k == "ts" else v for k, v in zip(keys, r)))) for r in rows]


def make_ledger(store_kind: str, dsn: Optional[str] = None) -> Ledger:
    if store_kind == "postgres" and dsn:
        return PostgresLedger(dsn)
    return SqliteLedger(os.getenv("PLACES_LEDGER_PATH") or ".state/places_ledger.sqlite3")


class Budget:
    def __init__(self, ledger: Ledger, clock: Callable[[], datetime] = kerala_now,
                 caps: Optional[dict[str, int]] = None, tight_pct: Optional[int] = None) -> None:
        self.ledger = ledger
        self.clock = clock
        self.caps = caps or {
            HIGH: _env_int("PLACES_MONTHLY_CAP_HIGH", DEFAULT_CAPS[HIGH]),
            MID: _env_int("PLACES_MONTHLY_CAP_MID", DEFAULT_CAPS[MID]),
            LOW: _env_int("PLACES_MONTHLY_CAP_LOW", DEFAULT_CAPS[LOW]),
        }
        self.tight_pct = tight_pct if tight_pct is not None else _env_int("PLACES_TIGHT_PCT", 80)

    def day_cap(self, klass: str) -> int:
        return max(1, math.ceil(self.caps[klass] / 30 * 2))

    def _keys(self) -> tuple[str, str, str]:
        now = self.clock()
        return now.strftime("%Y-%m"), now.strftime("%Y-%m-%d"), now.isoformat(timespec="seconds")

    def take(self, tier: str, trigger: str) -> Optional[str]:
        """Count one call of this tier, or return why it may not be made (nothing counted then)."""
        klass = CLASS_OF_TIER[tier]
        if klass == FREE:
            return None
        month, day, at = self._keys()
        if self.ledger.used(month).get(klass, 0) >= self.caps[klass]:
            return BUDGET_PAUSED  # the month is used up: that, not "tight", is the reason
        if trigger not in PRIORITY_TRIGGERS and self.tight(klass, month):
            return BUDGET_TIGHT
        return self.ledger.take(month, day, klass, self.caps[klass], self.day_cap(klass), at)

    def tight(self, klass: str = HIGH, month: Optional[str] = None) -> bool:
        month = month or self._keys()[0]
        return self.ledger.used(month).get(klass, 0) >= self.caps[klass] * self.tight_pct / 100

    def would_refuse(self, tier: str, trigger: str) -> Optional[str]:
        """The reason take() would give, without counting (for button states)."""
        klass = CLASS_OF_TIER[tier]
        if klass == FREE:
            return None
        month, day, _ = self._keys()
        if self.ledger.used(month).get(klass, 0) >= self.caps[klass]:
            return BUDGET_PAUSED
        if self.ledger.used_on(day).get(klass, 0) >= self.day_cap(klass):
            return DAILY_CAP
        if trigger not in PRIORITY_TRIGGERS and self.tight(klass, month):
            return BUDGET_TIGHT
        return None

    def log(self, place_id: Optional[str], groups: str, tier: str, trigger: str, status: str, ms: int = 0) -> None:
        self.ledger.log({"ts": self._keys()[2], "place_id": place_id, "groups": groups, "tier": tier,
                         "trigger": trigger, "status": status, "ms": ms})

    def status(self) -> dict:
        now = self.clock()
        month, day, _ = self._keys()
        used, today = self.ledger.used(month), self.ledger.used_on(day)
        tiers = [{"tier": k, "label": CLASS_LABEL[k], "used": used.get(k, 0), "cap": self.caps[k],
                  "free_quota": FREE_QUOTA[k], "today": today.get(k, 0), "day_cap": self.day_cap(k)}
                 for k in (HIGH, MID, LOW)]
        high = tiers[0]
        paused = high["used"] >= high["cap"]
        reason = BUDGET_PAUSED if paused else DAILY_CAP if high["today"] >= high["day_cap"] else (
            BUDGET_TIGHT if self.tight(HIGH, month) else None)
        return {"month": month, "days_left": monthrange(now.year, now.month)[1] - now.day + 1, "tiers": tiers,
                "paused": paused, "reason": reason}
