from __future__ import annotations
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Callable, ContextManager, Iterator, Optional, Sequence

from .models import (
    Disruption,
    Itinerary,
    POI,
    Route,
    SchedulingResult,
    TripRequest,
    WeatherCondition,
)
from .travel import (
    TravelMatrix,
    build_travel_matrix,
)
from .constraints import (
    check_visit_time_feasibility,
    validate_itinerary,
    validate_route,
)
from .scoring import (
    ScoringConfig,
    ScoringWeights,
    calculate_route_score,
    long_leg_minutes,
    travel_share,
    travel_share_excess,
)
from .phase1.insertion import find_best_insertion
from .reorder import reorder_exact
from .timeline import is_anchor
from .phase1.clustering import MAX_DETOUR_MINUTES, nearest_day
from .phase1.initial_solution import (
    build_initial_itinerary,
)
from .phase2.alns import (
    ALNSConfig,
    run_alns,
)
from .phase2.destroy import (
    DestroyConfig,
    destroy_affected_chunk,
)
from .phase2.repair import (
    RepairConfig,
    apply_repair,
)
from .phase2.local_search import (
    LocalSearchConfig,
    local_search,
)


StageHook = Callable[[str], ContextManager[Optional[dict]]]


@contextmanager
def _stage(hook: Optional[StageHook], name: str) -> Iterator[dict]:
    if hook is None:
        yield {}
        return

    with hook(name) as info:
        yield info if info is not None else {}


def _recalculate(itinerary: Itinerary) -> None:
    itinerary.total_cost = sum(r.total_cost for r in itinerary.daily_routes.values())
    itinerary.total_distance_km = sum(r.total_distance_km for r in itinerary.daily_routes.values())
    itinerary.total_travel_time_minutes = sum(r.total_travel_time_minutes for r in itinerary.daily_routes.values())
    itinerary.score = sum(r.score for r in itinerary.daily_routes.values())


def _route_counts(itinerary: Itinerary) -> dict:
    return {
        str(day): len(route.visits)
        for day, route in itinerary.daily_routes.items()
    }


def _unmet_reason(poi: POI, request: TripRequest) -> str:
    trip_dates = [request.start_date + timedelta(days=i) for i in range(max(1, request.number_of_days))]
    if all(not poi.is_open_on(d) for d in trip_dates):
        return "closed on all days of the trip"
    if poi.opening_windows:
        open_fits = any(
            check_visit_time_feasibility(
                datetime.combine(d, request.daily_start_time),
                poi,
                replace(request, start_date=d, number_of_days=1),
            )[0]
            for d in trip_dates
            if poi.is_open_on(d)
        )
        if not open_fits:
            return "outside opening hours on all open days of the trip"
    return "could not be scheduled on any day of the trip"


def _day_request(request: TripRequest, day: int, route: Route) -> TripRequest:
    return replace(
        request,
        start_date=request.start_date + timedelta(days=day - 1),
        number_of_days=1,
        interests=list(request.interests),
        preferred_categories=list(request.preferred_categories),
        must_visit=[v.poi.id for v in route.visits if v.poi.is_mandatory or v.poi.id in request.must_visit],
        weather_windows=list(request.weather_windows),
    )


def _quality_penalty(route: Route, weights: ScoringWeights, config: ScoringConfig) -> float:
    return (
        weights.long_leg * long_leg_minutes(route, config.max_leg_minutes) / config.travel_time_scale
        + weights.travel_share * travel_share_excess(route, config.travel_share_cap)
    )


def _feasible(route: Route, request: TripRequest) -> bool:
    return validate_route(route, request)[0]


