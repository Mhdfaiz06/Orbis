from __future__ import annotations

from typing import Optional
from datetime import timedelta

from ..models import (
    Itinerary,
    POI,
    Route,
    TripRequest,
)
from ..scoring import (
    ScoringConfig,
    ScoringWeights,
    calculate_route_score,
)
from ..travel import TravelMatrix
from ..constraints import validate_route

from .insertion import (
    insert_best_candidate,
    find_best_insertion,
)


# ============================================================
# INITIAL ROUTE
# ============================================================

def create_empty_route() -> Route:
    """
    Create an empty route for one day.
    """
    return Route()


# ============================================================
# FIND POI
# ============================================================

def find_poi(
    pois: list[POI],
    poi_id: str,
) -> Optional[POI]:
    """
    Find a POI by ID.
    """
    for poi in pois:
        if poi.id == poi_id:
            return poi

    return None


# ============================================================
# ORDER CANDIDATES
# ============================================================

def order_candidates(
    pois: list[POI],
    request: TripRequest,
) -> list[POI]:
    """
    Prepare candidate POIs.

    Mandatory POIs receive priority.

    Within each group, higher preference comes first.

    This ordering is only a search heuristic.
    Actual route position is determined by insertion.py.
    """

    mandatory: list[POI] = []
    optional: list[POI] = []

    for poi in pois:

        if poi.id in request.must_visit:
            mandatory.append(poi)

        elif poi.is_mandatory:
            mandatory.append(poi)

        else:
            optional.append(poi)

    mandatory.sort(
        key=lambda poi: poi.preference_score,
        reverse=True,
    )

    optional.sort(
        key=lambda poi: poi.preference_score,
        reverse=True,
    )

    return mandatory + optional


# ============================================================
# INSERT MANDATORY POIS
# ============================================================

def insert_mandatory_pois(
    route: Route,
    pois: list[POI],
    request: TripRequest,
    travel_matrix: TravelMatrix,
    weights: Optional[ScoringWeights] = None,
    config: Optional[ScoringConfig] = None,
) -> tuple[Route, list[str]]:
    """
    Insert mandatory POIs into a route.

    A mandatory POI is never silently discarded.

    If it cannot fit into the current route, its ID is
    returned as a violation.
    """

    violations: list[str] = []

    mandatory_ids = set(request.must_visit)

    mandatory_pois = [
        poi
        for poi in pois
        if (
            poi.id in mandatory_ids
            or poi.is_mandatory
        )
    ]

    # Explicit user-requested POIs get priority.
    mandatory_pois.sort(
        key=lambda poi: (
            0 if poi.id in mandatory_ids else 1,
            -poi.preference_score,
        )
    )

    for poi in mandatory_pois:

        (
            new_route,
            selected,
            score,
            position,
        ) = find_best_insertion(
            route=route,
            candidate=poi,
            request=request,
            travel_matrix=travel_matrix,
            weights=weights,
            config=config,
        )

        if new_route is None:

            violations.append(
                f"Mandatory POI '{poi.id}' "
                f"could not be scheduled."
            )

            continue

        route = new_route

    return route, violations


# ============================================================
# INSERT OPTIONAL POIS
# ============================================================

def insert_optional_pois(
    route: Route,
    pois: list[POI],
    request: TripRequest,
    travel_matrix: TravelMatrix,
    weights: Optional[ScoringWeights] = None,
    config: Optional[ScoringConfig] = None,
) -> Route:
    """
    Greedily insert optional POIs.

    Every candidate insertion is evaluated against the
    complete current route.

    The algorithm does NOT simply append the POI at the end.
    insertion.py evaluates possible positions.
    """

    remaining = [
        poi
        for poi in pois
        if not route.contains(poi.id)
        and poi.id not in request.must_visit
        and not poi.is_mandatory
    ]

    while remaining:

        (
            candidate_route,
            selected_poi,
            score,
            position,
        ) = insert_best_candidate(
            route=route,
            candidates=remaining,
            request=request,
            travel_matrix=travel_matrix,
            weights=weights,
            config=config,
        )

        # No feasible/improving candidate remains.
        if selected_poi is None:
            break

        if score <= 0:
            break

        route = candidate_route

        remaining = [
            poi
            for poi in remaining
            if poi.id != selected_poi.id
        ]

    return route


# ============================================================
# BUILD ONE DAY
# ============================================================

