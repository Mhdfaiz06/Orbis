"""Places V3 API routes (M4): search, provisional import, and place insights."""

from __future__ import annotations

from typing import Optional

import httpx
from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from ..config import get_settings
from ..services.places_v3 import (
    PlaceImportUnavailableError,
    PlaceNotFoundError,
    PlaceQuotaExceededError,
    PlaceUpstreamError,
    PlacesV3Service,
)
from .routes import _error_body

router = APIRouter()


class PlaceImportIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    google_place_id: str = Field(..., min_length=1, max_length=256)
    region: str = Field(default="munnar", min_length=1, max_length=64)


def _service(request: Request) -> PlacesV3Service:
    svc = getattr(request.app.state, "places_v3", None)
    if svc is not None:
        return svc
    settings = get_settings()
    svc = PlacesV3Service(
        data_dir=settings.data_dir,
        fetched_store=getattr(request.app.state, "fetched_pois", None),
        signal_store=getattr(request.app.state, "signals", None),
        event_store=getattr(request.app.state, "events", None),
    )
    request.app.state.places_v3 = svc
    return svc


@router.get("/api/places/search")
def search_places(
    request: Request,
    q: str = Query("", description="Place name search query"),
    lat: Optional[float] = Query(None, description="Optional latitude for location bias"),
    lon: Optional[float] = Query(None, description="Optional longitude for location bias"),
):
    """Search places using Google Places (when configured) or local pg_trgm search."""
    try:
        return _service(request).search(q, lat=lat, lon=lon)
    except ValueError as exc:
        return _error_body(422, "validation", str(exc))
    except PlaceQuotaExceededError as exc:
        return _error_body(429, "rate_limited", str(exc), details=exc.details)
    except httpx.HTTPError as exc:
        return _error_body(502, "upstream_error", f"Google Places search failed: {exc}")


@router.post("/api/places/import")
def import_place(body: PlaceImportIn, request: Request):
    """Import one Google Place into fetched_pois with provisional confidence and dedup."""
    try:
        return _service(request).import_place(body.google_place_id, body.region)
    except ValueError as exc:
        return _error_body(422, "validation", str(exc))
    except PlaceImportUnavailableError as exc:
        return _error_body(503, "unavailable", str(exc))
    except PlaceQuotaExceededError as exc:
        return _error_body(429, "rate_limited", str(exc), details=exc.details)
    except PlaceUpstreamError as exc:
        return _error_body(502, "upstream_error", str(exc))
    except httpx.HTTPError as exc:
        return _error_body(502, "upstream_error", f"Google Places details failed: {exc}")


@router.get("/api/places/{poi_key}/insights")
def place_insights(poi_key: str, request: Request):
    """Return offline place signals, seasonal hazard/demand, and learned usage stats."""
    try:
        return _service(request).get_insights(poi_key)
    except PlaceNotFoundError:
        return _error_body(404, "not_found", f"Place '{poi_key}' not found.")