def improve_route_quality(
    route: Route,
    request: TripRequest,
    travel_matrix: TravelMatrix,
    pool: Sequence[POI],
    weights: Optional[ScoringWeights] = None,
    scoring_config: Optional[ScoringConfig] = None,
) -> tuple[Route, list[str]]:
    """Exact reorder, then (if a leg is still too long or the day drives too much) swap or drop one
    movable stop when that lowers the penalty. Returns the route and warnings for what is left."""

    weights = weights or ScoringWeights()
    config = scoring_config or ScoringConfig()
    warnings: list[str] = []

    if not route.visits:
        return route, warnings

    reordered = reorder_exact(route, request, travel_matrix, anchors=set())

    if _feasible(reordered, request):
        route = reordered

    penalty = _quality_penalty(route, weights, config)

    if penalty > 0:
        route = _repair_quality(route, request, travel_matrix, pool, weights, config, penalty)

    for visit in route.visits:
        if visit.travel_time_from_previous > config.max_leg_minutes:
            warnings.append(
                f"The drive to {visit.poi.name} is {visit.travel_time_from_previous} min "
                f"(over {config.max_leg_minutes:g}); no closer option fits."
            )

    share = travel_share(route)

    if share > config.travel_share_cap:
        warnings.append(
            f"Driving is {share:.0%} of the day (cap {config.travel_share_cap:.0%}); no better order or swap fits."
        )

    route.score = calculate_route_score(route, weights=weights, config=config)

    return route, warnings


def _repair_quality(
    route: Route,
    request: TripRequest,
    travel_matrix: TravelMatrix,
    pool: Sequence[POI],
    weights: ScoringWeights,
    config: ScoringConfig,
    penalty: float,
) -> Route:
    """Replace (or, failing that, drop) the one movable stop whose removal lowers the penalty most."""

    in_route = set(route.poi_ids())
    best: Optional[tuple[float, int, Route]] = None

    for visit in route.visits:
        if is_anchor(visit) or visit.poi.is_mandatory or visit.poi.id in request.must_visit:
            continue

        rest = [v for v in route.visits if v.poi.id != visit.poi.id]
        shorter = reorder_exact(Route(visits=rest), request, travel_matrix, anchors=set())

        if len(shorter.visits) != len(rest) or not _feasible(shorter, request):
            continue

        option = shorter

        for candidate in pool:
            if candidate.id in in_route or candidate.id == visit.poi.id:
                continue

            filled, _, _ = find_best_insertion(shorter, candidate, request, travel_matrix, weights=weights, config=config)

            if filled is None or not _feasible(filled, request):
                continue

            filled = reorder_exact(filled, request, travel_matrix, anchors=set())
            filled_penalty = _quality_penalty(filled, weights, config)

            if filled_penalty < penalty and (
                len(option.visits) < len(filled.visits) or filled_penalty < _quality_penalty(option, weights, config)
            ):
                option = filled

        option_penalty = _quality_penalty(option, weights, config)

        if option_penalty < penalty:
            key = (option_penalty, -len(option.visits))

            if best is None or key < (best[0], -best[1]):
                best = (option_penalty, len(option.visits), option)

    return best[2] if best is not None else route


