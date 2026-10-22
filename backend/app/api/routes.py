"""HTTP routes: /api/plan, /api/replan, /api/simulate/rain, /api/pois, traces."""

from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, WebSocket, WebSocketDisconnect

from ..config import get_settings
from ..observability import get_trace_store, record_span
from ..schemas import (
    BreakOut,
    ChangeOut,
    DayOut,
    DayTotals,
    ItineraryOut,
    PlanRequest,
    PlanResponse,
    RouteOut,
    RoutingOut,
    StartOut,
    RecommendationOut,
    ReplanRequest,
    ReplanResponse,
    SimulateRainRequest,
    TraceIn,
    VisitOut,
)
from ..services.itinerary_store import ItineraryNotFound, StoredItinerary
from ..services.pipeline import AdapterError, parse_hhmm, parse_weather
from ..services.planner import (
    day_breaks,
    GroundingError,
    PlannerService,
    RecommendationRejected,
    ReplanError,
)
from ..services.poi_repository import POIDataError, load_region_pois, recommender_view
from ..services.weather import WeatherError, get_weather_provider, worst_condition

logger = logging.getLogger(__name__)

router = APIRouter()


def get_planner(request: Request) -> PlannerService:
    return request.app.state.planner


# ------------------------------------------------------------
# Serialisation
# ------------------------------------------------------------

