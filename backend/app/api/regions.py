"""Spec 16 section 4.4 (expo cut: served from the data files): regions with their data status, a paged and filtered
place list, and the calibrated pace profiles the wizard shows."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, HTTPException, Query

from fetch_engine.districts import AREA_LABELS, AREAS, DISTRICTS, data_status

from ..config import get_settings
from ..scheduling import profile as prof
from ..scheduling.interests import BY_KEY, CATALOGUE, matches
from ..services.poi_repository import POIDataError, load_region_pois, recommender_view

router = APIRouter()

_CACHE: dict[str, tuple[float, dict]] = {}


def _summary(key: str, data_dir: Path) -> dict:
    """Place count, categories, centre, bbox and hours share of data/<key>_pois.json (cached by file time)."""
    path = data_dir / f"{key}_pois.json"
    if not path.exists():
        return {"place_count": 0, "categories": {}, "center": None, "bbox": None, "with_hours_share": 0.0}
    stamp = path.stat().st_mtime
    hit = _CACHE.get(str(path))
    if hit and hit[0] == stamp:
        return hit[1]
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        rows = []
    rows = [r for r in rows if isinstance(r, dict) and r.get("name") and "latitude" in r and "longitude" in r]
    if rows:
        lats = [float(r["latitude"]) for r in rows]
        lons = [float(r["longitude"]) for r in rows]
        center = [round(sum(lats) / len(lats), 5), round(sum(lons) / len(lons), 5)]
        bbox = [min(lats), min(lons), max(lats), max(lons)]
    else:
        center = bbox = None
    out = {
        "place_count": len(rows),
        "categories": dict(Counter(r.get("category") for r in rows)),
        "center": center,
        "bbox": bbox,
        "with_hours_share": round(sum(1 for r in rows if r.get("opening_windows")) / len(rows), 3) if rows else 0.0,
    }
    _CACHE[str(path)] = (stamp, out)
    return out


def region_list(data_dir: Path) -> list[dict]:
    out = []
    for d in DISTRICTS:
        s = _summary(d.key, data_dir)
        out.append({"key": d.key, "label": d.label, "kind": "district", "district": d.key, **s,
                    "data_status": data_status(s["place_count"], len(s["categories"]))})
    for key, district in AREAS.items():
        s = _summary(key, data_dir)
        out.append({"key": key, "label": AREA_LABELS[key], "kind": "area", "district": district, **s,
                    "data_status": data_status(s["place_count"], len(s["categories"]))})
    return out


@router.get("/api/regions")
def regions():
    return region_list(get_settings().data_dir)


@router.get("/api/plan/pace-profiles")
def pace_profiles():
    """The three paces with the averages measured by scripts/simulate_trips.py (data/pace_calibration.json) and the
    rule the Days step uses for "about N stops fit"."""
    cal = prof.load_calibration()
    return {
        "paces": prof.pace_profiles(cal),
        "calibrated_at": cal.get("generated_at"),
        "sample": cal.get("sample"),
        "capacity_rule": "round(avg_stops_per_day * window_minutes / 480), at most max_stops_per_day",
        "calibration_window_minutes": prof.CALIBRATION_WINDOW_MINUTES,
        "interests": [{"key": i.key, "label": i.label, "icon": i.icon, "estimated": i.estimated,
                       "available": i.available} for i in CATALOGUE],
    }


@router.get("/api/plan/capacity")
def capacity(minutes: int = Query(ge=0, le=24 * 60), pace: str = Query("moderate", pattern="^(fast|moderate|relaxed)$")):
    return {"minutes": minutes, "pace": pace, "stops": prof.capacity_estimate(minutes, pace)}


def page_pois(rows: list[dict], *, limit: Optional[int], offset: int, category: Optional[str], tag: Optional[str],
              q: Optional[str]) -> tuple[list[dict], int]:
    if category:
        rows = [r for r in rows if r.get("category") == category]
    if tag:
        interest = BY_KEY.get(tag)
        if interest is None:
            raise HTTPException(status_code=422, detail=f"Unknown interest tag '{tag}'.")
        rows = [r for r in rows if matches(interest, r)]
    if q:
        needle = q.strip().lower()
        rows = [r for r in rows if needle in r.get("name", "").lower()]
    total = len(rows)
    return rows[offset: offset + limit if limit is not None else None], total


def load_rows(region: str) -> list[dict]:
    settings = get_settings()
    try:
        return load_region_pois(region, settings.data_dir, settings.poi_data_file)
    except POIDataError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


def page_view(rows: list[dict]) -> list[dict]:
    return [{**recommender_view(p), "opening_windows": p.get("opening_windows"),
             "closed_weekdays": p.get("closed_weekdays", []), "override_source": p.get("override_source"),
             "entry_cost_known": p.get("entry_cost_known", False)} for p in rows]