def schedule_trip(
    pois: Sequence[POI],
    request: TripRequest,
    travel_matrix: Optional[TravelMatrix] = None,
    weights: Optional[ScoringWeights] = None,
    scoring_config: Optional[ScoringConfig] = None,
    alns_config: Optional[ALNSConfig] = None,
    local_search_config: Optional[LocalSearchConfig] = None,
    run_optimization: bool = True,
    run_local_refinement: bool = True,
    stage_hook: Optional[StageHook] = None,
) -> SchedulingResult:
    poi_list = list(pois)

    if travel_matrix is None:
        travel_matrix = build_travel_matrix(
            poi_list,
            travel_mode=request.travel_mode,
        )

    with _stage(stage_hook, "schedule.phase1") as info:
        itinerary = build_initial_itinerary(
            pois=poi_list,
            request=request,
            travel_matrix=travel_matrix,
            weights=weights,
            config=scoring_config,
        )
        info["visits_per_day"] = _route_counts(itinerary)

    warnings: list[str] = []

    scheduled = {v.poi.id for r in itinerary.daily_routes.values() for v in r.visits}
    home_day = {
        p.id: nearest_day(p, itinerary.daily_routes, travel_matrix, MAX_DETOUR_MINUTES)
        for p in poi_list
        if p.id not in scheduled
    }

    with _stage(stage_hook, "schedule.alns") as info:
        if run_optimization:
            for day, route in list(itinerary.daily_routes.items()):
                if not route.visits:
                    continue

                day_request = replace(
                    request,
                    start_date=request.start_date + timedelta(days=day - 1),
                    number_of_days=1,
                    interests=list(request.interests),
                    preferred_categories=list(request.preferred_categories),
                    must_visit=[v.poi.id for v in route.visits if v.poi.is_mandatory or v.poi.id in request.must_visit],
                    weather_windows=list(request.weather_windows),
                )

                other_days_poi_ids = {
                    visit.poi.id
                    for d, r in itinerary.daily_routes.items()
                    if d != day
                    for visit in r.visits
                }
                day_candidates = [
                    p for p in poi_list
                    if p.id not in other_days_poi_ids and home_day.get(p.id) in (day, None)
                ]

                alns_res = run_alns(
                    route=route,
                    candidates=day_candidates,
                    request=day_request,
                    travel_matrix=travel_matrix,
                    weights=weights,
                    scoring_config=scoring_config,
                    config=alns_config,
                )

                if alns_res.feasible:
                    itinerary.daily_routes[day] = alns_res.best_route
                else:
                    warnings.append(f"Day {day} ALNS yielded an infeasible route; retaining Phase 1 solution.")
        info["visits_per_day"] = _route_counts(itinerary)

    with _stage(stage_hook, "schedule.local_search") as info:
        if run_local_refinement:
            for day, route in list(itinerary.daily_routes.items()):
                if len(route.visits) < 2:
                    continue

                day_request = replace(
                    request,
                    start_date=request.start_date + timedelta(days=day - 1),
                    number_of_days=1,
                    interests=list(request.interests),
                    preferred_categories=list(request.preferred_categories),
                    must_visit=[v.poi.id for v in route.visits if v.poi.is_mandatory or v.poi.id in request.must_visit],
                    weather_windows=list(request.weather_windows),
                )

                ls_res = local_search(
                    route=route,
                    request=day_request,
                    travel_matrix=travel_matrix,
                    weights=weights,
                    scoring_config=scoring_config,
                    config=local_search_config,
                )

                if ls_res.feasible:
                    itinerary.daily_routes[day] = ls_res.best_route

        # Route quality: exact reorder (Held-Karp up to 9 movable stops), long-leg and driving-share repair.
        scheduled_now = {v.poi.id for r in itinerary.daily_routes.values() for v in r.visits}
        saved: dict[str, int] = {}

        for day, route in list(itinerary.daily_routes.items()):
            if not route.visits:
                continue

            pool = [p for p in poi_list if p.id not in scheduled_now and home_day.get(p.id) in (day, None)]
            drive_before = route.total_travel_time_minutes
            improved, day_warnings = improve_route_quality(
                route, _day_request(request, day, route), travel_matrix, pool, weights, scoring_config
            )
            itinerary.daily_routes[day] = improved
            scheduled_now = {v.poi.id for r in itinerary.daily_routes.values() for v in r.visits}
            warnings.extend(f"Day {day}: {w}" for w in day_warnings)
            saved[str(day)] = drive_before - improved.total_travel_time_minutes

        info["quality_saved_minutes"] = saved
        info["visits_per_day"] = _route_counts(itinerary)

    itinerary.total_cost = sum(r.total_cost for r in itinerary.daily_routes.values())
    itinerary.total_distance_km = sum(r.total_distance_km for r in itinerary.daily_routes.values())
    itinerary.total_travel_time_minutes = sum(r.total_travel_time_minutes for r in itinerary.daily_routes.values())
    itinerary.score = sum(r.score for r in itinerary.daily_routes.values())

    feasible, violations = validate_itinerary(itinerary)

    scheduled_all = {v.poi.id for r in itinerary.daily_routes.values() for v in r.visits}
    unmet_must_visit = [
        {"poi_id": poi.id, "reason": _unmet_reason(poi, request)}
        for poi in poi_list
        if (poi.is_mandatory or poi.id in request.must_visit) and poi.id not in scheduled_all
    ]

    return SchedulingResult(
        itinerary=itinerary,
        feasible=feasible,
        violations=violations,
        warnings=warnings,
        replanned=False,
        message="Itinerary scheduled successfully." if feasible else "Itinerary has constraint violations.",
        unmet_must_visit=unmet_must_visit,
    )


