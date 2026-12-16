from __future__ import annotations

import json
import re
from pathlib import Path

from .models import POI

RECOMMENDER_CATEGORY = {
    "heritage_monument": "historical",
    "natural_landscape": "nature",
    "worship_site": "religious",
    "museum_gallery": "museum",
    "adventure_sports": "adventure",
    "wildlife_reserve": "wildlife",
    "local_market": "shopping",
    "viewpoint": "viewpoint",
    "beach_waterfront": "beach",
    "urban_leisure": "leisure",
}

_DEFAULTS = {
    "heritage_monument": (60, False),
    "natural_landscape": (90, False),
    "worship_site": (45, True),
    "museum_gallery": (75, True),
    "adventure_sports": (120, False),
    "wildlife_reserve": (150, False),
    "local_market": (60, True),
    "viewpoint": (30, False),
    "beach_waterfront": (90, False),
    "urban_leisure": (60, False),
}


def to_recommender_json(
    pois: list[POI],
    region: str,
    *,
    include_ids: bool = False,
) -> list[dict]:
    """Export categorized POIs to recommender JSON, preserving optional external IDs safely."""
    rows = []
    usable = sorted((p for p in pois if p.category), key=lambda p: (p.name.lower(), p.latitude))
    prefix = re.sub(r"\W+", "_", region.lower())
    for n, p in enumerate(usable, start=1):
        minutes, indoor = _DEFAULTS[p.category]
        row = {
            "poi_id": f"{prefix}_{n:03d}",
            "name": p.name,
            "category": RECOMMENDER_CATEGORY[p.category],
            "subcategory": p.subcategory,
            "wikidata_id": p.wikidata_id,
            "description": p.description or f"{p.name} ({p.category.replace('_', ' ')}).",
            "latitude": round(p.latitude, 6),
            "longitude": round(p.longitude, 6),
            "visit_duration_minutes": minutes,
            "entry_cost": 0,
            "indoor": indoor,
            "outdoor": not indoor,
        }
        if include_ids:
            row["poi_key"] = p.key
            if p.osm_id:
                row["osm_id"] = p.osm_id
        if p.google_place_id:
            row["google_place_id"] = p.google_place_id
        rows.append(row)
    return rows


def to_full_json(pois: list[POI]) -> list[dict]:
    return [
        {
            "key": p.key,
            "name": p.name,
            "category": p.category,
            "subcategory": p.subcategory,
            "latitude": p.latitude,
            "longitude": p.longitude,
            "osm_id": p.osm_id,
            "wikidata_id": p.wikidata_id,
            "google_place_id": p.google_place_id,
            "description": p.description,
            "sources": p.sources,
        }
        for p in pois
    ]


def write_json(rows: list[dict], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")