def build_daily_route(
    pois: list[POI],
    request: TripRequest,
    travel_matrix: TravelMatrix,
    weights: Optional[ScoringWeights] = None,
    config: Optional[ScoringConfig] = None,
) -> tuple[Route, list[str]]:
    """
    Construct the initial solution for one day.

    Mandatory POIs are inserted first.

    Optional POIs are then inserted using the best feasible
    insertion position.
    """

    route = create_empty_route()

    ordered_pois = order_candidates(
        pois,
        request,
    )

    # --------------------------------------------------------
    # Mandatory POIs
    # --------------------------------------------------------

    route, violations = insert_mandatory_pois(
        route=route,
        pois=ordered_pois,
        request=request,
        travel_matrix=travel_matrix,
        weights=weights,
        config=config,
    )

    # --------------------------------------------------------
    # Optional POIs
    # --------------------------------------------------------

    route = insert_optional_pois(
        route=route,
        pois=ordered_pois,
        request=request,
        travel_matrix=travel_matrix,
        weights=weights,
        config=config,
    )

    # --------------------------------------------------------
    # Final validation
    # --------------------------------------------------------

    feasible, route_violations = validate_route(
        route,
        request,
    )

    if not feasible:
        violations.extend(route_violations)

    # --------------------------------------------------------
    # Final score
    # --------------------------------------------------------

    route.score = calculate_route_score(
        route,
        weights=weights,
        config=config,
    )

    return route, violations


# ============================================================
# BUILD INITIAL ITINERARY
# ============================================================

