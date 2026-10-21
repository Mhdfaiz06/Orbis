from __future__ import annotations

"""
END-TO-END SCHEDULING ORCHESTRATOR
==================================

Master entry point for the Dynamic Smart Tourism Planner scheduling engine.

It connects:
    - Shared Data Models (models.py)
    - Travel Calculations & Matrix Generation (travel.py)
    - Constraint Validation (constraints.py)
    - Objective Scoring (scoring.py)
    - Phase 1: Construction & Greedy Insertion (initial_solution.py, insertion.py)
    - Phase 2: ALNS Adaptive Optimization (alns.py, destroy.py, repair.py)
    - Phase 3: Local Search Refinement (local_search.py)
    - Dynamic Adaptive Replanning (handling disruptions like weather, closures, delays)
"""

from contextlib import contextmanager
from copy import deepcopy
from dataclasses import replace
from datetime import timedelta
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
    validate_itinerary,
    validate_route,
)
from .scoring import (
    ScoringConfig,
    ScoringWeights,
    calculate_route_score,
)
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


# Optional observer: called with a stage name, returns a context
# manager that may yield a dict for a short output summary.
# The scheduler never depends on the observability layer.
StageHook = Callable[[str], ContextManager[Optional[dict]]]


@contextmanager
def _stage(hook: Optional[StageHook], name: str) -> Iterator[dict]:
    if hook is None:
        yield {}
        return

    with hook(name) as info:
        yield info if info is not None else {}


