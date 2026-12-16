"""Places V3 service (M4): search (Google or local pg_trgm), provisional import, and place insights."""

from __future__ import annotations

import json
import logging
import math
import os
import re
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Optional, Protocol

import httpx

from fetch_engine import config as fetch_config
from fetch_engine.dedup import deduplicate, haversine_m, similarity
from fetch_engine.enrichment.climate_hazard import build_poi_season_rows
from fetch_engine.enrichment.llm_categorize import categorize
from fetch_engine.export import RECOMMENDER_CATEGORY, _DEFAULTS
from fetch_engine.models import POI, RawPOI
from fetch_engine.sources.places_cap import DAILY_CAP_REFUSAL, make_places_daily_cap
from backend.app.places.fields import search_tier_of, tier_of
from backend.app.places.policy import USER_ADD
from backend.app.places.sources import DETAIL_FIELDS
from backend.app.signals.store import JsonSignalStore
from recommender.gem import load_signal_index

from ..places.normalize import google_hours
from ..places.sources import GooglePlaces, PLACES_URL, SEARCH_URL
from .poi_repository import POIDataError, load_region_pois

SEARCH_LIMIT = 8
SEARCH_LOCATION_RADIUS_M = 25_000.0
# The cheapest Text Search mask that still gives a name, an id and a location (Text Search Pro). Rating and review
# count would make every search Enterprise; they come with the import (Place Details) instead.
SEARCH_MASK = (
    "places.id",
    "places.displayName",
    "places.location",
    "places.types",
)

_PRICE_LEVEL_MAP = {
    "PRICE_LEVEL_FREE": 0,
    "PRICE_LEVEL_INEXPENSIVE": 1,
    "PRICE_LEVEL_MODERATE": 2,
    "PRICE_LEVEL_EXPENSIVE": 3,
    "PRICE_LEVEL_VERY_EXPENSIVE": 4,
}

logger = logging.getLogger(__name__)
_STORES = ("memory", "postgres")
_MISSING_SCHEMA_SQLSTATES = frozenset({"42P01", "42703"})

# Map common Google Places types to fetch_engine rule_category hints so rule-based categorization stays offline.
_GOOGLE_TYPE_HINTS = {
    "hindu_temple": "hindu_temple",
    "church": "church",
    "mosque": "mosque",
    "place_of_worship": "place_of_worship",
    "museum": "museum",
    "art_gallery": "tourism=gallery",
    "national_park": "national_park",
    "wildlife_refuge": "wildlife",
    "zoo": "zoo",
    "beach": "beach",
    "observation_deck": "viewpoint",
    "scenic_spot": "viewpoint",
    "park": "park",
    "botanical_garden": "garden",
    "garden": "garden",
    "amusement_park": "theme_park",
    "hiking_area": "trekking",
    "campground": "adventure camp",
    "market": "market",
    "shopping_mall": "market",
    "historical_landmark": "monument",
    "monument": "monument",
    "waterfall": "waterfall",
    "lake": "lake",
    "mountain_peak": "mountain",
    "natural_feature": "mountain",
}

_GOOGLE_FALLBACK_CATEGORY = {
    "hindu_temple": "worship_site",
    "church": "worship_site",
    "mosque": "worship_site",
    "place_of_worship": "worship_site",
    "museum": "museum_gallery",
    "art_gallery": "museum_gallery",
    "national_park": "wildlife_reserve",
    "wildlife_refuge": "wildlife_reserve",
    "zoo": "wildlife_reserve",
    "beach": "beach_waterfront",
    "observation_deck": "viewpoint",
    "scenic_spot": "viewpoint",
    "park": "urban_leisure",
    "botanical_garden": "urban_leisure",
    "garden": "urban_leisure",
    "amusement_park": "urban_leisure",
    "hiking_area": "adventure_sports",
    "campground": "adventure_sports",
    "market": "local_market",
    "shopping_mall": "local_market",
    "historical_landmark": "heritage_monument",
    "monument": "heritage_monument",
    "natural_feature": "natural_landscape",
    "tourist_attraction": "natural_landscape",
}


class PlaceImportUnavailableError(RuntimeError):
    """Raised when POST /api/places/import is called without Google Places configuration."""


class PlaceNotFoundError(KeyError):
    """Raised when a requested place or insights key does not exist."""


class PlaceUpstreamError(RuntimeError):
    """Raised when an upstream Places call returns invalid or unusable data."""


class PlaceQuotaExceededError(RuntimeError):
    """Raised when the shared daily Google Places quota (PLACES_DAILY_CAP) is exhausted."""

    def __init__(self, message: str, *, details: Optional[dict[str, Any]] = None) -> None:
        super().__init__(message)
        self.details = dict(details or {})


class FetchedPoiSchemaError(RuntimeError):
    """Raised when Postgres ``fetched_pois`` table or required V3 columns are missing."""


def _is_missing_schema_error(exc: Exception) -> bool:
    if isinstance(exc, FetchedPoiSchemaError):
        return True
    sqlstate = getattr(exc, "sqlstate", None)
    if sqlstate in _MISSING_SCHEMA_SQLSTATES:
        return True
    return type(exc).__name__ in ("UndefinedTable", "UndefinedColumn")


