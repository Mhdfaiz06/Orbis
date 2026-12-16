"""GET /api/discover (M3): ranked, diversified place suggestions with grounded reasons and badges."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Query, Request

from ..services.discover import discover_places
from ..services.itinerary_store import ItineraryNotFound
from ..services.poi_repository import POIDataError
from .routes import _error_body

router = APIRouter()


@router.get("/api/discover")
def get_discover(
    request: Request,
    region: Optional[str] = Query(None),
    month: Optional[int] = Query(None, ge=1, le=12),
    interests: Optional[str] = Query(None),
    itinerary_id: Optional[str] = Query(None),
):
    planner = request.app.state.planner
    signal_store = getattr(request.app.state, "signals", None)
    event_store = getattr(request.app.state, "events", None)
    fetched_store = getattr(request.app.state, "fetched_pois", None)

    try:
        return discover_places(
            region=region,
            month=month,
            interests=interests,
            itinerary_id=itinerary_id,
            planner=planner,
            signal_store=signal_store,
            event_store=event_store,
            fetched_store=fetched_store,
        )
    except ItineraryNotFound:
        return _error_body(404, "not_found", f"Itinerary {itinerary_id} not found.")
    except POIDataError as exc:
        return _error_body(404, "not_found", str(exc))
    except ValueError as exc:
        return _error_body(422, "validation", str(exc))
