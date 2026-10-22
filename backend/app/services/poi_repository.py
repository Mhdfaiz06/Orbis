"""
Load region POIs (fetch-engine export format) and apply curated overrides.

POI file:       data/<region>_pois.json   (or POI_DATA_FILE)
Overrides file: data/overrides/<region>.json (optional)

Overrides patch facts the fetch engine cannot source (opening windows,
closed weekdays, entry cost, visit duration, indoor/outdoor). They are
matched by poi_id or by normalised name, because fetch-engine ids are
positional and can change between runs.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Optional

from recommender.models import POI as RecommenderPOI

logger = logging.getLogger(__name__)

# Keys of the fetch engine -> recommender contract (API_CONTRACTS §1).
CONTRACT_FIELDS = tuple(RecommenderPOI.model_fields)

# Optional export keys kept next to the contract fields (never sent to the LLM):
# subcategory feeds the adapter's POIType, wikidata_id the shortlist's popularity signal.
_EXTRA_FIELDS = ("subcategory", "wikidata_id")

# Override keys that replace a contract field.
_FIELD_OVERRIDES = ("entry_cost", "visit_duration_minutes", "indoor", "outdoor")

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
            if row.get(key) is not None:
                poi[key] = row[key]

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
    """
    Return copies of the POIs with override facts merged in.

    Adds optional keys: opening_windows, closed_weekdays, override_source,
    and entry_cost_known (true only when an override sets entry_cost; the
    fetch engine's 0 is a default, not a price).
    """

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

            poi["override_source"] = entry["source"]

            if "entry_cost" in entry:
                poi["entry_cost_known"] = True

    return patched


def load_region_pois(
    region: str,
    data_dir: Path,
    data_file: Optional[Path] = None,
) -> list[dict]:
    """
    Load, validate and patch the POIs for a region.

    Raises POIDataError with a clear message if the file is missing.
    """

    path = data_file or region_poi_file(region, data_dir)

    if not path.exists():
        raise POIDataError(
            f"POI file {path} not found. Generate it with "
            f"`python -m fetch_engine.pipeline --region {region} --out {path}` "
            "or set POI_DATA_FILE."
        )

    pois = _validate_poi_rows(_read_json(path), path)

    return apply_overrides(pois, load_overrides(region, data_dir))


def recommender_view(poi: dict) -> dict:
    """Only the contract fields, as sent to the recommender."""

    return {key: poi[key] for key in CONTRACT_FIELDS}
