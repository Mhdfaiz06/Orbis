from __future__ import annotations

from copy import deepcopy

import json
import logging
import re
from pathlib import Path
from typing import Any, Optional

from fetch_engine.dedup import haversine_m
from fetch_engine.export import RECOMMENDER_CATEGORY, _DEFAULTS
from recommender.models import POI as RecommenderPOI

logger = logging.getLogger(__name__)

CONTRACT_FIELDS = tuple(RecommenderPOI.model_fields)

_EXTRA_FIELDS = ("subcategory", "wikidata_id", "poi_key", "osm_id", "google_place_id", "opening_windows",
                 "wheelchair_accessible")
_NONEMPTY_STR_EXTRA_FIELDS = frozenset({"poi_key", "osm_id", "google_place_id"})

_FIELD_OVERRIDES = ("entry_cost", "visit_duration_minutes", "indoor", "outdoor")

_CONDITION_KEYS = (
    "opening_hours", "seasonal_closures", "best_months", "avoid_months", "crowd_profile", "queue_minutes",
    "rain", "fog_sensitive", "min_stay_minutes", "max_stay_minutes", "website", "booking_url",
)

_TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


class POIDataError(ValueError):
    """Raised when POI or override data is missing or malformed."""


def normalise_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", name.lower()).strip()


def region_poi_file(region: str, data_dir: Path) -> Path:
    if not re.fullmatch(r"[a-z0-9_]+", region):
        raise POIDataError(f"Invalid region name '{region}'.")

    return data_dir / f"{region}_pois.json"


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise POIDataError(f"{path} is not valid JSON: {e}") from e


def _validate_poi_rows(rows, path: Path) -> list[dict]:
    if not isinstance(rows, list) or not rows:
        raise POIDataError(f"{path} must contain a non-empty JSON array of POIs.")

    seen: set[str] = set()
    pois = []

    for row in rows:
        try:
            poi = RecommenderPOI.model_validate(row).model_dump()
        except ValueError as e:
            raise POIDataError(f"Invalid POI in {path}: {e}") from e

        for key in _EXTRA_FIELDS:
            val = row.get(key)
            if val is None:
                continue
            if key in _NONEMPTY_STR_EXTRA_FIELDS:
                if isinstance(val, str) and val.strip():
                    poi[key] = val.strip()
            else:
                poi[key] = val

        if poi["poi_id"] in seen:
            raise POIDataError(f"Duplicate poi_id '{poi['poi_id']}' in {path}.")

        seen.add(poi["poi_id"])
        pois.append(poi)

    return pois


def _validate_override(entry: dict, path: Path) -> None:
    if not isinstance(entry, dict):
        raise POIDataError(f"Override entries in {path} must be objects.")

    if not entry.get("match") and not entry.get("poi_id"):
        raise POIDataError(f"Override in {path} needs 'match' names or a 'poi_id'.")

    if not entry.get("source"):
        raise POIDataError(
            f"Override {entry.get('match') or entry.get('poi_id')} in {path} "
            "needs a 'source' (a URL or 'estimate')."
        )

    for window in entry.get("opening_windows", []):
        if (
            not isinstance(window, list)
            or len(window) != 2
            or not all(isinstance(t, str) and _TIME_RE.match(t) for t in window)
            or window[0] >= window[1]
        ):
            raise POIDataError(
                f"Bad opening window {window} in {path}; use [\"HH:MM\", \"HH:MM\"]."
            )

    for day in entry.get("closed_weekdays", []):
        if day not in range(7):
            raise POIDataError(
                f"Bad closed weekday {day} in {path}; use 0 (Mon) to 6 (Sun)."
            )


def load_overrides(region: str, data_dir: Path) -> list[dict]:
    path = data_dir / "overrides" / f"{region}.json"

    if not path.exists():
        return []

    data = _read_json(path)
    places = data.get("places") if isinstance(data, dict) else None

    if not isinstance(places, list):
        raise POIDataError(f"{path} must be an object with a 'places' list.")

    for entry in places:
        _validate_override(entry, path)

    return places