class FetchedPoiStore(Protocol):
    def search_trgm(
        self,
        q: str,
        *,
        lat: Optional[float] = None,
        lon: Optional[float] = None,
        limit: int = SEARCH_LIMIT,
    ) -> list[dict]: ...

    def find_by_google_place_id(self, google_place_id: str) -> Optional[dict]: ...

    def get_by_key(self, poi_key: str) -> Optional[dict]: ...

    def list_region(self, region: str) -> list[dict]: ...

    def upsert_poi(self, row: dict) -> dict: ...


def _load_defaults_json(data_dir: Path) -> dict[str, Any]:
    path = data_dir / "conditions" / "defaults.json"
    if not path.is_file():
        return {}
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
        return loaded if isinstance(loaded, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _normalise_price_level(value: Any) -> Optional[int]:
    if isinstance(value, bool):
        return None
    if isinstance(value, int) and 0 <= value <= 4:
        return value
    if isinstance(value, str):
        return _PRICE_LEVEL_MAP.get(value.strip().upper())
    return None


def _google_search_item(place: dict) -> dict[str, Any]:
    loc = place.get("location") or {}
    display = place.get("displayName")
    name = display.get("text") if isinstance(display, dict) else (place.get("name") or "")
    rating = place.get("rating")
    count = place.get("userRatingCount")
    if count is None:
        count = place.get("rating_count")
    return {
        "google_place_id": place.get("id") or place.get("google_place_id"),
        "name": str(name or "").strip(),
        "lat": float(loc["latitude"]) if isinstance(loc.get("latitude"), (int, float)) else place.get("lat"),
        "lon": float(loc["longitude"]) if isinstance(loc.get("longitude"), (int, float)) else place.get("lon"),
        "rating": float(rating) if isinstance(rating, (int, float)) and not isinstance(rating, bool) else None,
        "rating_count": int(count) if isinstance(count, int) and not isinstance(count, bool) else None,
        "types": list(place.get("types") or []),
    }


def _row_to_search_item(row: dict) -> dict[str, Any]:
    cat = row.get("category")
    types = list(row.get("types") or ([cat] if cat else []))
    item: dict[str, Any] = {
        "google_place_id": row.get("google_place_id"),
        "name": row.get("name") or "",
        "lat": row.get("latitude") if row.get("latitude") is not None else row.get("lat"),
        "lon": row.get("longitude") if row.get("longitude") is not None else row.get("lon"),
        "rating": row.get("rating"),
        "rating_count": row.get("rating_count"),
        "types": types,
    }
    if row.get("poi_key") or row.get("poi_id"):
        item["poi_key"] = row.get("poi_key") or row.get("poi_id")
    return item


def _canonical_json_poi_key(row: dict) -> str:
    if row.get("poi_key"):
        return str(row["poi_key"])
    if row.get("osm_id"):
        return f"osm:{row['osm_id']}"
    if row.get("wikidata_id"):
        return f"wd:{row['wikidata_id']}"
    if row.get("google_place_id"):
        return f"gp:{row['google_place_id']}"
    return str(row.get("poi_id") or "")


class LocalFetchedPoiStore:
    """In-memory / local JSON-backed `fetched_pois` store with pg_trgm-equivalent trigram matching."""

    def __init__(self, data_dir: Optional[Path] = None, seed_from_data_dir: bool = True) -> None:
        self._data_dir = data_dir
        self._rows: dict[str, dict] = {}
        self._gp_index: dict[str, str] = {}
        if seed_from_data_dir and data_dir is not None:
            self._seed_dir(data_dir)

    def _seed_dir(self, data_dir: Path) -> None:
        if not data_dir.is_dir():
            return
        for path in sorted(data_dir.glob("*_pois.json")):
            region = path.name[: -len("_pois.json")]
            try:
                pois = load_region_pois(region, data_dir)
            except POIDataError:
                continue
            for poi in pois:
                entry = dict(poi)
                entry.setdefault("region", region)
                entry.setdefault("poi_key", _canonical_json_poi_key(entry))
                entry.setdefault("confidence", "curated")
                self.upsert_poi(entry)

    def search_trgm(
        self,
        q: str,
        *,
        lat: Optional[float] = None,
        lon: Optional[float] = None,
        limit: int = SEARCH_LIMIT,
    ) -> list[dict]:
        query = q.strip()
        if not query:
            return []
        q_lower = query.lower()
        scored: list[tuple[tuple[int, float, float, str], dict]] = []
        for row in self._rows.values():
            name = str(row.get("name") or "")
            if not name:
                continue
            sim = similarity(query, name)
            substr = 1 if q_lower in name.lower() else 0
            if sim < 0.15 and not substr:
                continue
            dist = 0.0
            if lat is not None and lon is not None and row.get("latitude") is not None and row.get("longitude") is not None:
                dist = haversine_m(lat, lon, float(row["latitude"]), float(row["longitude"]))
            scored.append(((substr, round(sim, 6), -dist, name.lower()), row))
        scored.sort(key=lambda item: item[0], reverse=True)
        return [deepcopy(row) for _, row in scored[:limit]]

    def find_by_google_place_id(self, google_place_id: str) -> Optional[dict]:
        key = self._gp_index.get(google_place_id)
        if key is None or key not in self._rows:
            return None
        return deepcopy(self._rows[key])

    def get_by_key(self, poi_key: str) -> Optional[dict]:
        if poi_key in self._rows:
            return deepcopy(self._rows[poi_key])
        for row in self._rows.values():
            if row.get("poi_id") == poi_key:
                return deepcopy(row)
        return None

    def list_region(self, region: str) -> list[dict]:
        target = region.strip().lower()
        return [deepcopy(r) for r in self._rows.values() if str(r.get("region") or "").lower() == target]

    def upsert_poi(self, row: dict) -> dict:
        stored = deepcopy(row)
        key = str(stored.get("poi_key") or _canonical_json_poi_key(stored))
        stored["poi_key"] = key
        stored.setdefault("confidence", "curated")
        self._rows[key] = stored
        gp_id = stored.get("google_place_id")
        if gp_id:
            self._gp_index[str(gp_id)] = key
        return deepcopy(stored)


class PostgresFetchedPoiStore:
    """Postgres `fetched_pois` store using `fetched_pois_name_trgm_idx` (`pg_trgm`) and `confidence`/`defaulted`."""

    REQUIRED_TABLES = ("fetched_pois",)
    REQUIRED_COLUMNS = ("confidence", "defaulted")

    _COLS = (
        "poi_key, region, name, category, subcategory, latitude, longitude, "
        "osm_id, wikidata_id, google_place_id, description, sources, hints, confidence, defaulted"
    )

    def __init__(self, dsn: str, connect: Optional[Callable] = None) -> None:
        self._dsn = dsn
        self._connect = connect

    def _open(self):
        if self._connect is not None:
            return self._connect(self._dsn)
        import psycopg

        return psycopg.connect(self._dsn)

    def check(self) -> None:
        with self._open() as conn:
            missing_tables = [
                t for t in self.REQUIRED_TABLES
                if (row := conn.execute("select to_regclass(%s)", (f"public.{t}",)).fetchone()) is None or row[0] is None
            ]
            if missing_tables:
                raise FetchedPoiSchemaError(
                    f"Missing database table(s): {', '.join(missing_tables)}. Run fetch_engine schema migration first."
                )
            col_rows = conn.execute(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = 'fetched_pois'"
            ).fetchall()
            present = {str(r[0]) for r in col_rows if r and r[0]}
            missing_cols = [col for col in self.REQUIRED_COLUMNS if col not in present]
            if missing_cols:
                raise FetchedPoiSchemaError(
                    f"Missing required column(s) on fetched_pois: {', '.join(missing_cols)}. "
                    "Run fetch_engine schema migration first."
                )

    @classmethod
    def _row_to_dict(cls, row: tuple) -> dict[str, Any]:
        return {
            "poi_key": row[0],
            "region": row[1],
            "name": row[2],
            "category": row[3],
            "subcategory": row[4],
            "latitude": row[5],
            "longitude": row[6],
            "osm_id": row[7],
            "wikidata_id": row[8],
            "google_place_id": row[9],
            "description": row[10],
            "sources": list(row[11] or []),
            "hints": row[12] if isinstance(row[12], list) else (json.loads(row[12]) if row[12] else []),
            "confidence": row[13] or "curated",
            "defaulted": list(row[14] or []) if len(row) > 14 else [],
        }

    def search_trgm(
        self,
        q: str,
        *,
        lat: Optional[float] = None,
        lon: Optional[float] = None,
        limit: int = SEARCH_LIMIT,
    ) -> list[dict]:
        query = q.strip()
        if not query:
            return []
        like_q = f"%{query}%"
        sql = (
            f"SELECT {self._COLS} FROM fetched_pois "
            "WHERE name %% %s OR name ILIKE %s "
            "ORDER BY similarity(name, %s) DESC, name ASC "
            "LIMIT %s"
        )
        with self._open() as conn:
            rows = conn.execute(sql, (query, like_q, query, limit)).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def find_by_google_place_id(self, google_place_id: str) -> Optional[dict]:
        sql = f"SELECT {self._COLS} FROM fetched_pois WHERE google_place_id = %s LIMIT 1"
        with self._open() as conn:
            row = conn.execute(sql, (google_place_id,)).fetchone()
        return self._row_to_dict(row) if row is not None else None

    def get_by_key(self, poi_key: str) -> Optional[dict]:
        sql = f"SELECT {self._COLS} FROM fetched_pois WHERE poi_key = %s LIMIT 1"
        with self._open() as conn:
            row = conn.execute(sql, (poi_key,)).fetchone()
        return self._row_to_dict(row) if row is not None else None

    def list_region(self, region: str) -> list[dict]:
        sql = f"SELECT {self._COLS} FROM fetched_pois WHERE region = %s"
        with self._open() as conn:
            rows = conn.execute(sql, (region,)).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def upsert_poi(self, row: dict) -> dict:
        stored = deepcopy(row)
        sql = """
        INSERT INTO fetched_pois (
            poi_key, region, name, category, subcategory, latitude, longitude, geom,
            osm_id, wikidata_id, google_place_id, description, sources, hints, confidence, defaulted
        )
        VALUES (
            %(poi_key)s, %(region)s, %(name)s, %(category)s, %(subcategory)s, %(latitude)s, %(longitude)s,
            ST_SetSRID(ST_MakePoint(%(longitude)s, %(latitude)s), 4326)::geography,
            %(osm_id)s, %(wikidata_id)s, %(google_place_id)s, %(description)s,
            %(sources)s, %(hints)s::jsonb, %(confidence)s, %(defaulted)s
        )
        ON CONFLICT (poi_key) DO UPDATE SET
            name = EXCLUDED.name,
            category = EXCLUDED.category,
            subcategory = EXCLUDED.subcategory,
            latitude = EXCLUDED.latitude,
            longitude = EXCLUDED.longitude,
            geom = EXCLUDED.geom,
            osm_id = EXCLUDED.osm_id,
            wikidata_id = EXCLUDED.wikidata_id,
            google_place_id = EXCLUDED.google_place_id,
            description = EXCLUDED.description,
            sources = EXCLUDED.sources,
            hints = EXCLUDED.hints,
            confidence = EXCLUDED.confidence,
            defaulted = EXCLUDED.defaulted,
            updated_at = now()
        """
        params = {
            "poi_key": stored["poi_key"],
            "region": stored["region"],
            "name": stored["name"],
            "category": stored.get("category"),
            "subcategory": stored.get("subcategory"),
            "latitude": float(stored["latitude"]),
            "longitude": float(stored["longitude"]),
            "osm_id": stored.get("osm_id"),
            "wikidata_id": stored.get("wikidata_id"),
            "google_place_id": stored.get("google_place_id"),
            "description": stored.get("description"),
            "sources": list(stored.get("sources") or []),
            "hints": json.dumps(list(stored.get("hints") or [])),
            "confidence": stored.get("confidence") or "provisional",
            "defaulted": list(stored.get("defaulted") or []),
        }
        with self._open() as conn:
            conn.execute(sql, params)
        return stored


def make_fetched_poi_store_with_status(
    itinerary_store_kind: str,
    dsn: Optional[str] = None,
    *,
    data_dir: Optional[Path] = None,
    connect: Optional[Callable] = None,
) -> tuple[FetchedPoiStore, str, Optional[str]]:
    """Select LocalFetchedPoiStore or PostgresFetchedPoiStore, falling back safely on missing schema."""

    kind = (itinerary_store_kind or "memory").strip().lower()
    if kind not in _STORES:
        raise ValueError(f"Unknown ITINERARY_STORE '{kind}'. Expected one of: {', '.join(_STORES)}.")
    if kind == "memory":
        return LocalFetchedPoiStore(data_dir=data_dir), "memory", None

    resolved_dsn = (dsn or "").strip()
    if not resolved_dsn:
        reason = "ITINERARY_STORE=postgres but DATABASE_URL is not set"
        logger.warning("%s; falling back to LocalFetchedPoiStore (%s).", reason, data_dir)
        return LocalFetchedPoiStore(data_dir=data_dir), "memory_fallback", reason

    pg_store = PostgresFetchedPoiStore(resolved_dsn, connect=connect)
    try:
        pg_store.check()
        return pg_store, "postgres", None
    except Exception as exc:
        if not _is_missing_schema_error(exc):
            raise
        reason = f"Postgres fetched_pois schema unavailable ({type(exc).__name__}: {exc})"
        logger.warning("%s; falling back to LocalFetchedPoiStore (%s).", reason, data_dir)
        return LocalFetchedPoiStore(data_dir=data_dir), "memory_fallback", reason


def make_fetched_poi_store(
    itinerary_store_kind: str,
    dsn: Optional[str] = None,
    *,
    data_dir: Optional[Path] = None,
    connect: Optional[Callable] = None,
) -> FetchedPoiStore:
    store, _, _ = make_fetched_poi_store_with_status(
        itinerary_store_kind,
        dsn,
        data_dir=data_dir,
        connect=connect,
    )
    return store


class GooglePlaceSearchAndDetailsClient:
    """Thin Places API (New) wrapper for Text Search and Place Details."""

    def __init__(
        self,
        api_key: str,
        *,
        get: Optional[Callable[[str, dict], dict]] = None,
        post: Optional[Callable[[str, dict, dict], dict]] = None,
        daily_cap: Any = None,
        usage_store: Any = None,
        usage_path: Optional[Path] = None,
        use_db: bool = False,
    ) -> None:
        self._places = GooglePlaces(api_key, get=get, post=post)
        self._key = api_key
        self._post = post or self._default_post
        self._daily_cap = daily_cap
        self._usage_store = usage_store
        self._usage_path = usage_path
        self._use_db = use_db

    @staticmethod
    def _default_post(url: str, headers: dict, body: dict) -> dict:
        resp = httpx.post(url, headers=headers, json=body, timeout=4.0)
        resp.raise_for_status()
        return resp.json()

    def _resolve_cap(self):
        if self._daily_cap is not None:
            return self._daily_cap
        return make_places_daily_cap(
            usage_store=self._usage_store,
            usage_path=self._usage_path,
            use_db=self._use_db,
        )

    def _consume_quota(self, tier: str) -> None:
        """Count one Google call of `tier` in the shared Places ledger (user-started: trigger user_add), or refuse."""
        cap = self._resolve_cap()
        if not cap.take(tier=tier, trigger=USER_ADD):
            status = {**cap.status(), "reason": getattr(cap, "last_refusal", None), "tier": tier}
            if status["reason"] in (None, DAILY_CAP_REFUSAL):
                message = f"Daily Google Places request limit reached ({status['used']}/{status['limit']}); try again tomorrow."
            else:
                message = f"Google Places lookups are paused by the monthly budget ({status['reason']}); showing saved data."
            raise PlaceQuotaExceededError(message, details=status)

    def search_text(
        self,
        query: str,
        *,
        lat: Optional[float] = None,
        lon: Optional[float] = None,
        limit: int = SEARCH_LIMIT,
    ) -> list[dict]:
        cleaned = (query or "").strip()
        if not cleaned:
            raise ValueError("Query parameter 'q' must not be empty.")
        if lat is not None and not (-90.0 <= lat <= 90.0):
            raise ValueError("Latitude must be between -90 and 90.")
        if lon is not None and not (-180.0 <= lon <= 180.0):
            raise ValueError("Longitude must be between -180 and 180.")
        self._consume_quota(search_tier_of(SEARCH_MASK))
        headers = {
            "X-Goog-Api-Key": self._key,
            "X-Goog-FieldMask": ",".join(SEARCH_MASK),
            "Content-Type": "application/json",
        }
        body: dict[str, Any] = {
            "textQuery": cleaned,
            "maxResultCount": max(1, min(limit, SEARCH_LIMIT)),
        }
        if lat is not None and lon is not None:
            body["locationBias"] = {
                "circle": {
                    "center": {"latitude": lat, "longitude": lon},
                    "radius": SEARCH_LOCATION_RADIUS_M,
                }
            }
        data = self._post(SEARCH_URL, headers, body)
        return list((data or {}).get("places") or [])[:SEARCH_LIMIT]

    def details(self, place_id: str) -> dict:
        cleaned = (place_id or "").strip()
        if not cleaned:
            raise ValueError("google_place_id must not be empty.")
        self._consume_quota(tier_of(DETAIL_FIELDS))
        return self._places.details(cleaned)


def _google_payload_to_raw_poi(payload: dict) -> RawPOI:
    loc = payload.get("location") or {}
    lat = loc.get("latitude") if isinstance(loc, dict) else payload.get("lat")
    lon = loc.get("longitude") if isinstance(loc, dict) else payload.get("lon")
    if not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)):
        raise PlaceUpstreamError("Google Place Details payload is missing coordinates.")

    display = payload.get("displayName")
    name = display.get("text") if isinstance(display, dict) else payload.get("name")
    name = str(name or "").strip()
    if not name:
        raise PlaceUpstreamError("Google Place Details payload is missing a place name.")

    gp_id = str(payload.get("id") or payload.get("google_place_id") or "").strip()
    if not gp_id:
        raise PlaceUpstreamError("Google Place Details payload is missing a place id.")

    hints: list[str] = []
    raw_types = list(payload.get("types") or [])
    primary_type = payload.get("primaryType")
    for gtype in ([primary_type] if primary_type else []) + raw_types:
        mapped = _GOOGLE_TYPE_HINTS.get(str(gtype or "").lower())
        if mapped and mapped not in hints:
            hints.append(mapped)

    editorial = payload.get("editorialSummary")
    description = editorial.get("text") if isinstance(editorial, dict) else payload.get("description")
    tags = {f"google_type:{t}": "1" for t in raw_types if t}
    if primary_type:
        tags["primaryType"] = str(primary_type)

    return RawPOI(
        source="google",
        source_id=gp_id,
        name=name,
        latitude=float(lat),
        longitude=float(lon),
        google_place_id=gp_id,
        description=description,
        hints=hints,
        tags=tags,
    )


