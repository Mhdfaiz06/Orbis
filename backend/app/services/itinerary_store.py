"""
Itinerary persistence behind a small interface.

The demo uses InMemoryItineraryRepository; a Postgres implementation
can replace it later without touching the planner or the routes.
"""

from __future__ import annotations

import threading
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Optional, Protocol

from ..scheduling.models import POI, Itinerary


class ItineraryNotFound(KeyError):
    pass


@dataclass
class StoredItinerary:
    itinerary_id: str
    region: str
    preferences: dict
    itinerary: Itinerary
    # Every recommended POI (scheduler form); the replan candidate pool.
    pois: list[POI]
    # poi_id -> recommender reason, shown next to each visit.
    reasons: dict[str, str] = field(default_factory=dict)
    trip_budget: float = 0.0
    violations: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    # Travel matrix used to schedule (OSRM or fallback); reused by replans.
    travel_matrix: dict = field(default_factory=dict)
    # {"source": osrm|cache|haversine|haversine_fallback, "warning": str|None}
    routing: dict = field(default_factory=dict)
    # day -> routing.DayRoute (geometry + legs)
    day_routes: dict = field(default_factory=dict)
    # routing.Point of the day origin (id routing.START_ID)
    start: Optional[object] = None
    # POI ids whose entry_cost is a curated value (others are the 0 default).
    known_cost_ids: set = field(default_factory=set)


class ItineraryRepository(Protocol):
    def get(self, itinerary_id: str) -> StoredItinerary:
        ...

    def save(self, stored: StoredItinerary) -> None:
        ...


class InMemoryItineraryRepository:
    """Process-local store; copies on read and write so callers cannot mutate it."""

    def __init__(self) -> None:
        self._items: dict[str, StoredItinerary] = {}
        self._lock = threading.Lock()

    def get(self, itinerary_id: str) -> StoredItinerary:
        with self._lock:
            if itinerary_id not in self._items:
                raise ItineraryNotFound(itinerary_id)

            return deepcopy(self._items[itinerary_id])

    def save(self, stored: StoredItinerary) -> None:
        with self._lock:
            self._items[stored.itinerary_id] = deepcopy(stored)