def apply_overrides(pois: list[dict], overrides: list[dict]) -> list[dict]:
    patched = [dict(poi, entry_cost_known=False) for poi in pois]

    for entry in overrides:
        names = {normalise_name(n) for n in entry.get("match", [])}
        matched = [
            poi
            for poi in patched
            if poi["poi_id"] == entry.get("poi_id")
            or normalise_name(poi["name"]) in names
        ]

        if not matched:
            logger.info("Override %s matched no POI.", entry.get("match") or entry.get("poi_id"))
            continue

        for poi in matched:
            for key in _FIELD_OVERRIDES:
                if key in entry:
                    poi[key] = entry[key]

            if "opening_windows" in entry:
                poi["opening_windows"] = [list(w) for w in entry["opening_windows"]]

            if "closed_weekdays" in entry:
                poi["closed_weekdays"] = list(entry["closed_weekdays"])

            for key in _CONDITION_KEYS:
                if key in entry:
                    poi[key] = deepcopy(entry[key])

            poi["override_source"] = entry["source"]

            if "entry_cost" in entry:
                poi["entry_cost_known"] = True

    return patched


def load_region_pois(
    region: str,
    data_dir: Path,
    data_file: Optional[Path] = None,
) -> list[dict]:
    path = data_file or region_poi_file(region, data_dir)

    if not path.exists():
        raise POIDataError(
            f"POI file {path} not found. Generate it with "
            f"`python -m fetch_engine.pipeline --region {region} --out {path}` "
            "or set POI_DATA_FILE."
        )

    pois = _validate_poi_rows(_read_json(path), path)

    return apply_overrides(pois, load_overrides(region, data_dir))


_REC_DEFAULTS = {
    rec_cat: _DEFAULTS[fetch_cat]
    for fetch_cat, rec_cat in RECOMMENDER_CATEGORY.items()
    if fetch_cat in _DEFAULTS
}
_VALID_REC_CATEGORIES = frozenset(RECOMMENDER_CATEGORY.values())
_VALID_WORSHIP_SUBCATEGORIES = frozenset({"church", "mosque", "temple"})
_IMPORT_DEDUP_RADIUS_M = 300.0


def _load_defaults_categories(data_dir: Path) -> dict[str, dict]:
    path = data_dir / "conditions" / "defaults.json"
    if not path.is_file():
        return {}
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        cats = doc.get("categories") if isinstance(doc, dict) else None
        return cats if isinstance(cats, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def normalize_fetched_poi_for_recommender(
    row: dict[str, Any],
    data_dir: Path,
    *,
    defaults_categories: Optional[dict[str, dict]] = None,
) -> Optional[dict[str, Any]]:
    """Convert a fetched/provisional POI record into a full recommender-compatible POI dict."""

    if not isinstance(row, dict):
        return None
    name = str(row.get("name") or "").strip()
    lat = row.get("latitude")
    lon = row.get("longitude")
    poi_id = str(row.get("poi_id") or row.get("poi_key") or "").strip()
    if not name or not poi_id or not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)):
        return None

    raw_cat = str(row.get("category") or "").strip().lower()
    if raw_cat in _VALID_REC_CATEGORIES:
        rec_cat = raw_cat
    elif raw_cat in RECOMMENDER_CATEGORY:
        rec_cat = RECOMMENDER_CATEGORY[raw_cat]
    else:
        rec_cat = "nature"

    cats = defaults_categories if defaults_categories is not None else _load_defaults_categories(data_dir)
    cat_defaults = cats.get(rec_cat, {}) if isinstance(cats, dict) else {}
    default_minutes, default_indoor = _REC_DEFAULTS.get(rec_cat, (60, False))

    raw_duration = row.get("visit_duration_minutes")
    visit_duration = (
        int(raw_duration)
        if isinstance(raw_duration, int) and not isinstance(raw_duration, bool) and raw_duration > 0
        else int(cat_defaults.get("visit_duration_minutes") or default_minutes)
    )
    raw_cost = row.get("entry_cost")
    entry_cost = (
        float(raw_cost)
        if isinstance(raw_cost, (int, float)) and not isinstance(raw_cost, bool)
        else float(cat_defaults.get("entry_cost") or 0)
    )
    indoor = row["indoor"] if isinstance(row.get("indoor"), bool) else bool(default_indoor)
    outdoor = row["outdoor"] if isinstance(row.get("outdoor"), bool) else (not indoor)

    subcat = row.get("subcategory")
    if rec_cat == "religious" and subcat not in _VALID_WORSHIP_SUBCATEGORIES:
        subcat = None

    defaulted = list(row.get("defaulted") or [])
    entry_cost_known = "entry_cost" in row and "entry_cost" not in defaulted and row.get("entry_cost") is not None

    poi: dict[str, Any] = {
        "poi_id": poi_id,
        "poi_key": str(row.get("poi_key") or poi_id).strip(),
        "name": name,
        "category": rec_cat,
        "subcategory": subcat,
        "description": str(row.get("description") or "").strip() or f"{name} ({rec_cat}).",
        "latitude": float(lat),
        "longitude": float(lon),
        "visit_duration_minutes": visit_duration,
        "entry_cost": entry_cost,
        "indoor": indoor,
        "outdoor": outdoor,
        "entry_cost_known": entry_cost_known,
    }
    for key in ("poi_key", "osm_id", "google_place_id", "wikidata_id", "confidence", "defaulted", "opening_hours"):
        if row.get(key) is not None and key not in poi:
            poi[key] = row[key]
        elif row.get(key) is not None and key in ("google_place_id", "osm_id", "wikidata_id", "confidence", "defaulted", "opening_hours"):
            poi[key] = row[key]
    for cond_key in ("rain", "fog_sensitive"):
        if row.get(cond_key) is not None:
            poi[cond_key] = row[cond_key]
        elif cond_key in cat_defaults:
            poi[cond_key] = cat_defaults[cond_key]
    return poi


