"""OpenStreetMap (Overpass) data source integration."""
from __future__ import annotations

import logging
from typing import Any

from .. import config
from ..http import request_json
from ..models import RawPOI

log = logging.getLogger(__name__)


def build_query(region: config.Region) -> str:
    bbox = f"{region.south},{region.west},{region.north},{region.east}"
    return f"""[out:json][timeout:120];
(
  nwr["tourism"~"^(attraction|viewpoint|museum|gallery|zoo|theme_park|picnic_site)$"]["name"]({bbox});
  nwr["historic"~"^(monument|memorial|castle|fort|ruins|archaeological_site)$"]["name"]({bbox});
  nwr["natural"~"^(waterfall|peak|beach|hot_spring)$"]["name"]({bbox});
  nwr["amenity"="place_of_worship"]["name"]["wikidata"]({bbox});
  nwr["leisure"~"^(nature_reserve|park|garden|water_park)$"]["name"]({bbox});
  nwr["boundary"="national_park"]["name"]({bbox});
  nwr["amenity"="marketplace"]["name"]({bbox});
);
out center tags;"""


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


def fetch(region: config.Region, *, offline: bool = False) -> list[RawPOI]:
    query = build_query(region)
    payload = request_json(
        "POST",
        config.OVERPASS_URL,
        namespace="overpass",
        cache_key=query,
        offline=offline,
        data={"data": query},
    )
    pois = parse_elements(payload)
    log.info("OSM: %d POIs in %s", len(pois), region.name)
    return pois