def _existing_row_to_raw_poi(row: dict) -> Optional[RawPOI]:
    lat = row.get("latitude")
    lon = row.get("longitude")
    name = str(row.get("name") or "").strip()
    if not name or not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)):
        return None
    sources = list(row.get("sources") or [])
    if row.get("osm_id"):
        source = "osm"
        source_id = str(row["osm_id"])
    elif row.get("wikidata_id"):
        source = "wikidata"
        source_id = str(row["wikidata_id"])
    elif row.get("google_place_id"):
        source = "google"
        source_id = str(row["google_place_id"])
    elif sources and sources[0] in ("osm", "wikidata", "google"):
        source = sources[0]
        source_id = str(row.get("poi_key") or row.get("poi_id") or name)
    else:
        source = "osm"
        source_id = str(row.get("poi_key") or row.get("poi_id") or name)

    hints = list(row.get("hints") or [])
    if row.get("category"):
        hints.append(str(row["category"]))
    if row.get("subcategory"):
        hints.append(str(row["subcategory"]))

    return RawPOI(
        source=source,
        source_id=source_id,
        name=name,
        latitude=float(lat),
        longitude=float(lon),
        osm_id=row.get("osm_id"),
        wikidata_id=row.get("wikidata_id"),
        google_place_id=row.get("google_place_id"),
        description=row.get("description"),
        hints=hints,
        tags={"_existing_poi_key": str(row.get("poi_key") or "")},
    )