def _merge_provisional_poi_match(existing: dict[str, Any], row: dict[str, Any]) -> None:
    for field in ("poi_key", "osm_id", "wikidata_id", "google_place_id", "confidence", "defaulted"):
        val = row.get(field)
        if val is not None and (field not in existing or not existing.get(field)):
            existing[field] = val


def load_region_pois_with_imports(
    region: str,
    data_dir: Path,
    data_file: Optional[Path] = None,
    fetched_store: Any = None,
) -> list[dict]:
    """Load region curated POIs and merge any runtime-imported provisional places without duplicates."""

    pois = load_region_pois(region, data_dir, data_file)
    if fetched_store is None or not hasattr(fetched_store, "list_region"):
        return pois

    try:
        rows = fetched_store.list_region(region)
    except Exception as exc:
        logger.warning("Failed reading provisional imports from fetched_store for %s: %s", region, exc)
        return pois

    provisional = [
        r for r in (rows or [])
        if isinstance(r, dict) and str(r.get("confidence") or "").lower() == "provisional"
    ]
    if not provisional:
        return pois

    merged = [dict(p) for p in pois]
    by_id: dict[str, int] = {}
    by_gp: dict[str, int] = {}
    by_osm: dict[str, int] = {}
    by_wd: dict[str, int] = {}

    def _index_at(idx: int, item: dict[str, Any]) -> None:
        for k in (item.get("poi_id"), item.get("poi_key")):
            if isinstance(k, str) and k.strip():
                by_id.setdefault(k.strip(), idx)
        if item.get("google_place_id"):
            by_gp.setdefault(str(item["google_place_id"]), idx)
        if item.get("osm_id"):
            by_osm.setdefault(str(item["osm_id"]), idx)
        if item.get("wikidata_id"):
            by_wd.setdefault(str(item["wikidata_id"]), idx)

    for idx, item in enumerate(merged):
        _index_at(idx, item)

    defaults_categories = _load_defaults_categories(data_dir)
    for row in provisional:
        match_idx: Optional[int] = None
        for key in (row.get("poi_id"), row.get("poi_key")):
            if isinstance(key, str) and key.strip() in by_id:
                match_idx = by_id[key.strip()]
                break
        if match_idx is None and row.get("google_place_id"):
            match_idx = by_gp.get(str(row["google_place_id"]))
        if match_idx is None and row.get("osm_id"):
            match_idx = by_osm.get(str(row["osm_id"]))
        if match_idx is None and row.get("wikidata_id"):
            match_idx = by_wd.get(str(row["wikidata_id"]))
        if match_idx is None and row.get("name") and isinstance(row.get("latitude"), (int, float)) and isinstance(row.get("longitude"), (int, float)):
            target_norm = normalise_name(str(row["name"]))
            r_lat, r_lon = float(row["latitude"]), float(row["longitude"])
            for idx, existing in enumerate(merged):
                if normalise_name(existing["name"]) == target_norm:
                    if haversine_m(r_lat, r_lon, existing["latitude"], existing["longitude"]) <= _IMPORT_DEDUP_RADIUS_M:
                        match_idx = idx
                        break

        if match_idx is not None:
            _merge_provisional_poi_match(merged[match_idx], row)
            _index_at(match_idx, merged[match_idx])
            continue

        normalized = normalize_fetched_poi_for_recommender(row, data_dir, defaults_categories=defaults_categories)
        if normalized is None:
            continue
        merged.append(normalized)
        _index_at(len(merged) - 1, normalized)

    return merged


def recommender_view(poi: dict) -> dict:
    """Only the contract fields, as sent to the recommender."""

    return {key: poi[key] for key in CONTRACT_FIELDS}
