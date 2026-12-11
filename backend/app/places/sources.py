"""Stage 1, procurement: candidate records for one place, each turned into a SourceRecord (stage 2 shape).

Sources: our stored record (OSM/Wikidata baseline from fetch_engine), Google Places (New) Place Details (searched by
name and location when we have no place id; only the top result within 300 m is taken), and later the official
website and web search (phase 4). The Google key stays on the server; every HTTP call is injectable for tests.
"""

from __future__ import annotations

import os
import logging
import math
from typing import Callable, Optional

from .fields import G1, G2, G3, G4, SEARCH_FIELDS, build_mask
from .normalize import google_hours, normalise_address, normalise_phone, normalise_url
from .models import SourceRecord

logger = logging.getLogger(__name__)

PLACES_URL = "https://places.googleapis.com/v1/places"
SEARCH_URL = "https://places.googleapis.com/v1/places:searchText"
MATCH_RADIUS_M = 300.0
# Field masks come from fields.py (spec 11): groups G1-G4, never reviews/photos/atmosphere. The search asks for the
# id only, which keeps it in the free "Text Search Essentials (IDs Only)" SKU.
DETAIL_FIELDS = build_mask((G1, G2, G3, G4))[0]

HttpGet = Callable[[str, dict], dict]          # (url, headers) -> json
HttpPost = Callable[[str, dict, dict], dict]   # (url, headers, body) -> json


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * 6_371_000.0 * math.asin(math.sqrt(a))


def stored_record(poi: dict, fetched_at: str) -> SourceRecord:
    """Our stored POI (data/<region>_pois.json, from fetch_engine: OSM/Wikidata) as the baseline record."""

    hints = [f"category={poi['category']}"] if poi.get("category") else []
    if poi.get("subcategory"):
        hints.append(f"subcategory={poi['subcategory']}")
    return SourceRecord(
        source="osm", source_id=str(poi.get("osm_id") or poi.get("poi_id")), name=poi.get("name"),
        lat=poi.get("latitude"), lon=poi.get("longitude"), fetched_at=fetched_at, hints=hints,
        wikidata_id=poi.get("wikidata_id"), osm_id=poi.get("osm_id"), google_place_id=poi.get("google_place_id"),
        website=normalise_url(poi.get("website")), phone=normalise_phone(poi.get("phone")),
        raw={k: poi.get(k) for k in ("poi_id", "name", "category", "subcategory", "wikidata_id", "description",
                                     "latitude", "longitude", "entry_cost", "entry_cost_known", "override_source")},
    )


def _default_get(url: str, headers: dict) -> dict:
    import httpx

    r = httpx.get(url, headers=headers, timeout=4.0, follow_redirects=True)
    r.raise_for_status()
    return r.json()


def _default_post(url: str, headers: dict, body: dict) -> dict:
    import httpx

    r = httpx.post(url, headers=headers, json=body, timeout=4.0)
    r.raise_for_status()
    return r.json()


class GooglePlaces:
    """Google Places API (New): Text Search to find the place id, Place Details for the fields."""

    def __init__(self, api_key: str, get: Optional[HttpGet] = None, post: Optional[HttpPost] = None) -> None:
        if not api_key:
            raise ValueError("GooglePlaces needs GOOGLE_PLACES_API_KEY")
        self._key = api_key
        self._get = get or _default_get
        self._post = post or _default_post
        self.calls = 0

    def _headers(self, fields: tuple[str, ...]) -> dict:
        return {"X-Goog-Api-Key": self._key, "X-Goog-FieldMask": ",".join(fields), "Content-Type": "application/json"}

    def find_id(self, name: str, lat: float, lon: float) -> Optional[str]:
        """The top Text Search result inside a ~300 m box around our point (IDs Only: free). The details call that
        follows brings the location, and the matcher rejects a place that is too far (stage 4)."""

        dlat = MATCH_RADIUS_M / 110_540.0
        dlon = MATCH_RADIUS_M / (111_320.0 * max(0.2, math.cos(math.radians(lat))))
        body = {"textQuery": name, "maxResultCount": 1,
                "locationRestriction": {"rectangle": {"low": {"latitude": lat - dlat, "longitude": lon - dlon},
                                                      "high": {"latitude": lat + dlat, "longitude": lon + dlon}}}}
        self.calls += 1
        data = self._post(SEARCH_URL, self._headers(SEARCH_FIELDS), body)
        for place in (data.get("places") or [])[:1]:
            return place.get("id")
        return None

    def details(self, place_id: str, fields: Optional[tuple[str, ...]] = None) -> dict:
        """Place Details with this mask (default: G1-G4). The caller picks the groups (policy.py)."""
        self.calls += 1
        return self._get(f"{PLACES_URL}/{place_id}", self._headers(fields or DETAIL_FIELDS))


