from __future__ import annotations

import logging
import math
from typing import Any, Callable, Optional

import httpx

from .. import config
from ..http import request_json
from ..models import RawPOI

log = logging.getLogger(__name__)

INCLUDED_TYPES = ["tourist_attraction", "museum", "park", "hindu_temple", "church", "mosque"]
PLACES_DETAIL_URL = "https://places.googleapis.com/v1/places"
SIGNAL_FIELD_MASK = "rating,userRatingCount,priceLevel"

_PRICE_LEVEL_MAP = {
    "PRICE_LEVEL_UNSPECIFIED": None,
    "PRICE_LEVEL_FREE": 0,
    "PRICE_LEVEL_INEXPENSIVE": 1,
    "PRICE_LEVEL_MODERATE": 2,
    "PRICE_LEVEL_EXPENSIVE": 3,
    "PRICE_LEVEL_VERY_EXPENSIVE": 4,
}


def fetch(
    region: config.Region, *, offline: bool = False, refresh: bool = False
) -> list[RawPOI]:
    api_key = config.require_env("GOOGLE_PLACES_API_KEY")
    lat = (region.south + region.north) / 2
    lon = (region.west + region.east) / 2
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


def _default_detail_get(url: str, headers: dict[str, str]) -> dict[str, Any]:
    response = httpx.get(url, headers=headers, timeout=config.HTTP_CONNECT_TIMEOUT_S)
    response.raise_for_status()
    return response.json()


def parse_place_signal_payload(payload: Any) -> dict[str, Any]:
    """Validate and normalise Google Place Details signal fields without guessing missing values."""

    if not isinstance(payload, dict):
        raise ValueError(f"Expected Place Details JSON object, got {type(payload).__name__}.")

    raw_rating = payload.get("rating")
    if raw_rating is None:
        rating = None
    elif isinstance(raw_rating, bool) or not isinstance(raw_rating, (int, float)):
        raise ValueError(f"Invalid Google rating: {raw_rating!r}.")
    else:
        num = float(raw_rating)
        if not math.isfinite(num) or not (0.0 <= num <= 5.0):
            raise ValueError(f"Google rating out of [0, 5] range: {raw_rating!r}.")
        rating = round(num, 2)

    raw_count = payload.get("userRatingCount")
    if raw_count is None:
        rating_count = None
    elif isinstance(raw_count, bool) or not isinstance(raw_count, int) or raw_count < 0:
        raise ValueError(f"Invalid Google userRatingCount: {raw_count!r}.")
    else:
        rating_count = raw_count

    raw_price = payload.get("priceLevel")
    if raw_price is None:
        price_level = None
    elif isinstance(raw_price, str):
        key = raw_price.strip().upper()
        if not key:
            price_level = None
        elif key in _PRICE_LEVEL_MAP:
            price_level = _PRICE_LEVEL_MAP[key]
        else:
            raise ValueError(f"Unknown Google priceLevel: {raw_price!r}.")
    elif isinstance(raw_price, int) and not isinstance(raw_price, bool) and 0 <= raw_price <= 4:
        price_level = raw_price
    else:
        raise ValueError(f"Invalid Google priceLevel: {raw_price!r}.")

    return {
        "rating": rating,
        "rating_count": rating_count,
        "price_level": price_level,
    }


def fetch_place_details(
    google_place_id: str,
    *,
    api_key: Optional[str] = None,
    http_get: Optional[Callable[[str, dict[str, str]], dict[str, Any]]] = None,
) -> dict[str, Any]:
    """Fetch only ``rating,userRatingCount,priceLevel`` for one Google Place ID."""

    place_id = (google_place_id or "").strip()
    if not place_id:
        raise ValueError("google_place_id must be a non-empty string.")

    resolved_key = (api_key or "").strip()
    if not resolved_key and http_get is None:
        resolved_key = config.require_env("GOOGLE_PLACES_API_KEY")

    headers = {
        "X-Goog-Api-Key": resolved_key,
        "X-Goog-FieldMask": SIGNAL_FIELD_MASK,
    }
    getter = http_get or _default_detail_get
    payload = getter(f"{PLACES_DETAIL_URL}/{place_id}", headers)
    return parse_place_signal_payload(payload)
