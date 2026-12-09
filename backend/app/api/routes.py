"""HTTP routes: /api/plan, /api/replan, /api/simulate/rain, /api/pois, traces."""

from __future__ import annotations

import json
import logging
import os
from datetime import date, timedelta
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse

from recommender.nl_preferences import gemini_nl, parse_preferences

from ..config import REPO_ROOT, get_settings
from ..observability import get_trace_store, record_span
from ..schemas import (
    BreakOut,
    ChangeOut,
    DayOut,
    DayTotals,
    EditRequest,
    EditResponse,
    HeadOut,
    ItineraryOut,
    NlParseIn,
    NlParseOut,
    PlanRequest,
    PlanResponse,
    RouteOut,
    RoutingOut,
    StartOut,
    RecommendationOut,
    ReplanRequest,
    ReplanResponse,
    RestoreRequest,
    SimulateRainRequest,
    SuggestionsResponse,
    TraceIn,
    UndoRequest,
    VersionedItineraryResponse,
    VersionOut,
    VisitOut,
)
from ..services.editing import EditRequestError, EditService, NothingToUndo
from ..services.itinerary_store import ItineraryNotFound, StoredItinerary, VersionConflict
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


def get_editor(request: Request) -> EditService:
    return request.app.state.editor


# serialisation

def itinerary_out(
    stored: StoredItinerary,
    feasible: bool,
    violations: list[str],
    warnings: list[str],
    head_version: Optional[int] = None,
) -> ItineraryOut:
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
                added_by=v.added_by,
                notes=stored.notes.get(v.poi.id),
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
        version=stored.version,
        parent_version=stored.parent_version,
        head_version=head_version if head_version is not None else stored.version,
        trip_code=stored.trip_code,
        source=stored.source,
        summary=stored.summary or None,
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
        return HTTPException(502, str(e))

    if isinstance(e, ValueError):
        return HTTPException(422, str(e))

    logger.exception("Unexpected error", exc_info=e)
    return HTTPException(500, "Unexpected internal error.")


# routes

@router.get("/api/health")
def api_health(request: Request):
    settings = get_settings()
    store = getattr(request.app.state, "store", {"kind": "memory", "warning": None})

    return {
        "status": "ok",
        "recommender_mode": settings.recommender_mode,
        "weather_mode": settings.weather_mode,
        "itinerary_store": store["kind"],
        "itinerary_store_warning": store["warning"],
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
def get_itinerary(
    itinerary_id: str,
    version: Optional[int] = Query(None, ge=1),
    planner: PlannerService = Depends(get_planner),
):
    try:
        stored = planner.repository.get(itinerary_id, version)
        head = planner.repository.head(itinerary_id)
    except ItineraryNotFound as e:
        return _v1_error(e)

    return itinerary_out(stored, not stored.violations, stored.violations, stored.warnings, head)


# v1 editing and versions (V1_API_AND_DATA.md section 2)

def _error_body(status: int, code: str, message: str, details: Optional[dict] = None) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message, "details": details or {}}})


def _v1_error(e: Exception) -> JSONResponse:
    if isinstance(e, VersionConflict):
        return _error_body(
            409, "conflict", f"The itinerary changed: it is now at version {e.head_version}. Reload and try again.",
            {"head_version": e.head_version, "base_version": e.base_version},
        )

    if isinstance(e, ItineraryNotFound):
        return _error_body(404, "not_found", f"Itinerary {e.args[0]} not found.")

    if isinstance(e, (EditRequestError, NothingToUndo, ValueError)):
        return _error_body(422, "validation", str(e))

    if isinstance(e, GroundingError):
        logger.error("Grounding check failed: %s", e)
        return _error_body(500, "grounding", f"Grounding check failed: {e}")

    if isinstance(e, RuntimeError):
        return _error_body(502, "unavailable", str(e))

    logger.exception("Unexpected error", exc_info=e)
    return _error_body(500, "internal", "Unexpected internal error.")