def _resolve_fetch_category(poi: POI, payload: dict) -> str:
    categorized = categorize([poi], use_llm=False)
    if categorized and categorized[0].category in fetch_config.TAXONOMY:
        return str(categorized[0].category)

    for candidate_type in ([payload.get("primaryType")] + list(payload.get("types") or [])):
        mapped = _GOOGLE_FALLBACK_CATEGORY.get(str(candidate_type or "").lower())
        if mapped:
            poi.category = mapped
            return mapped

    poi.category = "natural_landscape"
    return "natural_landscape"


def _extract_opening_hours(payload: dict) -> Optional[Any]:
    if payload.get("opening_hours"):
        return payload["opening_hours"]
    reg = payload.get("regularOpeningHours")
    cur = payload.get("currentOpeningHours")
    extracted = google_hours(reg, cur)
    if extracted:
        return extracted
    for block in (cur, reg):
        if isinstance(block, dict) and block.get("weekdayDescriptions"):
            return list(block["weekdayDescriptions"])
    return None


def _compute_trend(rows: list[dict]) -> Optional[str]:
    month_totals: list[tuple[str, float]] = []
    for row in rows:
        month = str(row.get("month") or "")
        activity = float(row.get("adds") or 0.0) + float(row.get("visits") or 0.0)
        if month:
            month_totals.append((month, activity))
    if len(month_totals) < 2:
        return None
    month_totals.sort(key=lambda item: item[0])
    prev_val = month_totals[-2][1]
    curr_val = month_totals[-1][1]
    if curr_val > prev_val * 1.15 and curr_val - prev_val >= 1.0:
        return "rising"
    if curr_val < prev_val * 0.85 and prev_val - curr_val >= 1.0:
        return "falling"
    return "steady"


