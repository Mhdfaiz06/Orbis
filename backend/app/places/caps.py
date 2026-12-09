"""Per-day request caps (Google Places, web search, live traffic), counted in the store (api_usage_daily) so they
survive restarts in Postgres mode. Over the cap the caller serves its cache or base record."""

from __future__ import annotations

from datetime import date
from typing import Callable


class DailyCap:
    def __init__(self, store, counter: str, limit: int, today: Callable[[], date] = date.today) -> None:
        self.store = store
        self.counter = counter
        self.limit = max(0, int(limit))
        self._today = today

    def take(self) -> bool:
        """Count one request; False when today's cap is already used up (nothing counted then)."""
        return self.store.usage_take(self.counter, self._today().isoformat(), self.limit)

    def used(self) -> int:
        return self.store.usage_count(self.counter, self._today().isoformat())

    def status(self) -> dict:
        used = self.used()
        return {"counter": self.counter, "used": used, "limit": self.limit, "left": max(0, self.limit - used)}
