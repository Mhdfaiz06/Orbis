"""HTTP routes: /api/plan, /api/replan, /api/simulate/rain, /api/pois, traces."""

from __future__ import annotations

import json
import logging
import os
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from fastapi import Response

from .regions import _summary as region_summary, page_pois, page_view

MAX_POI_PAGE = 1000
from pydantic import BaseModel, Field

from recommender.group import fits

from recommender.nl_preferences import gemini_nl, parse_preferences

from ..config import REPO_ROOT, get_settings
from ..events.from_edits import events_for_edit
from ..live import LiveService, LiveSimConflictError
from ..observability import get_trace_store, record_span, span, trace
from ..scheduling.group_split import MAX_WANTED, ORIGIN, Subgroup, plan_split_and_meet
from ..scheduling.models import POIType, windows_on
from ..scheduling.travel import estimate_travel_time, haversine_distance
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
    RerouteOut,
    RerouteRequest,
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
from ..services import profile_plan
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


def get_live(request: Request) -> LiveService:
    return request.app.state.live


class PositionIn(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    ts: Optional[str] = None
    speed_kmh: Optional[float] = Field(default=None, ge=0)


class SplitIn(BaseModel):
    member_ids: list[str] = Field(default_factory=list)
    day: int = Field(default=1, ge=1)
    meet_minutes: int = Field(default=60, ge=15, le=240)
    meet_candidates: Optional[list[str]] = None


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
    reasons = profile_plan.visit_reasons(stored)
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
                popular_with_travellers=v.poi.id in stored.popular,
                added_by=v.added_by,
                notes=stored.notes.get(v.poi.id),
                place_data=((stored.selection or {}).get("place_data") or {}).get(v.poi.id),
                reasons=reasons.get(v.poi.id, []),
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
                windows=[{"start": a.strftime("%H:%M"), "end": b.strftime("%H:%M")}
                         for a, b in windows_on(itinerary.trip_request, start + timedelta(days=day - 1))],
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
        profile=(stored.selection or {}).get("profile"),
        mix=profile_plan.plan_mix(stored),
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
def list_pois(
    response: Response,
    region: str = Query("munnar", pattern=r"^[a-z0-9_]+$"),
    limit: int = Query(MAX_POI_PAGE, ge=1, le=MAX_POI_PAGE),
    offset: int = Query(0, ge=0),
    category: Optional[str] = Query(None, alias="class", pattern=r"^[a-z_]+$"),
    tag: Optional[str] = Query(None, pattern=r"^[a-z_]+$"),
    q: Optional[str] = Query(None, max_length=80),
):
    """A page of a region's places (spec 16 4.4): `class` (category), `tag` (interest key), `q` (name search).
    Still a JSON array for old clients; X-Total-Count says how many matched."""
    settings = get_settings()

    try:
        all_rows = load_region_pois(region, settings.data_dir, settings.poi_data_file)
    except POIDataError as e:
        raise _http_error(e) from e

    rows, total = page_pois(all_rows, limit=limit, offset=offset, category=category, tag=tag, q=q)
    response.headers["X-Total-Count"] = str(total)
    return page_view(rows)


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
def edit_itinerary(itinerary_id: str, body: EditRequest, request: Request, editor: EditService = Depends(get_editor),
                   x_install_id: Optional[str] = Header(None)):
    op = body.model_dump(exclude={"base_version", "commit"}, exclude_none=True)

    try:
        result = editor.edit(itinerary_id, op, body.base_version, body.commit)
    except Exception as e:
        return _v1_error(e)

    if result.status == "applied":
        _record_edit_events(request, itinerary_id, op, x_install_id)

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


def _record_edit_events(request: Request, itinerary_id: str, op: dict, install_id: Optional[str]) -> None:
    """Feed the learning job (learning/aggregate.py) from an applied edit. The edit has already been saved, so a store
    failure is logged, not returned: the traveller's change must not fail because statistics could not be written."""

    store = getattr(request.app.state, "events", None)
    runtime = getattr(request.app.state, "runtime", None)

    if store is None:
        return

    try:
        now = runtime.now() if runtime is not None else datetime.now()
        events = events_for_edit(op, itinerary_id, now, bool(runtime and runtime.is_sim), install_id)

        if events:
            store.add_events(events, [])
    except Exception:
        logger.exception("Could not record trip events for an edit of %s", itinerary_id)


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


@router.post("/api/reroute", response_model=RerouteOut)
def reroute(body: RerouteRequest, request: Request, planner: PlannerService = Depends(get_planner)):
    """Spec 5: a road route with turn-by-turn steps from the traveller's position to one stop of the trip (navigation
    start, off-route, an accepted proposal). Nothing in the plan changes; the app swaps the line on the map."""
    from ..services.routing import Point

    try:
        stored = planner.repository.get(body.itinerary_id)
    except Exception as e:
        return _v1_error(e)
    visit = next((v for r in stored.itinerary.daily_routes.values() for v in r.visits if v.poi.id == body.to_stop_id), None)
    if visit is None:
        return _error_body(404, "not_found", f"Stop {body.to_stop_id} is not part of this trip.")
    here = Point("__here__", body.from_.lat, body.from_.lon)
    there = Point(visit.poi.id, visit.poi.location.latitude, visit.poi.location.longitude)
    avoid = _active_closures(request)
    with trace():
        with span("routing.route", component="routing", input={"reroute": body.to_stop_id, "avoid": len(avoid)}) as s:
            leg = planner.router.leg_route(here, there, visit.poi.name, avoid=avoid or None)
            s.output = {"steps": len(leg["steps"]), "source": leg["source"], "no_alternative": leg.get("no_alternative", False)}
    return RerouteOut(to_stop_id=visit.poi.id, name=visit.poi.name, **leg)


def _active_closures(request: Request) -> list[dict]:
    """Simulation: the closure circles in force now (flood, landslide, road closed), for routing around them."""
    runtime = getattr(request.app.state, "runtime", None)
    if runtime is None or not runtime.is_sim:
        return []
    try:
        now = runtime.now()
        return [e for e in runtime.events().list() if e.get("closed")
                and datetime.fromisoformat(e["start"]) <= now < datetime.fromisoformat(e["end"])]
    except Exception:  # the simulator is away: route as usual
        logger.warning("Closures unavailable for rerouting", exc_info=True)
        return []


@router.post("/api/itineraries/{itinerary_id}/position")
def record_position(itinerary_id: str, body: PositionIn, live: LiveService = Depends(get_live)):
    try:
        return live.record_position(itinerary_id, body.lat, body.lon, ts=body.ts, speed_kmh=body.speed_kmh)
    except LiveSimConflictError as e:
        return _error_body(409, "conflict", str(e))
    except Exception as e:
        return _v1_error(e)


@router.get("/api/itineraries/{itinerary_id}/live")
def get_live_state(itinerary_id: str, live: LiveService = Depends(get_live)):
    from ..runtime.sim import SimUnavailable

    try:
        return live.get_live_state(itinerary_id)
    except SimUnavailable as e:  # sim mode with the simulator down: its clock cannot be read
        return _error_body(503, "unavailable", str(e))
    except Exception as e:
        return _v1_error(e)


def _split_poi_view(poi, raw_by_id: dict[str, dict]) -> dict:
    row = raw_by_id.get(poi.id)
    if row is not None:
        return row
    return {
        "poi_id": poi.id,
        "name": poi.name,
        "category": (poi.categories or [poi.poi_type.value])[0],
        "description": poi.description or "",
    }


def _split_travel_fn(stored: StoredItinerary, pois_by_id: dict):
    request = stored.itinerary.trip_request
    matrix = stored.travel_matrix

    def _coords(pid: str) -> Optional[tuple[float, float]]:
        if pid == ORIGIN and stored.start is not None:
            return (stored.start.lat, stored.start.lon)
        poi = pois_by_id.get(pid)
        return (poi.location.latitude, poi.location.longitude) if poi is not None else None

    def travel_minutes(a: str, b: str) -> int:
        if a == b:
            return 0
        info = matrix.get((a, b))
        if info is not None:
            return int(info["travel_time_minutes"] if isinstance(info, dict) else info.travel_time_minutes)
        ca, cb = _coords(a), _coords(b)
        if ca is None or cb is None:
            return 15
        km = haversine_distance(ca[0], ca[1], cb[0], cb[1]) * 1.4
        return int(estimate_travel_time(km, request.travel_mode))

    return travel_minutes


@router.post("/api/itineraries/{itinerary_id}/split")
def split_itinerary(
    itinerary_id: str,
    body: SplitIn,
    request: Request,
    planner: PlannerService = Depends(get_planner),
):
    member_ids = list(dict.fromkeys(body.member_ids))
    if len(member_ids) < 2:
        return _error_body(422, "validation", "Pick at least two group members to split the day.")

    try:
        stored = planner.repository.get(itinerary_id)
    except ItineraryNotFound as e:
        return _v1_error(e)

    if body.day not in stored.itinerary.daily_routes:
        return _error_body(422, "validation", f"Day {body.day} is not part of this trip.")

    if not stored.trip_code:
        return _error_body(422, "validation", "This itinerary does not belong to a group trip.")

    groups = getattr(request.app.state, "groups", None)
    if groups is None:
        return _error_body(503, "unavailable", "Group trips service is unavailable.")

    trip_members = {m["member_id"]: m for m in groups.store.members(stored.trip_code)}
    missing = [mid for mid in member_ids if mid not in trip_members]
    if missing:
        return _error_body(404, "not_found", f"Member {missing[0]} is not in this trip.")

    selected = [trip_members[mid] for mid in member_ids]
    day_route = stored.itinerary.daily_routes[body.day]

    pois_by_id = {p.id: p for p in stored.pois}
    for cand in stored.candidates:
        pois_by_id.setdefault(cand.id, cand)
    for visit in day_route.visits:
        pois_by_id.setdefault(visit.poi.id, visit.poi)

    try:
        raw_by_id = {r["poi_id"]: r for r in planner._load_pois(stored.region)}
    except Exception:
        raw_by_id = {}

    day_poi_ids = [v.poi.id for v in day_route.visits]
    ordered_pool = day_poi_ids + [pid for pid in pois_by_id if pid not in day_poi_ids]

    if body.meet_candidates:
        meet_candidates = [pid for pid in body.meet_candidates if pid in pois_by_id]
    else:
        food_stops = [
            pid for pid in ordered_pool
            if pois_by_id[pid].poi_type in (POIType.RESTAURANT, POIType.CAFE)
            or any(c in ("restaurant", "cafe", "food") for c in pois_by_id[pid].categories)
        ]
        late_day = list(reversed(day_poi_ids))
        meet_candidates = list(dict.fromkeys(food_stops + late_day + ordered_pool))[:10]

    trip_req = stored.itinerary.trip_request
    day_date = trip_req.start_date + timedelta(days=body.day - 1)
    day_start = datetime.combine(day_date, trip_req.daily_start_time)
    day_end = datetime.combine(day_date, trip_req.daily_end_time)
    day_hours = (day_end - day_start).total_seconds() / 3600.0
    per_subgroup_cap = min(MAX_WANTED, 2 if day_hours < 8 else 3)

    subgroups: list[Subgroup] = []
    primary_meet = meet_candidates[0] if meet_candidates else None
    for idx, member in enumerate(selected):
        prefs = member["preferences"]
        avoid = set(prefs.get("avoid") or [])
        must = [pid for pid in (prefs.get("must_visit") or []) if pid in pois_by_id and pid not in avoid]
        fitting = [
            pid for pid in ordered_pool
            if pid not in avoid and pid not in must and fits(_split_poi_view(pois_by_id[pid], raw_by_id), prefs)
        ]
        if primary_meet and len(fitting) > 1:
            fitting = [pid for pid in fitting if pid != primary_meet] + [primary_meet]
        wanted = list(dict.fromkeys(must + fitting))[:per_subgroup_cap]
        if not wanted:
            fallback = [pid for pid in day_poi_ids if pid not in avoid and pid != primary_meet] or [
                pid for pid in day_poi_ids if pid not in avoid
            ]
            wanted = fallback[idx::len(selected)][:per_subgroup_cap] or fallback[:per_subgroup_cap]
        subgroups.append(Subgroup(id=member["member_id"], members=[member["member_id"]], wanted_poi_ids=wanted))

    travel_fn = _split_travel_fn(stored, pois_by_id)

    plan_res = plan_split_and_meet(
        day_start=day_start,
        day_end=day_end,
        subgroups=subgroups,
        meet_candidates=meet_candidates,
        meet_minutes=body.meet_minutes,
        pois=pois_by_id,
        travel_minutes=travel_fn,
    )

    meet_poi = pois_by_id.get(plan_res.meet_poi_id) if plan_res.meet_poi_id else None
    return {
        "itinerary_id": stored.itinerary_id,
        "version": stored.version,
        "day": body.day,
        "feasible": plan_res.feasible,
        "meet_poi_id": plan_res.meet_poi_id,
        "meet_poi_name": meet_poi.name if meet_poi else None,
        "meet_start": plan_res.meet_start.replace(microsecond=0).isoformat() if plan_res.meet_start else None,
        "meet_end": plan_res.meet_end.replace(microsecond=0).isoformat() if plan_res.meet_end else None,
        "meeting_stop": (
            {
                "poi_id": meet_poi.id,
                "name": meet_poi.name,
                "start": plan_res.meet_start.strftime("%H:%M"),
                "end": plan_res.meet_end.strftime("%H:%M"),
                "lat": meet_poi.location.latitude,
                "lon": meet_poi.location.longitude,
            }
            if meet_poi is not None and plan_res.meet_start is not None and plan_res.meet_end is not None
            else None
        ),
        "sub_itineraries": [
            {
                "member_id": m["member_id"],
                "display_name": m["display_name"],
                "waiting_minutes": plan_res.waiting_minutes.get(m["member_id"], 0),
                "visits": [
                    {
                        "poi_id": sv.poi_id,
                        "name": pois_by_id[sv.poi_id].name,
                        "arrival": sv.arrival.strftime("%H:%M"),
                        "departure": sv.departure.strftime("%H:%M"),
                        "travel_minutes": sv.travel_minutes,
                        "lat": pois_by_id[sv.poi_id].location.latitude,
                        "lon": pois_by_id[sv.poi_id].location.longitude,
                    }
                    for sv in plan_res.by_subgroup.get(m["member_id"], [])
                ],
            }
            for m in selected
        ],
        "violations": list(plan_res.violations),
    }


@router.post("/api/plan", response_model=PlanResponse)
def plan(body: PlanRequest, request: Request, planner: PlannerService = Depends(get_planner)):
    try:
        start = (body.start.lat, body.start.lon) if body.start else None
        if start is None and body.region != "munnar":  # the default start is Munnar town; elsewhere the region centre
            centre = region_summary(body.region, get_settings().data_dir)["center"]
            start = tuple(centre) if centre else None
        profile = profile_plan.to_profile(body.profile, body.preferences) if body.profile is not None else None
        outcome = planner.plan(body.preferences, body.region, start, include_lunch=body.include_lunch,
                               profile=profile)
    except Exception as e:
        raise _http_error(e) from e
    places = getattr(request.app.state, "places", None)
    if places is not None:  # spec 11 plan commit: look up the plan's stops only, in the background
        _plan_commit_lookups(places, planner, outcome.stored)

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
        unmet_must_visit=outcome.unmet_must_visit,
    )


def _plan_commit_lookups(places, planner: PlannerService, stored) -> None:
    """The plan's stops only. Stops of a day that is today also get today's hours in the same call, so pressing
    Start (day of travel) finds them fresh and makes no second call."""
    itinerary = stored.itinerary
    today = planner.clock().date()
    today_day = (today - itinerary.trip_request.start_date).days + 1
    for day, route in itinerary.daily_routes.items():
        places.prefetch([v.poi.id for v in route.visits], "plan_commit", today=day == today_day)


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
        from ..runtime.mode import get_runtime
        from ..runtime.sim import SimUnavailable

        mode = "sim" if get_runtime().is_sim else settings.weather_mode
        provider = get_weather_provider(mode, parse_weather(settings.mock_weather))
        hours = provider.hourly(lat, lon, day)
    except SimUnavailable as e:
        return _error_body(503, "unavailable", str(e))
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
            {"at": h.at.isoformat(), "condition": h.condition.value, "precipitation_mm": h.precipitation_mm,
             "temp_c": h.temperature_c}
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
