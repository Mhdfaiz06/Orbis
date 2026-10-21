"""OpenStreetMap (Overpass) data source integration.

One big union query is the most common cause of Overpass 502/504 errors, so the
live fetch sends several small queries (one per feature group). Groups that
succeed are cached, so a re-run only retries the ones that failed.
"""
from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any

from .. import config
from ..http import FetchError, request_json
from ..models import RawPOI

log = logging.getLogger(__name__)

# group name -> Overpass selector (without bbox)
GROUPS: dict[str, str] = {
    "tourism": 'nwr["tourism"~"^(attraction|viewpoint|museum|gallery|zoo|theme_park|picnic_site)$"]["name"]',
    "historic": 'nwr["historic"~"^(monument|memorial|castle|fort|ruins|archaeological_site)$"]["name"]',
    "natural": 'nwr["natural"~"^(waterfall|peak|beach|hot_spring)$"]["name"]',
    "worship": 'nwr["amenity"="place_of_worship"]["name"]',
    "leisure": 'nwr["leisure"~"^(nature_reserve|park|garden|water_park)$"]["name"]',
    "protected": 'nwr["boundary"="national_park"]["name"]',
    "market": 'nwr["amenity"="marketplace"]["name"]',
}


def _bbox(region: config.Region) -> str:
    return f"{region.south},{region.west},{region.north},{region.east}"


# Declaring a small memory budget (default is 512 MiB) lets a busy server admit the
# query sooner; one group's result is a few hundred KB at most.
_SETTINGS = "[out:json][timeout:90][maxsize:67108864]"


def build_group_query(region: config.Region, group: str) -> str:
    return (
        f"{_SETTINGS};\n"
        f"({GROUPS[group]}({_bbox(region)}););\n"
        "out center tags;"
    )


def build_query(region: config.Region) -> str:
    """The whole thing as one query - handy to paste into overpass-turbo.eu."""
    body = "\n".join(f"  {sel}({_bbox(region)});" for sel in GROUPS.values())
    return f"[out:json][timeout:180];\n(\n{body}\n);\nout center tags;"


_HINT_KEYS = (
    "tourism", "historic", "natural", "amenity", "leisure", "boundary", "religion", "sport",
)


def parse_elements(payload: dict[str, Any]) -> list[RawPOI]:
    """Convert an Overpass JSON payload into RawPOIs.

    Elements without a name or coordinates are skipped and counted in the log.
    """
    pois: list[RawPOI] = []
    skipped = 0
    for el in payload.get("elements", []):
        tags = el.get("tags") or {}
        name = (tags.get("name:en") or tags.get("name") or "").strip()
        if "lat" in el:
            lat, lon = el["lat"], el["lon"]
        elif "center" in el:
            lat, lon = el["center"]["lat"], el["center"]["lon"]
        else:
            lat = lon = None
        if not name or lat is None:
            skipped += 1
            continue
        osm_id = f"{el['type']}/{el['id']}"
        hints = [f"{k}={tags[k]}" for k in _HINT_KEYS if k in tags]
        pois.append(
            RawPOI(
                source="osm",
                source_id=osm_id,
                osm_id=osm_id,
                wikidata_id=tags.get("wikidata"),
                name=name,
                latitude=float(lat),
                longitude=float(lon),
                description=tags.get("description"),
                hints=hints,
                tags=tags,
            )
        )
    if skipped:
        log.info("OSM: skipped %d elements without name/coordinates", skipped)
    return pois


def load_file(path: Path) -> list[RawPOI]:
    """Load an Overpass JSON export (e.g. saved from overpass-turbo.eu)."""
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise FetchError(f"Cannot read OSM JSON file {path}: {exc}") from exc
    if "elements" not in payload:
        raise FetchError(f"{path} is not an Overpass JSON export (no 'elements' key)")
    return parse_elements(payload)


def fetch(
    region: config.Region, *, offline: bool = False, refresh: bool = False
) -> list[RawPOI]:
    """Fetch every group; tolerate partial failure but never hide it."""
    elements: dict[str, dict] = {}
    failed: list[str] = []
    ok = 0
    for group in GROUPS:
        query = build_group_query(region, group)
        try:
            payload = request_json(
                "POST",
                config.OVERPASS_URLS,
                namespace="overpass",
                cache_key=query,
                offline=offline,
                refresh=refresh,
                data={"data": query},
            )
        except FetchError as exc:
            log.warning("OSM group %r failed: %s", group, exc)
            failed.append(group)
            if ok == 0 and len(failed) >= 2:  # servers are down; don't burn minutes retrying
                log.error("OSM: first two groups failed on every server; giving up early")
                break
            continue
        ok += 1
        for el in payload.get("elements", []):
            elements[f"{el.get('type')}/{el.get('id')}"] = el
        if not offline and config.OVERPASS_GROUP_DELAY_S:
            time.sleep(config.OVERPASS_GROUP_DELAY_S)
    if ok == 0:
        raise FetchError(
            "OSM: every Overpass query failed. Retry later, set OVERPASS_URLS to "
            "another server, or export the query from overpass-turbo.eu "
            "(`--print-query osm`) and load it with `--osm-json FILE`."
        )
    if failed:
        log.warning(
            "OSM: PARTIAL result - groups %s failed; re-run to retry them (successful "
            "groups are cached).", failed,
        )
    pois = parse_elements({"elements": list(elements.values())})
    log.info("OSM: %d POIs in %s (%d/%d groups ok)", len(pois), region.name, ok, len(GROUPS))
    return pois
