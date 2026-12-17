from __future__ import annotations

import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional, Protocol

from ..scheduling.models import POI, Itinerary
from . import serialize as ser
from .routing import Point

SOURCES = ("plan", "user_edit", "monitor", "undo", "restore")

# Stored once per itinerary (not per version): matrix, routing source, selection, candidates, matrix points.
ASSET_FIELDS = ("travel_matrix", "routing", "selection", "candidates", "points")


class ItineraryNotFound(KeyError):
    pass


class VersionConflict(RuntimeError):
    """A write was based on a version that is no longer the head."""

    def __init__(self, itinerary_id: str, base_version: Optional[int], head_version: int):
        super().__init__(f"Itinerary {itinerary_id} is at version {head_version}, not {base_version}.")
        self.itinerary_id = itinerary_id
        self.base_version = base_version
        self.head_version = head_version


@dataclass
class StoredItinerary:
    itinerary_id: str
    region: str
    preferences: dict
    itinerary: Itinerary
    pois: list[POI]
    reasons: dict[str, str] = field(default_factory=dict)
    trip_budget: float = 0.0
    violations: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    travel_matrix: dict = field(default_factory=dict)
    routing: dict = field(default_factory=dict)
    day_routes: dict = field(default_factory=dict)
    start: Optional[Point] = None
    known_cost_ids: set = field(default_factory=set)
    # v1 (P2)
    version: int = 1
    parent_version: Optional[int] = None
    source: str = "plan"
    summary: str = ""
    created_at: Optional[datetime] = None
    restored_from: Optional[int] = None
    notes: dict[str, str] = field(default_factory=dict)
    selection: dict = field(default_factory=dict)
    candidates: list[POI] = field(default_factory=list)
    points: list[Point] = field(default_factory=list)
    session_prefs: dict = field(default_factory=dict)
    rejected: set[str] = field(default_factory=set)
    trip_code: Optional[str] = None
    # places past travellers favour (learning/affinity.py) at plan time: the app says "Popular with travellers"
    popular: set[str] = field(default_factory=set)


# serialisation

def payload_to_dict(stored: StoredItinerary) -> dict:
    """Everything that belongs to one version (no matrix)."""

    return {
        "itinerary_id": stored.itinerary_id,
        "region": stored.region,
        "preferences": stored.preferences,
        "itinerary": ser.itinerary_to_dict(stored.itinerary),
        "pois": [ser.poi_to_dict(p) for p in stored.pois],
        "reasons": dict(stored.reasons),
        "trip_budget": stored.trip_budget,
        "violations": list(stored.violations),
        "warnings": list(stored.warnings),
        "day_routes": {str(d): ser.day_route_to_dict(r) for d, r in sorted(stored.day_routes.items())},
        "start": ser.point_to_dict(stored.start),
        "known_cost_ids": sorted(stored.known_cost_ids),
        "version": stored.version,
        "parent_version": stored.parent_version,
        "source": stored.source,
        "summary": stored.summary,
        "created_at": stored.created_at.isoformat() if stored.created_at else None,
        "restored_from": stored.restored_from,
        "notes": dict(stored.notes),
        "session_prefs": stored.session_prefs,
        "rejected": sorted(stored.rejected),
        "trip_code": stored.trip_code,
        "popular": sorted(stored.popular),
    }


def assets_to_dict(stored: StoredItinerary) -> dict:
    return {
        "travel_matrix": ser.matrix_to_list(stored.travel_matrix),
        "routing": dict(stored.routing),
        "selection": stored.selection,
        "candidates": [ser.poi_to_dict(p) for p in stored.candidates],
        "points": [ser.point_to_dict(p) for p in stored.points],
    }


def from_dicts(payload: dict, assets: Optional[dict] = None) -> StoredItinerary:
    assets = assets or {}

    return StoredItinerary(
        itinerary_id=payload["itinerary_id"],
        region=payload["region"],
        preferences=payload["preferences"],
        itinerary=ser.itinerary_from_dict(payload["itinerary"]),
        pois=[ser.poi_from_dict(p) for p in payload["pois"]],
        reasons=dict(payload["reasons"]),
        popular=set(payload.get("popular") or ()),
        trip_budget=payload["trip_budget"],
        violations=list(payload["violations"]),
        warnings=list(payload["warnings"]),
        travel_matrix=ser.matrix_from_list(assets.get("travel_matrix", [])),
        routing=dict(assets.get("routing") or {}),
        day_routes={int(d): ser.day_route_from_dict(r) for d, r in payload["day_routes"].items()},
        start=ser.point_from_dict(payload.get("start")),
        known_cost_ids=set(payload["known_cost_ids"]),
        version=payload["version"],
        parent_version=payload.get("parent_version"),
        source=payload["source"],
        summary=payload.get("summary", ""),
        created_at=datetime.fromisoformat(payload["created_at"]) if payload.get("created_at") else None,
        restored_from=payload.get("restored_from"),
        notes=dict(payload.get("notes", {})),
        selection=assets.get("selection") or {},
        candidates=[ser.poi_from_dict(p) for p in assets.get("candidates", [])],
        points=[ser.point_from_dict(p) for p in assets.get("points", [])],
        session_prefs=payload.get("session_prefs") or {},
        rejected=set(payload.get("rejected", [])),
        trip_code=payload.get("trip_code"),
    )


