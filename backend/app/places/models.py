"""The two shapes of the pipeline: one SourceRecord per source (stage 1 and 2), one CuratedPlace per real place
(stage 5 and 6). Plain dataclasses so they serialise to the jsonb payloads unchanged."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Optional

SOURCES = ("osm", "wikidata", "google", "website", "web")

# confidence values in provenance
CONF_SOURCE = "source"      # copied from a source as given
CONF_RULE = "rule"          # derived by a deterministic rule (taxonomy table, normalisation)
CONF_LLM = "llm"            # assigned by the zero-shot LLM (about 75% accurate in Low et al.)
CONF_VERIFIED = "verified"  # approved in the review queue


@dataclass
class SourceRecord:
    """One source's view of a place after stage 2 (already normalised)."""

    source: str
    source_id: Optional[str]
    name: Optional[str]
    lat: Optional[float]
    lon: Optional[float]
    fetched_at: str
    address: Optional[dict] = None
    phone: Optional[str] = None
    website: Optional[str] = None
    opening_hours: Optional[dict] = None
    types: list[str] = field(default_factory=list)
    primary_type: Optional[str] = None
    rating: Optional[float] = None
    rating_count: Optional[int] = None
    price_level: Optional[str] = None
    status: Optional[str] = None
    reservable: Optional[bool] = None
    maps_url: Optional[str] = None
    entry_fee: Optional[dict] = None
    booking: Optional[dict] = None
    wikidata_id: Optional[str] = None
    osm_id: Optional[str] = None
    google_place_id: Optional[str] = None
    hints: list[str] = field(default_factory=list)
    raw: Any = None

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class CuratedPlace:
    """The unified candidate: what the planner, the LLM and the app read. Unknown stays None."""

    id: str
    name: Optional[str]
    lat: Optional[float]
    lon: Optional[float]
    names_alt: list[str] = field(default_factory=list)
    address: Optional[dict] = None
    category: Optional[str] = None
    subcategory: Optional[str] = None
    phone: Optional[str] = None
    website: Optional[str] = None
    opening_hours: Optional[dict] = None
    entry_fee: Optional[dict] = None   # {amount, currency, per, notes, source}
    booking: Optional[dict] = None     # {url, required, source}
    rating: Optional[float] = None
    rating_count: Optional[int] = None
    price_level: Optional[str] = None
    status: Optional[str] = None
    maps_url: Optional[str] = None
    tags: list[str] = field(default_factory=list)
    safety: Optional[str] = None
    accessibility: Optional[str] = None
    monsoon_risk: Optional[str] = None
    source_ids: dict = field(default_factory=dict)  # {"osm": ..., "wikidata": ..., "google": ...}
    provenance: dict = field(default_factory=dict)  # field -> {source, fetched_at, confidence}
    conflicts: list[dict] = field(default_factory=list)  # [{field, chosen, chosen_source, other, other_source}]
    match_log: list[dict] = field(default_factory=list)  # stage 4 decisions with scores
    requires_verification: bool = False
    verification_reasons: list[str] = field(default_factory=list)
    completeness: float = 0.0
    fetched_at: Optional[str] = None

    def to_dict(self) -> dict:
        return asdict(self)

    def flag(self, reason: str) -> None:
        self.requires_verification = True
        if reason not in self.verification_reasons:
            self.verification_reasons.append(reason)

    def set(self, name: str, value: Any, source: str, fetched_at: Optional[str], confidence: str = CONF_SOURCE) -> None:
        """Set a field with its provenance; None never overwrites and gets no provenance."""
        if value is None:
            return
        setattr(self, name, value)
        self.provenance[name] = {"source": source, "fetched_at": fetched_at, "confidence": confidence}


# fields that count towards completeness (what a traveller needs before going)
COMPLETENESS_FIELDS = ("name", "lat", "address", "category", "phone", "website", "opening_hours", "entry_fee",
                       "rating", "status")


def completeness(place: CuratedPlace) -> float:
    have = sum(1 for f in COMPLETENESS_FIELDS if getattr(place, f) not in (None, "", [], {}))
    return round(have / len(COMPLETENESS_FIELDS), 2)