def replan_trip(
    current_itinerary: Itinerary,
    disruption: Disruption,
    pois: Sequence[POI],
    travel_matrix: Optional[TravelMatrix] = None,
    day_number: int = 1,
    weights: Optional[ScoringWeights] = None,
    scoring_config: Optional[ScoringConfig] = None,
    alns_config: Optional[ALNSConfig] = None,
    destroy_config: Optional[DestroyConfig] = None,
    stage_hook: Optional[StageHook] = None,
) -> SchedulingResult:
    poi_list = list(pois)
    req = current_itinerary.trip_request

    # A new weather condition applies to the copy only; the caller's request is not mutated (KNOWN_ISSUES #21).
    if disruption.new_weather is not None and disruption.new_weather != WeatherCondition.UNKNOWN:
        req = replace(req, weather_condition=disruption.new_weather)

    if travel_matrix is None:
        travel_matrix = build_travel_matrix(poi_list, travel_mode=req.travel_mode)

    itinerary = deepcopy(current_itinerary)
    itinerary.trip_request = replace(itinerary.trip_request, weather_condition=req.weather_condition)
    itinerary.version += 1

    route = itinerary.get_route(day_number)

    day_req = replace(
        req,
        start_date=req.start_date + timedelta(days=day_number - 1),
        number_of_days=1,
    )

    if disruption.delay_minutes:
        from .edit_ops import shift_for_delay

        since = disruption.current_time or (route.visits[0].arrival_time if route.visits else None)
        shifted = shift_for_delay(route, day_req, travel_matrix, disruption.delay_minutes, since)
        itinerary.daily_routes[day_number] = shifted.route
        _recalculate(itinerary)
        feasible, violations = validate_itinerary(itinerary)

        return SchedulingResult(
            itinerary=itinerary,
            feasible=feasible,
            violations=violations,
            warnings=shifted.warnings,
            replanned=True,
            message=f"Shifted day {day_number} by {disruption.delay_minutes} min.",
        )

    # destroy affected chunk
    destroy_res = destroy_affected_chunk(
        route=route,
        disruption=disruption,
        request=day_req,
        config=destroy_config,
    )

    destroyed_route = destroy_res.route

    # re-insert or replace candidates
    candidates = [p for p in poi_list if not destroyed_route.contains(p.id)]

    with _stage(stage_hook, "replan.alns") as info:
        alns_res = run_alns(
            route=destroyed_route,
            candidates=candidates,
            request=day_req,
            travel_matrix=travel_matrix,
            weights=weights,
            scoring_config=scoring_config,
            config=alns_config,
            previous_route=route,
        )

        if alns_res.feasible:
            itinerary.daily_routes[day_number] = alns_res.best_route
        else:
            itinerary.daily_routes[day_number] = destroyed_route
        info["removed_poi_ids"] = list(destroy_res.removed_poi_ids)
        info["visits"] = len(itinerary.daily_routes[day_number].visits)

    _recalculate(itinerary)

    feasible, violations = validate_itinerary(itinerary)

    return SchedulingResult(
        itinerary=itinerary,
        feasible=feasible,
        violations=violations,
        warnings=[],
        replanned=True,
        message=f"Itinerary replanned successfully in response to: {disruption.reason}.",
    )


__all__ = [
    "improve_route_quality",
    "schedule_trip",
    "replan_trip",
]