def itinerary_out(stored: StoredItinerary, feasible: bool, violations: list[str], warnings: list[str]) -> ItineraryOut:
    itinerary = stored.itinerary
    start = itinerary.trip_request.start_date
    scores = {p.id: p.preference_score for p in stored.pois}
    days = []

    for day in sorted(itinerary.daily_routes):
        route = itinerary.daily_routes[day]
        visits = [
            VisitOut(
                poi_id=v.poi.id,
                name=v.poi.name,
                category=(v.poi.categories or [v.poi.poi_type.value])[0],
                lat=v.poi.location.latitude,
                lon=v.poi.location.longitude,
                arrival=v.arrival_time.strftime("%H:%M"),
                stay_minutes=int((v.departure_time - v.arrival_time).total_seconds() // 60),
                departure=v.departure_time.strftime("%H:%M"),
                travel_minutes=v.travel_time_from_previous,
                travel_km=round(v.travel_distance_from_previous, 2),
                waiting_minutes=v.waiting_time_minutes,
                entry_cost=v.poi.entry_cost,
                entry_cost_known=v.poi.id in stored.known_cost_ids,
                indoor=v.poi.indoor,
                outdoor=v.poi.outdoor,
                mandatory=v.poi.is_mandatory,
                locked=v.locked,
                status=v.status.value,
                recommendation_score=scores.get(v.poi.id, 0.0),
                reason=stored.reasons.get(v.poi.id, ""),
            )
            for v in route.visits
        ]
        days.append(
            DayOut(
                day=day,
                date=(start + timedelta(days=day - 1)).isoformat(),
                visits=visits,
                totals=DayTotals(
                    cost=route.total_cost,
                    distance_km=round(route.total_distance_km, 2),
                    travel_minutes=route.total_travel_time_minutes,
                    unknown_cost_visits=sum(1 for v in route.visits if v.poi.id not in stored.known_cost_ids),
                ),
                route=_route_out(stored.day_routes.get(day)),
                breaks=[BreakOut(**b) for b in day_breaks(itinerary.trip_request)],
            )
        )

    return ItineraryOut(
        itinerary_id=stored.itinerary_id,
        region=stored.region,
        version=itinerary.version,
        days=days,
        totals=DayTotals(
            cost=itinerary.total_cost,
            distance_km=round(itinerary.total_distance_km, 2),
            travel_minutes=itinerary.total_travel_time_minutes,
            unknown_cost_visits=sum(
                1 for r in itinerary.daily_routes.values() for v in r.visits if v.poi.id not in stored.known_cost_ids
            ),
        ),
        budget=stored.trip_budget,
        score=round(itinerary.score, 4),
        feasible=feasible,
        violations=violations,
        warnings=warnings,
        routing=RoutingOut(**stored.routing) if stored.routing else None,
        start=StartOut(poi_id=stored.start.id, lat=stored.start.lat, lon=stored.start.lon) if stored.start else None,
    )


def _route_out(day_route) -> Optional[RouteOut]:
    if day_route is None:
        return None

    return RouteOut(geometry=day_route.geometry, legs=day_route.legs, source=day_route.source)


def _http_error(e: Exception) -> HTTPException:
    if isinstance(e, ItineraryNotFound):
        return HTTPException(404, f"Itinerary {e.args[0]} not found.")

    if isinstance(e, POIDataError):
        return HTTPException(503, str(e))

    if isinstance(e, RecommendationRejected):
        return HTTPException(422, f"Recommendation rejected: {e}")

    if isinstance(e, (AdapterError, ReplanError)):
        return HTTPException(422, str(e))

    if isinstance(e, GroundingError):
        logger.error("Grounding check failed: %s", e)
        return HTTPException(500, f"Grounding check failed: {e}")

    if isinstance(e, RuntimeError):
        # LLM / upstream failure (e.g. Gemini unreachable, key missing).
        return HTTPException(502, str(e))

    if isinstance(e, ValueError):
        return HTTPException(422, str(e))

    logger.exception("Unexpected error", exc_info=e)
    return HTTPException(500, "Unexpected internal error.")


# ------------------------------------------------------------
# Routes
# ------------------------------------------------------------

@router.get("/api/health")
def api_health():
    settings = get_settings()

    return {
        "status": "ok",
        "recommender_mode": settings.recommender_mode,
        "weather_mode": settings.weather_mode,
    }


@router.get("/api/pois")
def list_pois(region: str = Query("munnar", pattern=r"^[a-z0-9_]+$")):
    settings = get_settings()

    try:
        pois = load_region_pois(region, settings.data_dir, settings.poi_data_file)
    except POIDataError as e:
        raise _http_error(e) from e

    return [
        {
            **recommender_view(p),
            "opening_windows": p.get("opening_windows"),
            "closed_weekdays": p.get("closed_weekdays", []),
            "override_source": p.get("override_source"),
            "entry_cost_known": p.get("entry_cost_known", False),
        }
        for p in pois
    ]


@router.get("/api/itineraries/{itinerary_id}", response_model=ItineraryOut)
def get_itinerary(itinerary_id: str, planner: PlannerService = Depends(get_planner)):
    try:
        stored = planner.repository.get(itinerary_id)
    except ItineraryNotFound as e:
        raise _http_error(e) from e

    return itinerary_out(stored, not stored.violations, stored.violations, stored.warnings)


@router.post("/api/plan", response_model=PlanResponse)
def plan(body: PlanRequest, planner: PlannerService = Depends(get_planner)):
    try:
        start = (body.start.lat, body.start.lon) if body.start else None
        outcome = planner.plan(body.preferences, body.region, start, include_lunch=body.include_lunch)
    except Exception as e:
        raise _http_error(e) from e

    return PlanResponse(
        trace_id=outcome.trace_id,
        recommender_mode=outcome.recommender_mode,
        cache_hit=outcome.cache_hit,
        candidates=outcome.candidates,
        shortlisted=outcome.shortlisted,
        rain_reserve=outcome.rain_reserve,
        recommended=[
            RecommendationOut(**r.model_dump()) for r in outcome.recommendations.recommended_places
        ],
        itinerary=itinerary_out(outcome.stored, outcome.feasible, outcome.violations, outcome.warnings),
    )


def _replan(planner: PlannerService, body: ReplanRequest) -> ReplanResponse:
    try:
        outcome = planner.replan(
            body.itinerary_id,
            body.disruption.model_dump(),
            body.day,
            body.consent,
            body.completed_poi_ids,
            body.locked_poi_ids,
        )
    except Exception as e:
        raise _http_error(e) from e

    return ReplanResponse(
        trace_id=outcome.trace_id,
        status=outcome.status,
        affected_poi_ids=outcome.affected_poi_ids,
        changes=[
            ChangeOut(action=c.action, day=c.day, poi_id=c.poi_id, name=c.name, from_=c.from_, to=c.to)
            for c in outcome.changes
        ],
        message=outcome.message,
        itinerary=itinerary_out(outcome.stored, outcome.feasible, outcome.violations, outcome.warnings),
    )


@router.post("/api/replan", response_model=ReplanResponse, response_model_by_alias=True)
def replan(body: ReplanRequest, planner: PlannerService = Depends(get_planner)):
    return _replan(planner, body)


@router.post("/api/simulate/rain", response_model=ReplanResponse, response_model_by_alias=True)
def simulate_rain(body: SimulateRainRequest, planner: PlannerService = Depends(get_planner)):
    """Demo shortcut: a rain disruption for one day and time window (clearly simulated)."""

    request = ReplanRequest(
        itinerary_id=body.itinerary_id,
        day=body.day,
        consent=body.consent,
        completed_poi_ids=body.completed_poi_ids,
        disruption={
            "type": "weather",
            "start": body.start,
            "end": body.end,
            "severity": body.severity,
            "weather": "heavy_rain" if body.severity == "high" else "rain",
        },
    )

    return _replan(planner, request)


@router.get("/api/weather")
def weather(
    lat: float = Query(..., ge=-90, le=90),
    lon: float = Query(..., ge=-180, le=180),
    day: date = Query(...),
    start: Optional[str] = Query(None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$"),
    end: Optional[str] = Query(None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$"),
):
    settings = get_settings()

    try:
        provider = get_weather_provider(settings.weather_mode, parse_weather(settings.mock_weather))
        hours = provider.hourly(lat, lon, day)
    except WeatherError as e:
        raise HTTPException(502, str(e)) from e
    except ValueError as e:
        raise HTTPException(422, str(e)) from e

    window_start = parse_hhmm(start) if start else None
    window_end = parse_hhmm(end) if end else None

    return {
        "provider": provider.name,
        "condition": worst_condition(hours, window_start, window_end).value,
        "hourly": [
            {"at": h.at.isoformat(), "condition": h.condition.value, "precipitation_mm": h.precipitation_mm}
            for h in hours
        ],
    }


# ------------------------------------------------------------
# Traces
# ------------------------------------------------------------

@router.post("/trace", status_code=202)
def post_trace(body: TraceIn):
    record_span(body.model_dump())
    return {"accepted": True}


@router.get("/api/traces")
def list_traces(trace_id: Optional[str] = None, limit: int = Query(200, ge=0, le=5000)):
    return get_trace_store().list(trace_id=trace_id, limit=limit)


@router.websocket("/ws/traces")
async def ws_traces(websocket: WebSocket):
    await websocket.accept()
    store = get_trace_store()
    queue = store.subscribe()

    try:
        while True:
            record = await queue.get()
            await websocket.send_json(record)
    except WebSocketDisconnect:
        logger.info("Trace WebSocket client disconnected.")
    finally:
        store.unsubscribe(queue)
