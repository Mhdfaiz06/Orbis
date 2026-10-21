"""Data models shared across the fetch engine."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class RawPOI:
    """A POI as returned by one source, normalised to a common shape."""

    source: str  # "osm" | "wikidata" | "google"
    source_id: str
    name: str
    latitude: float
    longitude: float
    osm_id: Optional[str] = None
    wikidata_id: Optional[str] = None
    google_place_id: Optional[str] = None
    description: Optional[str] = None
    # Free-text hints used for categorisation, e.g. "tourism=museum", "waterfall".
    hints: list[str] = field(default_factory=list)
    tags: dict[str, str] = field(default_factory=dict)


@dataclass
class POI:
    """A conflated, categorised POI (one real-world place)."""

    name: str
    latitude: float
    longitude: float
    sources: list[str]
    osm_id: Optional[str] = None
    wikidata_id: Optional[str] = None
    google_place_id: Optional[str] = None
    description: Optional[str] = None
    hints: list[str] = field(default_factory=list)
    tags: dict[str, str] = field(default_factory=dict)
    category: Optional[str] = None
    # Only for worship_site: "church" | "temple" | "mosque" (None if unknown).
    subcategory: Optional[str] = None

    @property
    def key(self) -> str:
        """Stable identifier used for upserts."""
        if self.osm_id:
            return f"osm:{self.osm_id}"
        if self.wikidata_id:
            return f"wd:{self.wikidata_id}"
        if self.google_place_id:
            return f"gp:{self.google_place_id}"
        return f"xy:{self.latitude:.5f},{self.longitude:.5f}"