def google_record(payload: dict, fetched_at: str) -> SourceRecord:
    """A Place Details payload (New API) as a SourceRecord. Google gives no entry fee."""

    loc = payload.get("location") or {}
    phone = normalise_phone(payload.get("internationalPhoneNumber")) or normalise_phone(payload.get("nationalPhoneNumber"))
    rating = payload.get("rating")
    count = payload.get("userRatingCount")
    return SourceRecord(
        source="google", source_id=payload.get("id"), google_place_id=payload.get("id"),
        name=(payload.get("displayName") or {}).get("text"), lat=loc.get("latitude"), lon=loc.get("longitude"),
        fetched_at=fetched_at, address=normalise_address(payload.get("formattedAddress")), phone=phone,
        website=normalise_url(payload.get("websiteUri")),
        opening_hours=google_hours(payload.get("regularOpeningHours"), payload.get("currentOpeningHours")),
        types=list(payload.get("types") or []), primary_type=payload.get("primaryType"),
        rating=float(rating) if isinstance(rating, (int, float)) else None,
        rating_count=int(count) if isinstance(count, int) else None,
        price_level=payload.get("priceLevel"), status=payload.get("businessStatus"),
        reservable=payload.get("reservable") if isinstance(payload.get("reservable"), bool) else None,
        maps_url=normalise_url(payload.get("googleMapsUri")), raw=payload,
    )


Box = tuple[float, float, float, float]  # south, west, north, east


def box_size_m(box: Box) -> float:
    s, w, n, e = box
    return min(haversine_m(s, w, n, w), haversine_m(s, w, s, e))


def bbox_search(fetch: Callable[[Box], list[dict]], box: Box, cap: int = 20, min_size_m: float = 25.0) -> list[dict]:
    """Bulk Google fetch by variable bounding-box recursion (Low et al. 2021): when a box returns `cap` results (the
    API's page limit) split it into four and search each, until boxes are below `min_size_m`. Deduplicated by id."""

    seen: dict[str, dict] = {}
    stack = [box]
    while stack:
        b = stack.pop()
        found = fetch(b)
        for place in found:
            seen.setdefault(place.get("id") or repr(place), place)
        if len(found) >= cap and box_size_m(b) / 2 >= min_size_m:
            s, w, n, e = b
            mlat, mlon = (s + n) / 2, (w + e) / 2
            stack += [(s, w, mlat, mlon), (s, mlon, mlat, e), (mlat, w, n, mlon), (mlat, mlon, n, e)]
    return list(seen.values())


WIKIDATA_ENTITY_URL = "https://www.wikidata.org/wiki/Special:EntityData/{id}.json"


def wikidata_headers() -> dict:
    """Wikimedia's User-Agent policy: a named client, a way to reach the operator, and the library; a bare name gets 403.

    WIKIDATA_USER_AGENT (or FETCH_USER_AGENT, shared with the fetch engine) replaces the default; put a contact
    (a URL or an email) in it, e.g. "OrbisTripPlanner/1.0 (https://github.com/you/orbis; you@example.com)".
    """
    import httpx

    ua = (os.getenv("WIKIDATA_USER_AGENT") or os.getenv("FETCH_USER_AGENT") or "").strip()
    if not ua:
        ua = "OrbisTripPlanner/1.0 (Kerala trip planner, student capstone project)"
    return {"User-Agent": f"{ua} httpx/{httpx.__version__}", "Accept": "application/json"}


def _claim(entity: dict, prop: str):
    for c in (entity.get("claims") or {}).get(prop) or []:
        value = ((c.get("mainsnak") or {}).get("datavalue") or {}).get("value")
        if value is not None:
            return value
    return None


def wikidata_record(entity: dict, fetched_at: str) -> SourceRecord:
    """A Wikidata entity (Special:EntityData JSON) as a SourceRecord: label, coordinates (P625), official website
    (P856), phone (P1329). Wikidata has no opening hours or ratings for these places."""

    coords = _claim(entity, "P625") or {}
    label = ((entity.get("labels") or {}).get("en") or {}).get("value")
    alt = [a.get("value") for a in ((entity.get("aliases") or {}).get("en") or []) if a.get("value")]
    return SourceRecord(
        source="wikidata", source_id=entity.get("id"), wikidata_id=entity.get("id"), name=label,
        lat=coords.get("latitude"), lon=coords.get("longitude"), fetched_at=fetched_at,
        website=normalise_url(_claim(entity, "P856")), phone=normalise_phone(_claim(entity, "P1329")),
        hints=[f"alias={a}" for a in alt[:5]], raw={"id": entity.get("id"), "labels": entity.get("labels"),
                                                     "claims": {p: (entity.get("claims") or {}).get(p)
                                                                for p in ("P625", "P856", "P1329")}},
    )


class Wikidata:
    def __init__(self, get: Optional[HttpGet] = None) -> None:
        self._get = get or _default_get
        self.calls = 0

    def record(self, wikidata_id: str, fetched_at: str) -> Optional[SourceRecord]:
        self.calls += 1
        data = self._get(WIKIDATA_ENTITY_URL.format(id=wikidata_id), wikidata_headers())
        entity = (data.get("entities") or {}).get(wikidata_id)
        return wikidata_record(entity, fetched_at) if entity else None
