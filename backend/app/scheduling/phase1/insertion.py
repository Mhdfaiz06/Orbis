from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta
from typing import Optional

from ..models import (
    POI,
    Route,
    TripRequest,
    Visit,
    VisitStatus,
)
from ..constraints import after_lunch, check_candidate
from ..scoring import (
    ScoringConfig,
    ScoringWeights,
    calculate_route_score,
    calculate_insertion_score,
)
from ..travel import (
    TravelMatrix,
    get_travel_info,
    start_leg,
)


# ============================================================
# ROUTE REBUILDING
# ============================================================

def rebuild_route(
    visits: list[Visit],
    request: TripRequest,
    travel_matrix: TravelMatrix,
) -> Optional[Route]:
    """
    Rebuild a route from an ordered list of POIs.

    Every visit is recalculated because changing the order can
    change:

        - travel time
        - arrival time
        - waiting time
        - departure time
        - opening-window feasibility

    Returns None if the sequence cannot be scheduled.
    """

    route = Route()

    current_time = datetime.combine(
        request.start_date,
        request.daily_start_time,
    )

    previous_poi_id: Optional[str] = None

    for old_visit in visits:

        poi = old_visit.poi

        # ----------------------------------------------------
        # Travel from previous POI
        # ----------------------------------------------------

        travel_time = 0
        travel_distance = 0.0

        if previous_poi_id is None:
            # First stop: travel from the start location when the matrix has it.
            travel_time, travel_distance = start_leg(request, poi.id, travel_matrix)
            current_time = after_lunch(current_time, travel_time, poi.visit_duration_minutes, request)

        else:

            travel_info = get_travel_info(
                travel_matrix,
                previous_poi_id,
                poi.id,
            )

            if isinstance(travel_info, dict):
                travel_time = travel_info["travel_time_minutes"]
                travel_distance = travel_info["distance_km"]
            else:
                travel_time = travel_info.travel_time_minutes
                travel_distance = travel_info.distance_km

            current_time = after_lunch(current_time, travel_time, poi.visit_duration_minutes, request)

        # ----------------------------------------------------
        # Find feasible arrival time
        # ----------------------------------------------------

        feasible, proposed_visit, reason = check_candidate(
            route,
            poi,
            request,
            travel_matrix,
        )

        # The check_candidate function calculates from the
        # current route's last visit. For rebuilding, we need
        # to explicitly construct the timing here.
        #
        # Therefore opening-window handling is performed below.

        if not poi.is_open_on(current_time.date()):
            return None

        arrival_time = current_time

        # ----------------------------------------------------
        # Opening windows
        # ----------------------------------------------------

        if poi.opening_windows:

            window_found = False

            for window in poi.opening_windows:

                window_start = datetime.combine(
                    current_time.date(),
                    window.start,
                )

                window_end = datetime.combine(
                    current_time.date(),
                    window.end,
                )

                candidate_arrival = max(arrival_time, window_start)
                # Waiting for the window may push the visit into lunch.
                candidate_arrival = after_lunch(candidate_arrival, 0, poi.visit_duration_minutes, request)
                candidate_departure = candidate_arrival + timedelta(
                    minutes=poi.visit_duration_minutes
                )

                if candidate_arrival <= window_end and candidate_departure <= window_end:
                    arrival_time = candidate_arrival
                    departure_time = candidate_departure
                    window_found = True
                    break

            if not window_found:
                return None
        else:
            departure_time = (
                arrival_time
                + timedelta(
                    minutes=poi.visit_duration_minutes
                )
            )

        # Make sure the visit finishes before daily end.
        daily_end = datetime.combine(
            current_time.date(),
            request.daily_end_time,
        )

        if departure_time > daily_end:
            return None

        # ----------------------------------------------------
        # Create visit
        # ----------------------------------------------------

        waiting_time = max(
            0,
            int(
                (
                    arrival_time - current_time
                ).total_seconds() / 60
            ),
        )

        visit = Visit(
            poi=poi,
            arrival_time=arrival_time,
            departure_time=departure_time,
            travel_time_from_previous=travel_time,
            travel_distance_from_previous=travel_distance,
            waiting_time_minutes=waiting_time,
            status=getattr(old_visit, "status", VisitStatus.PLANNED),
            locked=bool(getattr(old_visit, "locked", False) or poi.is_locked),
        )

        route.add_visit(visit)

        current_time = departure_time
        previous_poi_id = poi.id

    # --------------------------------------------------------
    # Update route totals
    # --------------------------------------------------------

    update_route_totals(route)

    return route


# ============================================================
# ROUTE TOTALS
# ============================================================

def update_route_totals(route: Route) -> None:
    """
    Recalculate cached route totals.
    """

    route.total_cost = sum(
        visit.poi.entry_cost
        for visit in route.visits
    )

    route.total_distance_km = sum(
        visit.travel_distance_from_previous
        for visit in route.visits
    )

    route.total_travel_time_minutes = sum(
        visit.travel_time_from_previous
        for visit in route.visits
    )

    route.total_waiting_time_minutes = sum(
        visit.waiting_time_minutes
        for visit in route.visits
    )