def build_initial_itinerary(
    pois: list[POI],
    request: TripRequest,
    travel_matrix: TravelMatrix,
    weights: Optional[ScoringWeights] = None,
    config: Optional[ScoringConfig] = None,
) -> Itinerary:
    """
    Build a multi-day initial itinerary.

    Phase 1 strategy:

    1. Create an empty route for every trip day.
    2. Identify all mandatory POIs.
    3. For each mandatory POI, try inserting it into EVERY
       available trip day.
    4. Select the best feasible day and insertion position.
    5. Never discard a mandatory POI simply because it does
       not fit on the current day.
    6. After mandatory POIs are distributed, fill the remaining
       capacity with optional POIs.
    7. Validate every day independently.
    8. Report mandatory POIs that could not fit anywhere.

    This provides a stronger multi-day starting solution for
    Phase 2 ALNS.
    """

    itinerary = Itinerary(
        trip_request=request,
    )

    # ========================================================
    # STEP 1
    # Create an empty route for every day.
    # ========================================================

    for day in range(
        1,
        request.number_of_days + 1,
    ):
        itinerary.daily_routes[day] = create_empty_route()

    # ========================================================
    # STEP 2
    # Separate mandatory and optional POIs.
    # ========================================================

    mandatory_ids = set(
        request.must_visit
    )

    mandatory_pois = [
        poi
        for poi in pois
        if (
            poi.id in mandatory_ids
            or poi.is_mandatory
        )
    ]

    mandatory_poi_ids = {
        poi.id
        for poi in mandatory_pois
    }

    optional_pois = [
        poi
        for poi in pois
        if poi.id not in mandatory_poi_ids
    ]

    # Explicit user must-visit POIs get priority.
    mandatory_pois.sort(
        key=lambda poi: (
            0 if poi.id in mandatory_ids else 1,
            -poi.preference_score,
        )
    )

    # ========================================================
    # STEP 3
    # DISTRIBUTE MANDATORY POIs ACROSS DAYS
    # ========================================================

    unscheduled_mandatory: list[str] = []

    for mandatory_poi in mandatory_pois:

        best_day: Optional[int] = None
        best_route: Optional[Route] = None
        best_score: Optional[float] = None

        # ----------------------------------------------------
        # Try EVERY available day.
        # ----------------------------------------------------

        for day in range(
            1,
            request.number_of_days + 1,
        ):

            # Create a request representing this particular day.
            day_request = TripRequest(
                destination=request.destination,
                start_date=(
                    request.start_date
                    + timedelta(days=day - 1)
                ),
                number_of_days=1,
                budget=request.budget,
                currency=request.currency,
                daily_start_time=request.daily_start_time,
                daily_end_time=request.daily_end_time,
                travel_mode=request.travel_mode,
                interests=list(request.interests),
                preferred_categories=list(
                    request.preferred_categories
                ),
                must_visit=[
                    mandatory_poi.id
                ],
                start_location_id=request.start_location_id,
                end_location_id=request.end_location_id,
                return_to_start=request.return_to_start,
                group_size=request.group_size,
                accessibility_required=(
                    request.accessibility_required
                ),
                weather_condition=request.weather_condition,
            )

            current_route = (
                itinerary.daily_routes[day]
            )

            # ------------------------------------------------
            # Try inserting this mandatory POI into every
            # possible position of this day's route.
            # ------------------------------------------------

            (
                candidate_route,
                score,
                position,
            ) = find_best_insertion(
                route=current_route,
                candidate=mandatory_poi,
                request=day_request,
                travel_matrix=travel_matrix,
                weights=weights,
                config=config,
            )

            # This day cannot accommodate the POI.
            if candidate_route is None:
                continue

            # First feasible day.
            if best_route is None:

                best_day = day
                best_route = candidate_route
                best_score = score

                continue

            # Prefer the better feasible insertion.
            if (
                best_score is None
                or score > best_score
            ):

                best_day = day
                best_route = candidate_route
                best_score = score

        # ====================================================
        # Assign the mandatory POI to the best day.
        # ====================================================

        if (
            best_day is not None
            and best_route is not None
        ):

            itinerary.daily_routes[
                best_day
            ] = best_route

        else:

            # IMPORTANT:
            #
            # Do NOT silently remove the mandatory POI.
            #
            # We tried every available day and no feasible
            # position was found.
            unscheduled_mandatory.append(
                mandatory_poi.id
            )

    # ========================================================
    # STEP 4
    # FILL REMAINING CAPACITY WITH OPTIONAL POIs
    # ========================================================

    remaining_optional = list(
        optional_pois
    )

    for day in range(
        1,
        request.number_of_days + 1,
    ):

        if not remaining_optional:
            break

        day_request = TripRequest(
            destination=request.destination,
            start_date=(
                request.start_date
                + timedelta(days=day - 1)
            ),
            number_of_days=1,
            budget=request.budget,
            currency=request.currency,
            daily_start_time=request.daily_start_time,
            daily_end_time=request.daily_end_time,
            travel_mode=request.travel_mode,
            interests=list(request.interests),
            preferred_categories=list(
                request.preferred_categories
            ),
            must_visit=[],
            start_location_id=request.start_location_id,
            end_location_id=request.end_location_id,
            return_to_start=request.return_to_start,
            group_size=request.group_size,
            accessibility_required=(
                request.accessibility_required
            ),
            weather_condition=request.weather_condition,
        )

        route = itinerary.daily_routes[day]

        route = insert_optional_pois(
            route=route,
            pois=remaining_optional,
            request=day_request,
            travel_matrix=travel_matrix,
            weights=weights,
            config=config,
        )

        itinerary.daily_routes[day] = route

        # ----------------------------------------------------
        # Remove POIs that have already been scheduled.
        # ----------------------------------------------------

        scheduled_ids = set(
            route.poi_ids()
        )

        remaining_optional = [
            poi
            for poi in remaining_optional
            if poi.id not in scheduled_ids
        ]

    # ========================================================
    # STEP 5
    # VALIDATE EACH DAY
    # ========================================================

    all_violations: list[str] = []

    for day in range(
        1,
        request.number_of_days + 1,
    ):

        day_request = TripRequest(
            destination=request.destination,
            start_date=(
                request.start_date
                + timedelta(days=day - 1)
            ),
            number_of_days=1,
            budget=request.budget,
            currency=request.currency,
            daily_start_time=request.daily_start_time,
            daily_end_time=request.daily_end_time,
            travel_mode=request.travel_mode,
            interests=list(request.interests),
            preferred_categories=list(
                request.preferred_categories
            ),
            must_visit=[],
            start_location_id=request.start_location_id,
            end_location_id=request.end_location_id,
            return_to_start=request.return_to_start,
            group_size=request.group_size,
            accessibility_required=(
                request.accessibility_required
            ),
            weather_condition=request.weather_condition,
        )

        route = itinerary.daily_routes[day]

        feasible, violations = validate_route(
            route,
            day_request,
        )

        if not feasible:

            all_violations.extend(
                [
                    f"Day {day}: {message}"
                    for message in violations
                ]
            )

    # ========================================================
    # STEP 6
    # REPORT MANDATORY POIs THAT FIT NOWHERE
    # ========================================================

    for poi_id in unscheduled_mandatory:

        all_violations.append(
            f"Mandatory POI '{poi_id}' "
            f"could not be scheduled on any "
            f"available trip day."
        )

    # ========================================================
    # STEP 7
    # CALCULATE ITINERARY TOTALS
    # ========================================================

    itinerary.total_cost = sum(
        route.total_cost
        for route in itinerary.daily_routes.values()
    )

    itinerary.total_distance_km = sum(
        route.total_distance_km
        for route in itinerary.daily_routes.values()
    )

    itinerary.total_travel_time_minutes = sum(
        route.total_travel_time_minutes
        for route in itinerary.daily_routes.values()
    )

    itinerary.score = sum(
        route.score
        for route in itinerary.daily_routes.values()
    )

    return itinerary