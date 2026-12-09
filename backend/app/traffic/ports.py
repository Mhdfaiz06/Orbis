"""Clean port protocols and in-memory defaults for runtime clock, positions, events, and leg stats."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional, Protocol, runtime_checkable


@runtime_checkable
class Clock(Protocol):
    """Source of current wall-clock time."""

    def now(self) -> datetime: ...


class SystemClock:
    """Default clock returning the current local datetime."""

    def now(self) -> datetime:
        return datetime.now()


@runtime_checkable
class Positions(Protocol):
    """Latest traveller position lookup per itinerary."""

    def latest(self, itinerary_id: str) -> Optional[dict]: ...


class InMemoryPositions:
    """In-memory store keeping only the latest position per itinerary."""

    def __init__(self, initial: Optional[dict[str, dict]] = None) -> None:
        self._positions: dict[str, dict] = dict(initial) if initial else {}

    def latest(self, itinerary_id: str) -> Optional[dict]:
        return self._positions.get(itinerary_id)

    def put(self, itinerary_id: str, position: dict) -> None:
        self._positions[itinerary_id] = dict(position)


@runtime_checkable
class EventSink(Protocol):
    """Sink for observed runtime events such as completed travel legs."""

    def record(self, event: dict) -> None: ...


class ListEventSink:
    """Default in-memory event sink that appends recorded events to a list."""

    def __init__(self) -> None:
        self.events: list[dict] = []

    def record(self, event: dict) -> None:
        self.events.append(event)


@runtime_checkable
class LegStats(Protocol):
    """Lookup for learned historical travel-time ratios by leg, 2-hour bucket, and day type."""

    def lookup(self, a: Any, b: Any, hour_bucket: int, day_type: str) -> Optional[dict]: ...


class InMemoryLegStats:
    """In-memory leg statistics table keyed by `(a, b, hour_bucket, day_type)`."""

    def __init__(self, stats: Optional[dict[tuple[Any, Any, int, str], dict]] = None) -> None:
        self._stats: dict[tuple[Any, Any, int, str], dict] = dict(stats) if stats else {}

    @staticmethod
    def _key_part(point: Any) -> Any:
        return tuple(point) if isinstance(point, list) else point

    def lookup(self, a: Any, b: Any, hour_bucket: int, day_type: str) -> Optional[dict]:
        return self._stats.get((self._key_part(a), self._key_part(b), hour_bucket, day_type))

    def put(self, a: Any, b: Any, hour_bucket: int, day_type: str, row: dict) -> None:
        self._stats[(self._key_part(a), self._key_part(b), hour_bucket, day_type)] = dict(row)