@router.post("/api/itineraries/{itinerary_id}/edit", response_model=EditResponse, response_model_by_alias=True)
def edit_itinerary(itinerary_id: str, body: EditRequest, editor: EditService = Depends(get_editor)):
    op = body.model_dump(exclude={"base_version", "commit"}, exclude_none=True)

    try:
        result = editor.edit(itinerary_id, op, body.base_version, body.commit)
    except Exception as e:
        return _v1_error(e)

    stored = result.stored
    return EditResponse(
        status=result.status,
        version=stored.version,
        itinerary=itinerary_out(stored, not stored.violations, stored.violations, stored.warnings, result.head_version),
        changes=result.changes,
        delta=result.delta,
        violations=result.violations,
        warnings=result.warnings,
        suggestions=result.suggestions,
        trace_id=result.trace_id,
    )


@router.get("/api/itineraries/{itinerary_id}/suggestions", response_model=SuggestionsResponse)
def itinerary_suggestions(
    itinerary_id: str,
    day: int = Query(..., ge=1),
    index: int = Query(..., ge=0),
    limit: int = Query(5, ge=1, le=8),
    reason: Optional[str] = Query(None),
    editor: EditService = Depends(get_editor),
):
    try:
        suggestions, version, trace_id = editor.suggestions(itinerary_id, day, index, limit, reason or None)
    except Exception as e:
        return _v1_error(e)

    return SuggestionsResponse(version=version, suggestions=suggestions, trace_id=trace_id)


@router.get("/api/itineraries/{itinerary_id}/versions", response_model=list[VersionOut])
def itinerary_versions(itinerary_id: str, planner: PlannerService = Depends(get_planner)):
    try:
        return planner.repository.versions(itinerary_id)
    except Exception as e:
        return _v1_error(e)


@router.get("/api/itineraries/{itinerary_id}/head", response_model=HeadOut)
def itinerary_head(itinerary_id: str, planner: PlannerService = Depends(get_planner)):
    try:
        return planner.repository.head_info(itinerary_id)
    except Exception as e:
        return _v1_error(e)


def _versioned(result) -> VersionedItineraryResponse:
    stored = result.stored
    return VersionedItineraryResponse(
        version=stored.version,
        itinerary=itinerary_out(stored, not stored.violations, stored.violations, stored.warnings),
        trace_id=result.trace_id,
    )


@router.post("/api/itineraries/{itinerary_id}/restore", response_model=VersionedItineraryResponse)
def restore_itinerary(itinerary_id: str, body: RestoreRequest, editor: EditService = Depends(get_editor)):
    try:
        return _versioned(editor.restore(itinerary_id, body.version, body.base_version))
    except Exception as e:
        return _v1_error(e)


@router.post("/api/itineraries/{itinerary_id}/undo", response_model=VersionedItineraryResponse)
def undo_itinerary(itinerary_id: str, body: UndoRequest, editor: EditService = Depends(get_editor)):
    try:
        return _versioned(editor.undo(itinerary_id, body.base_version))
    except Exception as e:
        return _v1_error(e)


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


# v2 nl parse & evaluation results (API_V2.md section 7)

_NL_PREFERENCE_FIELDS = frozenset(
    {
        "destination",
        "start_date",
        "number_of_days",
        "budget",
        "currency",
        "daily_start_time",
        "daily_end_time",
        "travel_mode",
        "interests",
        "preferred_categories",
        "must_visit",
        "group_size",
        "accessibility_required",
        "weather_condition",
    }
)


def _results_file() -> Path:
    return REPO_ROOT / "evaluation" / "results.json"


@router.post("/api/nl/parse", response_model=NlParseOut)
def nl_parse(body: NlParseIn):
    """Parse plain-language travel text into Preferences fields without planning an itinerary."""
    text = body.text.strip()[:600]
    if not text:
        return _error_body(422, "validation", "Text must not be empty.")

    settings = get_settings()
    use_llm = settings.recommender_mode == "live" and bool((os.getenv("GEMINI_API_KEY") or "").strip())
    parsed = parse_preferences(text, date.today(), llm=gemini_nl if use_llm else None)
    preferences = {k: v for k, v in parsed.preferences.items() if k in _NL_PREFERENCE_FIELDS}

    return NlParseOut(
        preferences=preferences,
        missing=parsed.missing,
        assumptions=parsed.assumptions,
        source=parsed.source,
    )


@router.get("/api/results")
def get_results():
    """Return evaluation/results.json unchanged, or HTTP 404 when no results exist yet."""
    path = _results_file()
    if not path.is_file():
        return _error_body(404, "not_found", "No evaluation results yet.")

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        return _error_body(500, "internal", f"Could not read evaluation results: {e}")

    return JSONResponse(content=data)


# traces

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