def to_dict(stored: StoredItinerary) -> dict:
    return {"payload": payload_to_dict(stored), "assets": assets_to_dict(stored)}


def from_dict(data: dict) -> StoredItinerary:
    return from_dicts(data["payload"], data.get("assets"))


def version_row(payload: dict) -> dict:
    return {
        "version": payload["version"],
        "parent_version": payload.get("parent_version"),
        "created_at": payload.get("created_at"),
        "source": payload["source"],
        "summary": payload.get("summary", ""),
    }


# repositories

class ItineraryRepository(Protocol):
    def get(self, itinerary_id: str, version: Optional[int] = None) -> StoredItinerary:
        ...

    def save(self, stored: StoredItinerary, *, source: str, summary: str) -> int:
        ...

    def save_assets(self, stored: StoredItinerary) -> None:
        ...

    def versions(self, itinerary_id: str) -> list[dict]:
        ...

    def head(self, itinerary_id: str) -> int:
        ...

    def head_info(self, itinerary_id: str) -> dict:
        ...


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def stamp_new_version(stored: StoredItinerary, head: Optional[int], source: str, summary: str) -> int:
    """Check `stored.version` (the version the write is based on) against the head; assign the next version."""

    if source not in SOURCES:
        raise ValueError(f"Unknown version source '{source}'. Expected one of: {', '.join(SOURCES)}.")

    if head is not None and stored.version != head:
        raise VersionConflict(stored.itinerary_id, stored.version, head)

    new = 1 if head is None else head + 1
    stored.parent_version = head
    stored.version = new
    stored.itinerary.version = new
    stored.source = source
    stored.summary = summary
    stored.created_at = _now()

    if source != "undo":
        stored.restored_from = None

    return new


class InMemoryItineraryRepository:
    """Process-local store of serialised versions; every read builds fresh objects, so callers cannot mutate it."""

    def __init__(self) -> None:
        self._versions: dict[str, dict[int, dict]] = {}
        self._assets: dict[str, dict] = {}
        self._lock = threading.Lock()

    def _chain(self, itinerary_id: str) -> dict[int, dict]:
        if itinerary_id not in self._versions:
            raise ItineraryNotFound(itinerary_id)

        return self._versions[itinerary_id]

    def get(self, itinerary_id: str, version: Optional[int] = None) -> StoredItinerary:
        with self._lock:
            chain = self._chain(itinerary_id)
            number = max(chain) if version is None else version

            if number not in chain:
                raise ItineraryNotFound(f"{itinerary_id} version {version}")

            return from_dicts(chain[number], self._assets[itinerary_id])

    def save(self, stored: StoredItinerary, *, source: str, summary: str) -> int:
        with self._lock:
            chain = self._versions.get(stored.itinerary_id)
            version = stamp_new_version(stored, max(chain) if chain else None, source, summary)
            self._versions.setdefault(stored.itinerary_id, {})[version] = payload_to_dict(stored)
            self._assets[stored.itinerary_id] = assets_to_dict(stored)
            return version

    def seed(self, stored: StoredItinerary) -> None:
        """Hold `stored` as-is as the head (no stamping): a sandbox for dry runs."""

        with self._lock:
            self._versions[stored.itinerary_id] = {stored.version: payload_to_dict(stored)}
            self._assets[stored.itinerary_id] = assets_to_dict(stored)

    def save_assets(self, stored: StoredItinerary) -> None:
        with self._lock:
            self._chain(stored.itinerary_id)
            self._assets[stored.itinerary_id] = assets_to_dict(stored)

    def versions(self, itinerary_id: str) -> list[dict]:
        with self._lock:
            chain = self._chain(itinerary_id)
            return [version_row(chain[v]) for v in sorted(chain)]

    def head(self, itinerary_id: str) -> int:
        with self._lock:
            return max(self._chain(itinerary_id))

    def ids(self) -> list[str]:
        with self._lock:
            return sorted(self._versions)

    def head_info(self, itinerary_id: str) -> dict:
        with self._lock:
            chain = self._chain(itinerary_id)
            head = max(chain)
            return {"version": head, "updated_at": chain[head]["created_at"]}