class PlacesV3Service:
    """Service layer backing M4 endpoints (`search`, `import`, `insights`)."""

    def __init__(
        self,
        *,
        data_dir: Path,
        fetched_store: Optional[FetchedPoiStore] = None,
        signal_store: Any = None,
        event_store: Any = None,
        google_client: Any = None,
        daily_cap: Any = None,
        usage_store: Any = None,
        usage_path: Optional[Path] = None,
        use_db: bool = False,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        facts_provider: Optional[Callable[[str], Any]] = None,
    ) -> None:
        self.data_dir = Path(data_dir)
        # PlaceDetailsService.facts (GET /api/places/{id}/facts): insights take rating fields from there when stored
        self.facts_provider = facts_provider
        self.fetched_store = fetched_store or LocalFetchedPoiStore(data_dir=self.data_dir)
        self.signal_store = signal_store
        self.event_store = event_store
        self._google_client = google_client
        self._daily_cap = daily_cap
        self._usage_store = usage_store
        self._usage_path = usage_path
        self._use_db = use_db
        self._clock = clock

    def _active_google_client(self):
        if self._google_client is not None:
            return self._google_client
        key = (os.getenv("GOOGLE_PLACES_API_KEY") or "").strip()
        if not key:
            return None
        return GooglePlaceSearchAndDetailsClient(
            key,
            daily_cap=self._daily_cap,
            usage_store=self._usage_store,
            usage_path=self._usage_path,
            use_db=self._use_db,
        )

    def _signal_map(self) -> dict[str, dict]:
        store = self.signal_store
        if store is None:
            snap = self.data_dir / "signals_snapshot.json"
            if not snap.exists():
                return {}
            store = JsonSignalStore(snap)
        return load_signal_index(store)

    def search(
        self,
        q: str,
        *,
        lat: Optional[float] = None,
        lon: Optional[float] = None,
    ) -> dict[str, Any]:
        query = q.strip()
        if not query:
            raise ValueError("Query parameter 'q' must not be empty.")
        if lat is not None and not (-90.0 <= lat <= 90.0):
            raise ValueError("Latitude must be between -90 and 90.")
        if lon is not None and not (-180.0 <= lon <= 180.0):
            raise ValueError("Longitude must be between -180 and 180.")

        google = self._active_google_client()
        if google is not None:
            raw_places = google.search_text(query, lat=lat, lon=lon, limit=SEARCH_LIMIT)
            items = [_google_search_item(p) for p in raw_places[:SEARCH_LIMIT]]
            return {"results": items, "source": "google"}

        local_rows = self.fetched_store.search_trgm(query, lat=lat, lon=lon, limit=SEARCH_LIMIT)
        sig_map = self._signal_map()
        items = []
        for row in local_rows[:SEARCH_LIMIT]:
            item = _row_to_search_item(row)
            key = str(row.get("poi_key") or row.get("poi_id") or "")
            sig = sig_map.get(key) or (sig_map.get(str(row.get("poi_id"))) if row.get("poi_id") else None)
            if sig:
                if item.get("rating") is None:
                    item["rating"] = sig.get("rating")
                if item.get("rating_count") is None:
                    item["rating_count"] = sig.get("rating_count")
            items.append(item)
        return {"results": items, "source": "local"}

    def import_place(self, google_place_id: str, region: str) -> dict[str, Any]:
        gp_id = google_place_id.strip()
        region_key = region.strip().lower()
        if not gp_id:
            raise ValueError("google_place_id must not be empty.")
        if not re.fullmatch(r"[a-z0-9_]+", region_key):
            raise ValueError(f"Invalid region '{region}'.")

        google = self._active_google_client()
        if google is None:
            raise PlaceImportUnavailableError("Place import is not set up on this server.")

        existing = self.fetched_store.find_by_google_place_id(gp_id)
        if existing is not None:
            return self._existing_import_response(existing)

        payload = google.details(gp_id)
        if not isinstance(payload, dict) or not payload:
            raise PlaceUpstreamError(f"Empty Place Details payload for {gp_id}.")
        payload.setdefault("id", gp_id)

        new_raw = _google_payload_to_raw_poi(payload)
        existing_raws: list[RawPOI] = []
        existing_by_key: dict[str, dict] = {}
        for row in self.fetched_store.list_region(region_key):
            raw = _existing_row_to_raw_poi(row)
            if raw is not None:
                existing_raws.append(raw)
                existing_by_key[str(row.get("poi_key") or "")] = row

        merged_pois = deduplicate([*existing_raws, new_raw])
        target = next(
            (p for p in merged_pois if p.google_place_id == gp_id),
            None,
        )
        if target is None:
            target = next(
                (
                    p
                    for p in merged_pois
                    if abs(p.latitude - new_raw.latitude) < 1e-5 and abs(p.longitude - new_raw.longitude) < 1e-5
                ),
                None,
            )
        if target is None:
            raise PlaceUpstreamError(f"Failed to resolve deduplicated POI for {gp_id}.")

        resolved_key = target.tags.get("_existing_poi_key") or target.key
        prior_row = existing_by_key.get(resolved_key)
        fetch_cat = (
            prior_row.get("category")
            if prior_row and prior_row.get("category") in fetch_config.TAXONOMY
            else _resolve_fetch_category(target, payload)
        )
        target.category = fetch_cat
        rec_cat = RECOMMENDER_CATEGORY.get(fetch_cat, "nature")

        defaults_doc = _load_defaults_json(self.data_dir)
        cat_defaults = (defaults_doc.get("categories") or {}).get(rec_cat, {})
        default_minutes, default_indoor = _DEFAULTS.get(fetch_cat, (60, False))

        defaulted: list[str] = []
        opening_hours = _extract_opening_hours(payload)
        if opening_hours is None:
            opening_hours = deepcopy(cat_defaults.get("opening_hours")) if cat_defaults.get("opening_hours") else "09:00-17:00"
            defaulted.append("opening_hours")

        dwell_time = payload.get("visit_duration_minutes") or payload.get("dwell_time")
        if not isinstance(dwell_time, int) or dwell_time <= 0:
            dwell_time = int(cat_defaults.get("visit_duration_minutes") or default_minutes)
            defaulted.append("visit_duration_minutes")

        entry_cost = payload.get("entry_cost")
        if not isinstance(entry_cost, (int, float)) or isinstance(entry_cost, bool):
            entry_cost = float(cat_defaults.get("entry_cost") or 0)
            defaulted.append("entry_cost")

        season_input = {
            "poi_key": resolved_key,
            "name": target.name,
            "category": rec_cat,
            "indoor": default_indoor,
            "outdoor": not default_indoor,
            "rain": cat_defaults.get("rain"),
        }
        season_rows, season_note = build_poi_season_rows(season_input, region_key, data_dir=self.data_dir)

        row_to_store = {
            "poi_key": resolved_key,
            "poi_id": (prior_row or {}).get("poi_id") or resolved_key,
            "region": region_key,
            "name": target.name,
            "category": rec_cat,
            "fetch_category": fetch_cat,
            "subcategory": target.subcategory or (prior_row or {}).get("subcategory"),
            "latitude": round(float(target.latitude), 6),
            "longitude": round(float(target.longitude), 6),
            "osm_id": target.osm_id or (prior_row or {}).get("osm_id"),
            "wikidata_id": target.wikidata_id or (prior_row or {}).get("wikidata_id"),
            "google_place_id": target.google_place_id or gp_id,
            "description": target.description or (prior_row or {}).get("description"),
            "sources": list(target.sources),
            "hints": list(target.hints),
            "indoor": default_indoor,
            "outdoor": not default_indoor,
            "opening_hours": opening_hours,
            "visit_duration_minutes": dwell_time,
            "entry_cost": entry_cost,
            "season_note": season_note,
            "confidence": "provisional",
            "defaulted": list(defaulted),
        }
        stored = self.fetched_store.upsert_poi(row_to_store)
        self._upsert_imported_signal(stored, payload, season_rows, season_note)
        return {
            "poi": stored,
            "confidence": "provisional",
            "defaulted": defaulted,
        }

    def _existing_import_response(self, existing: dict) -> dict[str, Any]:
        confidence = existing.get("confidence") or "curated"
        defaulted = list(existing.get("defaulted") or [])
        return {
            "poi": existing,
            "confidence": confidence,
            "defaulted": defaulted,
        }

    def _upsert_imported_signal(
        self,
        poi_row: dict,
        payload: dict,
        season_rows: list[dict],
        season_note: Optional[str],
    ) -> None:
        if self.signal_store is None or not hasattr(self.signal_store, "upsert"):
            return
        now = self._clock()
        expires = now + timedelta(days=30)
        rating = payload.get("rating")
        count = payload.get("userRatingCount")
        if count is None:
            count = payload.get("rating_count")
        sig_row = {
            "poi_key": poi_row["poi_key"],
            "poi_id": poi_row.get("poi_id") or poi_row["poi_key"],
            "name": poi_row["name"],
            "source": "google",
            "rating": float(rating) if isinstance(rating, (int, float)) and not isinstance(rating, bool) else None,
            "rating_count": int(count) if isinstance(count, int) and not isinstance(count, bool) else None,
            "price_level": _normalise_price_level(payload.get("priceLevel")),
            "season_note": season_note,
            "season": season_rows,
            "fetched_at": now.isoformat(),
            "expires_at": expires.isoformat(),
        }
        try:
            self.signal_store.upsert(sig_row)
        except Exception as exc:
            logger.warning("Failed persisting signal for imported place %s: %s", poi_row.get("poi_key"), exc)

    def _resolve_poi_aliases(self, poi_key: str) -> tuple[Optional[dict], set[str]]:
        aliases: set[str] = {poi_key}
        poi_row = self.fetched_store.get_by_key(poi_key)
        if poi_row is None and self.data_dir.is_dir():
            for path in sorted(self.data_dir.glob("*_pois.json")):
                region = path.name[: -len("_pois.json")]
                try:
                    for row in load_region_pois(region, self.data_dir):
                        if row.get("poi_id") == poi_key or row.get("poi_key") == poi_key:
                            poi_row = row
                            break
                except POIDataError:
                    continue
                if poi_row is not None:
                    break
        if poi_row is not None:
            for candidate in (poi_row.get("poi_key"), poi_row.get("poi_id"), _canonical_json_poi_key(poi_row)):
                if isinstance(candidate, str) and candidate.strip():
                    aliases.add(candidate.strip())
        return poi_row, aliases

    def _lookup_signal(self, aliases: set[str]) -> Optional[dict]:
        if self.signal_store is not None and hasattr(self.signal_store, "get"):
            for key in aliases:
                found = self.signal_store.get(key)
                if found:
                    return found
        sig_map = self._signal_map()
        for key in aliases:
            if key in sig_map:
                return sig_map[key]
        return None

    def get_insights(self, poi_key: str) -> dict[str, Any]:
        target = poi_key.strip()
        if not target:
            raise PlaceNotFoundError(poi_key)

        poi_row, aliases = self._resolve_poi_aliases(target)
        signal = self._lookup_signal(aliases)

        stats: dict[str, list[dict]] = {}
        if self.event_store is not None and hasattr(self.event_store, "stats"):
            try:
                stats = self.event_store.stats() or {}
            except Exception:
                stats = {}

        matching_stats = [
            row
            for row in (stats.get("place_stats") or [])
            if isinstance(row, dict) and str(row.get("poi_key") or "") in aliases
        ]
        matching_peaks = [
            row
            for row in (stats.get("place_peak") or [])
            if isinstance(row, dict) and str(row.get("poi_key") or "") in aliases
        ]

        if poi_row is None and signal is None and not matching_stats and not matching_peaks:
            raise PlaceNotFoundError(target)

        out: dict[str, Any] = {}
        if signal:
            if signal.get("rating") is not None:
                out["rating"] = signal["rating"]
            if signal.get("rating_count") is not None:
                out["rating_count"] = signal["rating_count"]
            if signal.get("source"):
                out["source"] = signal["source"]
            if signal.get("fetched_at"):
                out["fetched_at"] = signal["fetched_at"]

            season_items = [
                {"month": int(r["month"]), "demand_index": r["demand_index"]}
                for r in (signal.get("season") or [])
                if isinstance(r, dict) and r.get("month") is not None and r.get("demand_index") is not None
            ]
            if season_items:
                out["season"] = season_items

            hazard_items = [
                {"month": int(r["month"]), "level": r["hazard_level"]}
                for r in (signal.get("season") or [])
                if isinstance(r, dict) and r.get("month") is not None and r.get("hazard_level") is not None
            ]
            if hazard_items:
                out["hazard"] = hazard_items

        if matching_stats:
            total_visits = sum(float(r.get("visits") or 0.0) for r in matching_stats)
            out["learned_visits"] = int(total_visits) if total_visits.is_integer() else round(total_visits, 2)
            trend = _compute_trend(matching_stats)
            if trend is not None:
                out["trend"] = trend

        if matching_peaks:
            peaks = sorted(
                (
                    {
                        "weekday": int(r["weekday"]),
                        "hour": int(r["hour"]),
                        "level": r["level"],
                    }
                    for r in matching_peaks
                    if r.get("weekday") is not None and r.get("hour") is not None and r.get("level") is not None
                ),
                key=lambda item: (item["weekday"], item["hour"]),
            )
            if peaks:
                out["peak_hours"] = peaks

        self._apply_place_facts(target, out)
        return out

    def _apply_place_facts(self, poi_key: str, out: dict[str, Any]) -> None:
        """Rating, count, source and age from the same merged facts as /facts, so the two endpoints agree."""
        if self.facts_provider is None:
            return
        try:
            facts = self.facts_provider(poi_key)
        except KeyError:
            return
        except Exception:
            logger.warning("Place facts unavailable for insights of %s", poi_key, exc_info=True)
            return
        for name in ("rating", "rating_count"):
            fact = facts.fields.get(name)
            if fact is not None and fact.value is not None:
                out[name] = fact.value
                out["source"] = fact.source
                out["fetched_at"] = fact.fetched_at
