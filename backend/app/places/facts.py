"""unify_place: one merged view of what we know about a place, each fact with its source and age (spec 11, section 6).

Precedence for hours, status and contact (deterministic): Google (fresh) > OpenStreetMap > Wikidata > Google (stale,
"may be out of date") > our data file. The stage-5 unification in pipeline.py already ranks google > osm > wikidata >
google_stale; this adds the data file as the last resort for hours and reports each fact's source, fetched_at,
expires_at and whether it is stale. Location is our data's unless Google differs by more than 150 m: then the place
is flagged `location_mismatch` for review and our point is kept.

Sources are named google | osm | wikidata | wikipedia | data_file. "Never show a fact as Google's if it is from another
source": the source comes from the provenance written when the value was chosen, never guessed.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any, Optional

from .policy import FIELD_GROUP, group_expires

FACT_FIELDS = ("opening_hours", "status", "rating", "rating_count", "price_level", "phone", "website", "maps_url",
               "address", "entry_fee", "category")
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


@dataclass
class FieldFact:
    value: Any
    source: str
    fetched_at: Optional[str]
    expires_at: Optional[str] = None
    stale: bool = False
    confidence: str = "source"


@dataclass
class PlaceFacts:
    poi_id: str
    name: Optional[str]
    google_place_id: Optional[str]
    fields: dict[str, FieldFact] = field(default_factory=dict)
    flags: list[str] = field(default_factory=list)
    enrichment: str = "base_only"

    @property
    def google_shown(self) -> bool:
        return any(f.source == "google" for f in self.fields.values())

    def get(self, name: str) -> Any:
        f = self.fields.get(name)
        return None if f is None else f.value

    def to_dict(self) -> dict:
        out = asdict(self)
        out["attribution"] = "Google Maps" if self.google_shown else None
        return out


def _source(raw: str, base: dict) -> str:
    if raw in ("osm",):  # our stored record: data/<region>_pois.json, built from OSM (and Wikidata) by fetch_engine
        return "osm" if base.get("osm_id") else "data_file"
    if raw in ("google_stale",):
        return "google"
    if raw in ("rules", "llm", "review"):
        return "data_file" if raw == "rules" else raw
    return raw


def data_file_hours(base: dict) -> Optional[dict]:
    """Our data file's windows (opening_windows + closed_weekdays) as weekly periods, or None when it has none."""
    windows = base.get("opening_windows")
    if not windows:
        return None
    closed = {int(d) for d in base.get("closed_weekdays") or []}
    periods = [{"day": DAYS[d], "open": a, "close": b} for d in range(7) if d not in closed for a, b in windows]
    return {"periods": periods}


def unify_place(poi_id: str, row: Optional[dict], base: dict, now: datetime) -> PlaceFacts:
    """Merge the curated record (if any) and our stored POI into PlaceFacts with per-fact source and age."""
    payload = (row or {}).get("payload") or {}
    state = payload.get("_google") or {}
    facts = PlaceFacts(poi_id=poi_id, name=payload.get("name") or base.get("name"),
                       google_place_id=state.get("place_id") or (payload.get("source_ids") or {}).get("google")
                       or base.get("google_place_id"),
                       enrichment=payload.get("_enrichment", "base_only"))
    prov = payload.get("provenance") or {}
    for name in FACT_FIELDS:
        value = payload.get(name)
        p = prov.get(name)
        if value in (None, "", [], {}) or not p:
            continue
        raw = p.get("source", "")
        stale = bool(p.get("stale")) or raw == "google_stale"
        source = _source(raw, base)
        expires = p.get("expires_at")
        if source == "google" and expires is None and name in FIELD_GROUP:
            expires = group_expires(state, FIELD_GROUP[name])
        if source == "google" and expires and now >= datetime.fromisoformat(expires):
            stale = True
        facts.fields[name] = FieldFact(value, source, p.get("fetched_at"), expires, stale, p.get("confidence", "source"))

    if "opening_hours" not in facts.fields:
        hours = data_file_hours(base)
        if hours:
            facts.fields["opening_hours"] = FieldFact(hours, "data_file", None, None, False, "estimate")
    if "entry_fee" not in facts.fields and base.get("entry_cost_known"):
        facts.fields["entry_fee"] = FieldFact({"amount": base.get("entry_cost"), "currency": "INR"}, "data_file",
                                              None, None, False, "source")
    if "category" not in facts.fields and base.get("category"):
        facts.fields["category"] = FieldFact(base["category"], "data_file", None, None, False, "source")
    facts.flags = list(payload.get("verification_reasons") or [])
    return facts
