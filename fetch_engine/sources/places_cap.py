"""Google Places quota for the M1/M4 tools (place search, import, signal fetch, Google matching): a thin wrapper over
the one persisted Places budget (backend/app/places/budget.py), so every Google call in Orbis is counted in the same
ledger and shows in GET /api/places/budget.

Each call is checked twice before it is made:
  1. PLACES_DAILY_CAP (default 200): all Google Places calls counted today, from any part of Orbis.
  2. The monthly per-tier cap of the ledger (PLACES_MONTHLY_CAP_HIGH / MID / LOW), its daily soft cap, and the
     "tight" rule: past PLACES_TIGHT_PCT only active-trip triggers may call, so scripts and searches stop first.
A refused call is not made and counts nothing; `last_refusal` says why. Calls made are logged in the ledger.

`make_places_daily_cap()` keeps its old keyword arguments (usage_store, usage_path, ...) so callers do not break;
they no longer pick a separate counter file.
"""

from __future__ import annotations

import os
from datetime import date, datetime, time
from typing import Any, Callable, Optional

from backend.app.places.budget import KERALA, Budget, make_ledger
from backend.app.places.fields import PRO

PLACES_USAGE_COUNTER = "google_places"
DEFAULT_PLACES_DAILY_CAP = 200
DAILY_CAP_REFUSAL = "places_daily_cap"
SCRIPT_TRIGGER = "manual_script"  # not a priority trigger: refused once the month is tight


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


class LedgerCap:
    """take() / used() / status() like the old DailyCap, counted in the shared Places ledger."""

    counter = PLACES_USAGE_COUNTER

    def __init__(self, budget: Budget, limit: int, tier: str = PRO, trigger: str = SCRIPT_TRIGGER) -> None:
        self.budget = budget
        self.limit = max(0, int(limit))
        self.tier = tier
        self.trigger = trigger
        self.last_refusal: Optional[str] = None

    def _today(self) -> str:
        return self.budget.clock().strftime("%Y-%m-%d")

    def used(self) -> int:
        """Google Places calls counted today by any part of Orbis."""
        return sum(self.budget.ledger.used_on(self._today()).values())

    def take(self, tier: Optional[str] = None, trigger: Optional[str] = None) -> bool:
        """Count one call of `tier` (default: this cap's), or refuse it (nothing counted, `last_refusal` set)."""
        tier, trigger = tier or self.tier, trigger or self.trigger
        self.last_refusal = None

        if self.used() >= self.limit:
            self.last_refusal = DAILY_CAP_REFUSAL
            self.budget.log(None, "", tier, trigger, DAILY_CAP_REFUSAL)
            return False

        refused = self.budget.take(tier, trigger)
        self.budget.log(None, "", tier, trigger, refused or "called")

        if refused:
            self.last_refusal = refused
            return False

        return True

    def status(self) -> dict:
        used = self.used()
        return {"counter": self.counter, "used": used, "limit": self.limit, "left": max(0, self.limit - used)}


def make_places_daily_cap(
    *,
    tier: str = PRO,
    trigger: str = SCRIPT_TRIGGER,
    budget: Optional[Budget] = None,
    usage_store: Any = None,
    usage_path: Any = None,
    limit: Optional[int] = None,
    today: Optional[Callable[[], date]] = None,
    use_db: bool = False,
    dsn: Optional[str] = None,
    connect: Optional[Callable] = None,
) -> LedgerCap:
    """A LedgerCap over the shared ledger (Postgres when ITINERARY_STORE=postgres or use_db, else the SQLite file at
    PLACES_LEDGER_PATH). `usage_store` and `usage_path` are accepted for old callers and ignored."""

    del usage_store, usage_path, connect

    if budget is None:
        resolved_dsn = (dsn or os.getenv("DATABASE_URL") or "").strip()
        want_pg = use_db or (os.getenv("ITINERARY_STORE") or "").strip().lower() == "postgres"
        ledger = make_ledger("postgres" if want_pg and resolved_dsn else "memory", resolved_dsn or None)
        budget = Budget(ledger, clock=lambda: datetime.combine(today(), time(12), KERALA)) if today else Budget(ledger)

    return LedgerCap(budget, resolve_places_daily_cap(limit), tier=tier, trigger=trigger)