# ============================================================
# INSERTION POSITIONS
# ============================================================

def generate_insertion_positions(
    route: Route,
) -> list[int]:
    """
    Generate every possible position where a new POI can
    be inserted.

    Example:

        A → B → C

    Positions:

        0: X → A → B → C
        1: A → X → B → C
        2: A → B → X → C
        3: A → B → C → X
    """

    return list(
        range(
            len(route.visits) + 1
        )
    )


# ============================================================
# TRY INSERTION
# ============================================================

def try_insertion(
    route: Route,
    candidate: POI,
    position: int,
    request: TripRequest,
    travel_matrix: TravelMatrix,
    weights: Optional[ScoringWeights] = None,
    config: Optional[ScoringConfig] = None,
) -> tuple[Optional[Route], float]:
    """
    Try inserting a POI at a specific position.

    Returns:

        (new_route, insertion_score)

    or:

        (None, -inf)

    when the insertion is infeasible.
    """

    if route.contains(candidate.id):
        return None, float("-inf")

    # --------------------------------------------------------
    # Copy existing visits
    # --------------------------------------------------------

    new_visits = list(route.visits)

    # --------------------------------------------------------
    # Create a temporary visit object.
    #
    # Timing will be recalculated by rebuild_route().
    # --------------------------------------------------------

    temporary_visit = Visit(
        poi=candidate,
        arrival_time=datetime.combine(
            request.start_date,
            request.daily_start_time,
        ),
        departure_time=datetime.combine(
            request.start_date,
            request.daily_start_time,
        ),
        locked=candidate.is_locked,
    )

    new_visits.insert(
        position,
        temporary_visit,
    )

    # --------------------------------------------------------
    # Rebuild entire route
    # --------------------------------------------------------

    rebuilt_route = rebuild_route(
        new_visits,
        request,
        travel_matrix,
    )

    if rebuilt_route is None:
        return None, float("-inf")

    # --------------------------------------------------------
    # Budget check
    # --------------------------------------------------------

    if (
        request.budget is not None
        and rebuilt_route.total_cost > request.budget
    ):
        return None, float("-inf")

    # --------------------------------------------------------
    # Check mandatory constraints and candidate constraints.
    #
    # The complete rebuilt route is now the source of truth.
    # --------------------------------------------------------

    candidate_valid, _, violations = check_candidate(
        route,
        candidate,
        request,
        travel_matrix,
    )

    if not candidate_valid:
        return None, float("-inf")

    # --------------------------------------------------------
    # Calculate improvement
    # --------------------------------------------------------

    score_delta = calculate_insertion_score(
        route_before=route,
        route_after=rebuilt_route,
        weights=weights,
        config=config,
    )

    rebuilt_route.score = calculate_route_score(
        rebuilt_route,
        weights=weights,
        config=config,
    )

    return rebuilt_route, score_delta


# ============================================================
# FIND BEST INSERTION
# ============================================================

def find_best_insertion(
    route: Route,
    candidate: POI,
    request: TripRequest,
    travel_matrix: TravelMatrix,
    weights: Optional[ScoringWeights] = None,
    config: Optional[ScoringConfig] = None,
) -> tuple[Optional[Route], float, Optional[int]]:
    """
    Test every possible insertion position.

    Returns:

        best_route
        best_score_delta
        best_position
    """

    best_route: Optional[Route] = None
    best_score = float("-inf")
    best_position: Optional[int] = None

    for position in generate_insertion_positions(route):

        candidate_route, score = try_insertion(
            route=route,
            candidate=candidate,
            position=position,
            request=request,
            travel_matrix=travel_matrix,
            weights=weights,
            config=config,
        )

        if candidate_route is None:
            continue

        if score > best_score:

            best_route = candidate_route
            best_score = score
            best_position = position

    return (
        best_route,
        best_score,
        best_position,
    )


# ============================================================
# INSERT BEST CANDIDATE
# ============================================================

def insert_best_candidate(
    route: Route,
    candidates: list[POI],
    request: TripRequest,
    travel_matrix: TravelMatrix,
    weights: Optional[ScoringWeights] = None,
    config: Optional[ScoringConfig] = None,
) -> tuple[Route, Optional[POI], float, Optional[int]]:
    """
    Find the best POI and the best position for inserting it
    into the current route.

    This is the main Phase 1 greedy insertion operation.
    """

    best_route: Optional[Route] = None
    best_poi: Optional[POI] = None
    best_score = float("-inf")
    best_position: Optional[int] = None

    for candidate in candidates:

        candidate_route, score, position = find_best_insertion(
            route=route,
            candidate=candidate,
            request=request,
            travel_matrix=travel_matrix,
            weights=weights,
            config=config,
        )

        if candidate_route is None:
            continue

        if score > best_score:

            best_route = candidate_route
            best_poi = candidate
            best_score = score
            best_position = position

    if best_route is None:
        return (
            route,
            None,
            float("-inf"),
            None,
        )

    return (
        best_route,
        best_poi,
        best_score,
        best_position,
    )