def _route_counts(itinerary: Itinerary) -> dict:
    return {
        str(day): len(route.visits)
        for day, route in itinerary.daily_routes.items()
    }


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
    """
    Generate an optimized, feasible multi-day travel itinerary.

    Pipeline:
        1. Travel Matrix Preparation:
           Ensure pairwise travel times/distances exist for all POIs.
        2. Phase 1 (Initial Route Construction):
           Distribute mandatory and high-priority POIs across trip days
           using score-based greedy insertion.
        3. Phase 2 (ALNS Optimization):
           Apply Adaptive Large Neighborhood Search (destroy & repair)
           to escape local minima and improve the global objective.
        4. Phase 3 (Local Search Refinement):
           Perform relocate, swap, and 2-opt neighborhood exploration
           for fine-tuning visit order without violating constraints.
        5. Itinerary Validation & Scoring:
           Verify hard constraints and calculate final scores.
    """
    poi_list = list(pois)

    # 1. Travel Matrix
    if travel_matrix is None:
        travel_matrix = build_travel_matrix(
            poi_list,
            travel_mode=request.travel_mode,
        )

    # 2. Phase 1: Initial Solution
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

    # 3. Phase 2: ALNS Optimization per Day
    # Unscheduled places are offered only to the day whose stops are nearest
    # (and within MAX_DETOUR_MINUTES), so day 1 cannot absorb every leftover
    # and the Phase 1 clusters hold.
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

                day_request = TripRequest(
                    destination=request.destination,
                    start_date=request.start_date + timedelta(days=day - 1),
                    number_of_days=1,
                    budget=request.budget,
                    currency=request.currency,
                    daily_start_time=request.daily_start_time,
                    daily_end_time=request.daily_end_time,
                    travel_mode=request.travel_mode,
                    interests=list(request.interests),
                    preferred_categories=list(request.preferred_categories),
                    must_visit=[v.poi.id for v in route.visits if v.poi.is_mandatory or v.poi.id in request.must_visit],
                    start_location_id=request.start_location_id,
                    lunch_start=request.lunch_start,
                    lunch_minutes=request.lunch_minutes,
                    end_location_id=request.end_location_id,
                    return_to_start=request.return_to_start,
                    group_size=request.group_size,
                    accessibility_required=request.accessibility_required,
                    weather_condition=request.weather_condition,
                )

                # Available candidate pool for this day (all POIs not scheduled on other days)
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

    # 4. Phase 3: Local Search Refinement per Day
    with _stage(stage_hook, "schedule.local_search") as info:
        if run_local_refinement:
            for day, route in list(itinerary.daily_routes.items()):
                if len(route.visits) < 2:
                    continue

                day_request = TripRequest(
                    destination=request.destination,
                    start_date=request.start_date + timedelta(days=day - 1),
                    number_of_days=1,
                    budget=request.budget,
                    currency=request.currency,
                    daily_start_time=request.daily_start_time,
                    daily_end_time=request.daily_end_time,
                    travel_mode=request.travel_mode,
                    interests=list(request.interests),
                    preferred_categories=list(request.preferred_categories),
                    must_visit=[v.poi.id for v in route.visits if v.poi.is_mandatory or v.poi.id in request.must_visit],
                    start_location_id=request.start_location_id,
                    lunch_start=request.lunch_start,
                    lunch_minutes=request.lunch_minutes,
                    end_location_id=request.end_location_id,
                    return_to_start=request.return_to_start,
                    group_size=request.group_size,
                    accessibility_required=request.accessibility_required,
                    weather_condition=request.weather_condition,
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
        info["visits_per_day"] = _route_counts(itinerary)

    # 5. Itinerary Totals & Validation
    itinerary.total_cost = sum(r.total_cost for r in itinerary.daily_routes.values())
    itinerary.total_distance_km = sum(r.total_distance_km for r in itinerary.daily_routes.values())
    itinerary.total_travel_time_minutes = sum(r.total_travel_time_minutes for r in itinerary.daily_routes.values())
    itinerary.score = sum(r.score for r in itinerary.daily_routes.values())

    feasible, violations = validate_itinerary(itinerary)

    return SchedulingResult(
        itinerary=itinerary,
        feasible=feasible,
        violations=violations,
        warnings=warnings,
        replanned=False,
        message="Itinerary scheduled successfully." if feasible else "Itinerary has constraint violations.",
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
    """
    Intelligently replan an itinerary when a real-world disruption occurs.

    Disruption examples:
        - Weather change: sudden rain requiring outdoor-to-indoor swaps.
        - Unforeseen closure or traffic delay.
        - User changes mind or group size / budget changes mid-trip.

    Behavior:
        - Completed visits and locked visits remain strictly protected.
        - Only the affected chunk or remaining unvisited portions are destroyed.
        - Rebuilt using ALNS / repair with updated weather and time bounds.
    """
    poi_list = list(pois)
    req = current_itinerary.trip_request

    # Update weather condition if changed
    if disruption.new_weather is not None and disruption.new_weather != WeatherCondition.UNKNOWN:
        req.weather_condition = disruption.new_weather

    if travel_matrix is None:
        travel_matrix = build_travel_matrix(poi_list, travel_mode=req.travel_mode)

    itinerary = deepcopy(current_itinerary)
    itinerary.version += 1

    route = itinerary.get_route(day_number)

    # Repair against the replanned day's own date, not the trip start.
    day_req = replace(
        req,
        start_date=req.start_date + timedelta(days=day_number - 1),
        number_of_days=1,
    )

    # Destroy affected chunk
    destroy_res = destroy_affected_chunk(
        route=route,
        disruption=disruption,
        request=day_req,
        config=destroy_config,
    )

    destroyed_route = destroy_res.route

    # Re-insert or replace candidates
    candidates = [p for p in poi_list if not destroyed_route.contains(p.id)]

    with _stage(stage_hook, "replan.alns") as info:
        # Use ALNS on the destroyed route for targeted repair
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

    # Recalculate totals
    itinerary.total_cost = sum(r.total_cost for r in itinerary.daily_routes.values())
    itinerary.total_distance_km = sum(r.total_distance_km for r in itinerary.daily_routes.values())
    itinerary.total_travel_time_minutes = sum(r.total_travel_time_minutes for r in itinerary.daily_routes.values())
    itinerary.score = sum(r.score for r in itinerary.daily_routes.values())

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
    "schedule_trip",
    "replan_trip",
]
