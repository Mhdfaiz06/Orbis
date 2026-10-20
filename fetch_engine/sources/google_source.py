"""Google Places data source (optional, selective backfill).

Per Google's terms only ``place_id``, name and coordinates are kept. Enabled
only when ``GOOGLE_PLACES_API_KEY`` is set and ``--google`` is passed.
"""
from __future__ import annotations

import logging

from .. import config
from ..http import request_json
from ..models import RawPOI

log = logging.getLogger(__name__)

INCLUDED_TYPES = ["tourist_attraction", "museum", "park", "hindu_temple", "church", "mosque"]


def fetch(
    region: config.Region, *, offline: bool = False, refresh: bool = False
) -> list[RawPOI]:
    api_key = config.require_env("GOOGLE_PLACES_API_KEY")
    lat = (region.south + region.north) / 2
    lon = (region.west + region.east) / 2
    # Radius capped by the API at 50 km.
    radius = min(50_000.0, 111_000 * max(region.north - region.south, region.east - region.west) / 2)
    body = {
        "includedTypes": INCLUDED_TYPES,
        "maxResultCount": 20,
        "locationRestriction": {
            "circle": {"center": {"latitude": lat, "longitude": lon}, "radius": radius}
        },
    }
    payload = request_json(
        "POST",
        config.GOOGLE_NEARBY_URL,
        namespace="google",
        cache_key=f"{region}{INCLUDED_TYPES}",
        offline=offline,
        refresh=refresh,
        json=body,
        headers={
            "X-Goog-Api-Key": api_key,
            "X-Goog-FieldMask": "places.id,places.displayName,places.location,places.types",
        },
    )
    pois = []
    for place in payload.get("places", []):
        loc = place.get("location") or {}
        name = (place.get("displayName") or {}).get("text", "").strip()
        if not name or "latitude" not in loc:
            continue
        pois.append(
            RawPOI(
                source="google",
                source_id=place["id"],
                google_place_id=place["id"],
                name=name,
                latitude=loc["latitude"],
                longitude=loc["longitude"],
                hints=list(place.get("types", [])),
            )
        )
    log.info("Google: %d POIs", len(pois))
    return pois
