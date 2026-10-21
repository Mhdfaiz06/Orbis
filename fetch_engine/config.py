"""Configuration for the fetch engine.

Secrets are read from environment variables (optionally loaded from a local
``.env`` file) and are never stored in source. Missing *required* values raise
``ConfigError`` at the point they are needed rather than failing silently.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

try:  # python-dotenv is optional at import time
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # pragma: no cover - dotenv is listed in requirements
    pass


class ConfigError(RuntimeError):
    """Raised when a required setting is missing or invalid."""


# Orbis 10-category taxonomy (fixed; the LLM may only choose from these).
TAXONOMY = (
    "heritage_monument",
    "natural_landscape",
    "worship_site",
    "museum_gallery",
    "adventure_sports",
    "wildlife_reserve",
    "local_market",
    "viewpoint",
    "beach_waterfront",
    "urban_leisure",
)


@dataclass(frozen=True)
class Region:
    """A bounding box in (south, west, north, east) order."""

    name: str
    south: float
    west: float
    north: float
    east: float

    def validate(self) -> None:
        if not (-90 <= self.south < self.north <= 90):
            raise ConfigError(f"Invalid latitude range for region {self.name!r}")
        if not (-180 <= self.west < self.east <= 180):
            raise ConfigError(f"Invalid longitude range for region {self.name!r}")


# Approximate boxes - adjust to taste. Munnar is the demo region.
REGIONS = {
    "munnar": Region("munnar", 9.95, 76.90, 10.25, 77.25),
    "thekkady": Region("thekkady", 9.45, 77.05, 9.70, 77.30),
    "alleppey": Region("alleppey", 9.35, 76.25, 9.65, 76.45),
    "kochi": Region("kochi", 9.85, 76.15, 10.10, 76.40),
    "varkala": Region("varkala", 8.68, 76.65, 8.78, 76.78),
    "wayanad": Region("wayanad", 11.45, 75.85, 11.95, 76.35),
}


def region_from_bbox(name: str, bbox: str) -> Region:
    """Parse ``"S,W,N,E"`` into a validated Region."""
    try:
        south, west, north, east = (float(p) for p in bbox.split(","))
    except ValueError as exc:
        raise ConfigError("--bbox must be 'south,west,north,east' (4 numbers)") from exc
    region = Region(name, south, west, north, east)
    region.validate()
    return region


# Tunables for conflation (match the design doc).
DEDUP_RADIUS_M = 50.0
DEDUP_NAME_SIMILARITY = 0.4
# Tier 3: identical names this far apart are one place when one side is a Wikidata
# entity (peaks, dams and parks are mapped as points far from each other).
DEDUP_SAME_NAME_RADIUS_M = 2000.0

# Public Overpass servers, tried in order. Override with OVERPASS_URLS (comma separated).
# overpass-api.de round-robins between lz4 and z; when one is at capacity the shared
# name keeps failing, so both backends are listed directly (2026-10-21: lz4 answered
# in 30 s while z and the shared name returned 502 "request queue is full").
OVERPASS_URLS = [
    u.strip()
    for u in os.getenv(
        "OVERPASS_URLS",
        os.getenv(
            "OVERPASS_URL",
            "https://lz4.overpass-api.de/api/interpreter,"
            "https://z.overpass-api.de/api/interpreter,"
            "https://overpass.private.coffee/api/interpreter,"
            "https://overpass.kumi.systems/api/interpreter",
        ),
    ).split(",")
    if u.strip()
]
WIKIDATA_URL = "https://query.wikidata.org/sparql"
GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
GOOGLE_NEARBY_URL = "https://places.googleapis.com/v1/places:searchNearby"
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
HTTP_TIMEOUT_S = 120
# A mirror that will not even accept a connection is skipped quickly.
HTTP_CONNECT_TIMEOUT_S = 15
RETRY_BACKOFF_S = float(os.getenv("FETCH_RETRY_BACKOFF_S", "5"))
OVERPASS_GROUP_DELAY_S = float(os.getenv("OVERPASS_GROUP_DELAY_S", "1.5"))
CACHE_TTL_S = int(os.getenv("FETCH_CACHE_TTL_S", str(7 * 24 * 3600)))
CACHE_DIR = Path(os.getenv("FETCH_CACHE_DIR", ".fetch_cache"))
# Overpass and Wikidata both require an identifying User-Agent.
USER_AGENT = os.getenv(
    "FETCH_USER_AGENT", "OrbisTourismPlanner/0.1 (student capstone project)"
)


def require_env(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise ConfigError(f"{name} is not set. Add it to .env (see .env.example).")
    return value
