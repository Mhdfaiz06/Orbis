"""Two-tier POI conflation (in-memory).

Tier 1: exact identifier match (osm_id / wikidata_id / google_place_id).
Tier 2: within ``DEDUP_RADIUS_M`` metres AND trigram name similarity >=
``DEDUP_NAME_SIMILARITY`` (same measure as PostgreSQL ``pg_trgm.similarity``).
Tier 3: identical normalised name AND (either is a national park, OR within
``DEDUP_SAME_NAME_RADIUS_M`` with a Wikidata id on at least one side). The
Wikidata condition keeps generic names ("Photo Point") from collapsing.
"""
from __future__ import annotations

import math
import re
from collections import defaultdict
from typing import Iterable

from . import config
from .models import POI, RawPOI

_SOURCE_PRIORITY = {"osm": 0, "wikidata": 1, "google": 2}
_EARTH_RADIUS_M = 6_371_000.0


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi, dlmb = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * _EARTH_RADIUS_M * math.asin(math.sqrt(a))


def trigrams(text: str) -> set[str]:
    """pg_trgm-style trigrams: words padded with 2 leading and 1 trailing space."""
    out: set[str] = set()
    for word in re.findall(r"[a-z0-9]+", text.lower()):
        padded = f"  {word} "
        out.update(padded[i : i + 3] for i in range(len(padded) - 2))
    return out


def similarity(a: str, b: str) -> float:
    ta, tb = trigrams(a), trigrams(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def normalise_name(name: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", name.lower()))


def _is_national_park(p: POI | RawPOI) -> bool:
    text = " ".join([p.name, *p.hints]).lower().replace("_", " ")
    return "national park" in text


def _same_name_match(raw: RawPOI, cand: POI) -> bool:
    if _is_national_park(raw) or _is_national_park(cand):
        return True
    if not (raw.wikidata_id or cand.wikidata_id):
        return False
    distance = haversine_m(raw.latitude, raw.longitude, cand.latitude, cand.longitude)
    return distance <= config.DEDUP_SAME_NAME_RADIUS_M


def _to_poi(raw: RawPOI) -> POI:
    return POI(
        name=raw.name,
        latitude=raw.latitude,
        longitude=raw.longitude,
        sources=[raw.source],
        osm_id=raw.osm_id,
        wikidata_id=raw.wikidata_id,
        google_place_id=raw.google_place_id,
        description=raw.description,
        hints=list(raw.hints),
        tags=dict(raw.tags),
    )


def _merge(master: POI, raw: RawPOI) -> None:
    """Merge ``raw`` into ``master``. Higher-priority source wins name/coords."""
    if _SOURCE_PRIORITY[raw.source] < min(_SOURCE_PRIORITY[s] for s in master.sources):
        master.name, master.latitude, master.longitude = raw.name, raw.latitude, raw.longitude
    if raw.source not in master.sources:
        master.sources.append(raw.source)
    master.osm_id = master.osm_id or raw.osm_id
    master.wikidata_id = master.wikidata_id or raw.wikidata_id
    master.google_place_id = master.google_place_id or raw.google_place_id
    master.description = master.description or raw.description
    for hint in raw.hints:
        if hint not in master.hints:
            master.hints.append(hint)
    for k, v in raw.tags.items():
        master.tags.setdefault(k, v)


def deduplicate(raws: Iterable[RawPOI]) -> list[POI]:
    """Conflate RawPOIs from all sources into master POIs."""
    ordered = sorted(raws, key=lambda r: (_SOURCE_PRIORITY[r.source], r.source_id))
    masters: list[POI] = []
    by_id: dict[tuple[str, str], POI] = {}
    grid: dict[tuple[int, int], list[POI]] = defaultdict(list)
    by_name: dict[str, list[POI]] = defaultdict(list)
    cell = 0.001  # ~110 m, so a 3x3 neighbourhood covers the 50 m radius

    def cell_of(lat: float, lon: float) -> tuple[int, int]:
        return int(lat // cell), int(lon // cell)

    def id_keys(p: POI | RawPOI) -> list[tuple[str, str]]:
        keys = []
        for label, value in (
            ("osm", p.osm_id), ("wd", p.wikidata_id), ("gp", p.google_place_id)
        ):
            if value:
                keys.append((label, value))
        return keys

    for raw in ordered:
        target = None
        for key in id_keys(raw):  # Tier 1
            if key in by_id:
                target = by_id[key]
                break
        if target is None:  # Tier 2
            ci, cj = cell_of(raw.latitude, raw.longitude)
            best = 0.0
            for di in (-1, 0, 1):
                for dj in (-1, 0, 1):
                    for cand in grid.get((ci + di, cj + dj), ()):
                        if haversine_m(raw.latitude, raw.longitude, cand.latitude, cand.longitude) > config.DEDUP_RADIUS_M:
                            continue
                        sim = similarity(raw.name, cand.name)
                        if sim >= config.DEDUP_NAME_SIMILARITY and sim > best:
                            best, target = sim, cand
        if target is None:  # Tier 3
            target = next(
                (c for c in by_name.get(normalise_name(raw.name), ()) if _same_name_match(raw, c)),
                None,
            )
        if target is None:
            target = _to_poi(raw)
            masters.append(target)
        else:
            _merge(target, raw)
        for key in id_keys(target):
            by_id[key] = target
        for name in {normalise_name(raw.name), normalise_name(target.name)}:
            if target not in by_name[name]:
                by_name[name].append(target)
        grid_cell = cell_of(target.latitude, target.longitude)
        if target not in grid[grid_cell]:
            grid[grid_cell].append(target)
    return masters
