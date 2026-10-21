from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Optional

from .models import (
    Itinerary,
    POI,
    Route,
    TripRequest,
    Visit,
    WeatherCondition,
)
from .travel import TravelMatrix, get_travel_info, start_leg


# ============================================================
# TIME UTILITIES
# ============================================================

def combine_date_time(
    current_date: date,
    current_time: time,
) -> datetime:
    """Combine a date and time into a datetime."""

    return datetime.combine(
        current_date,
        current_time,
    )


def minutes_between(
    start: datetime,
    end: datetime,
) -> int:
    """Return the number of minutes between two datetimes."""

    return max(
        0,
        int((end - start).total_seconds() / 60),
    )


# ============================================================
# OPENING HOURS
# ============================================================

def find_feasible_arrival_time(
    arrival_time: datetime,
    poi: POI,
) -> Optional[datetime]:
    """
    Determine the earliest feasible arrival time at a POI.

    If the POI is currently closed but opens later the same day,
    waiting until the next opening window is allowed.

    Returns:
        A feasible arrival datetime, or None if no window
        is available that day.
    """

    visit_date = arrival_time.date()

    if not poi.is_open_on(visit_date):
        return None

    # No opening-window information means we assume the POI
    # is available throughout the scheduling period.
    if not poi.opening_windows:
        return arrival_time

    for window in poi.opening_windows:

        window_start = combine_date_time(
            visit_date,
            window.start,
        )

        window_end = combine_date_time(
            visit_date,
            window.end,
        )

        # Already inside the window.
        if window_start <= arrival_time <= window_end:
            return arrival_time

        # Arrived before opening.
        if arrival_time < window_start:
            return window_start

    # All windows have already ended.
    return None


# ============================================================
# VISIT FEASIBILITY
# ============================================================

def lunch_window(day: date, request: TripRequest) -> Optional[tuple[datetime, datetime]]:
    start = getattr(request, "lunch_start", None)
    minutes = getattr(request, "lunch_minutes", 0)

    if start is None or minutes <= 0:
        return None

    begin = combine_date_time(day, start)
    return begin, begin + timedelta(minutes=minutes)


def after_lunch(depart: datetime, travel_minutes: int, duration: int, request: TripRequest) -> datetime:
    """
    Earliest arrival after leaving at `depart`, such that neither the
    travel leg nor the visit overlaps the lunch break (if any).
    """

    arrival = depart + timedelta(minutes=travel_minutes)
    window = lunch_window(depart.date(), request)

    if window is None:
        return arrival

    begin, end = window

    if travel_minutes and depart < end and arrival > begin:
        return end + timedelta(minutes=travel_minutes)  # set off after lunch

    if arrival < end and arrival + timedelta(minutes=duration) > begin:
        return max(arrival, end)  # arrive, have lunch, then visit

    return arrival


def check_visit_time_feasibility(
    arrival_time: datetime,
    poi: POI,
    request: TripRequest,
) -> tuple[bool, Optional[datetime], str]:
    """
    Check whether a POI can be visited at the proposed time.

    Returns:
        (feasible, actual_arrival_time, reason)
    """

    feasible_arrival = find_feasible_arrival_time(
        arrival_time,
        poi,
    )

    # Waiting for an opening window may push the visit into lunch.
    if feasible_arrival is not None:
        shifted = after_lunch(feasible_arrival, 0, poi.visit_duration_minutes, request)

        if shifted != feasible_arrival:
            feasible_arrival = find_feasible_arrival_time(shifted, poi)

    if feasible_arrival is None:
        return (
            False,
            None,
            f"{poi.name} is not open at the required time.",
        )

    departure_time = (
        feasible_arrival
        + timedelta(minutes=poi.visit_duration_minutes)
    )

    # Trip/day ending constraint.
    trip_end = combine_date_time(
        feasible_arrival.date(),
        request.daily_end_time,
    )

    if departure_time > trip_end:
        return (
            False,
            None,
            f"{poi.name} cannot be completed before "
            f"the daily end time.",
        )

    # Make sure the visit itself fits inside at least one
    # opening window.
    if poi.opening_windows:

        visit_fits = False

        for window in poi.opening_windows:

            window_start = combine_date_time(
                feasible_arrival.date(),
                window.start,
            )

            window_end = combine_date_time(
                feasible_arrival.date(),
                window.end,
            )

            if (
                feasible_arrival >= window_start
                and departure_time <= window_end
            ):
                visit_fits = True
                break

        if not visit_fits:
            return (
                False,
                None,
                f"{poi.name} does not have enough remaining "
                f"opening time for the complete visit.",
            )

    return (
        True,
        feasible_arrival,
        "",
    )


# ============================================================
# WEATHER CONSTRAINT
# ============================================================

def check_weather_constraint(
    poi: POI,
    weather: WeatherCondition,
) -> tuple[bool, str]:
    """
    Check whether the POI is suitable for the current weather.
    """

    if weather == WeatherCondition.UNKNOWN:
        return True, ""

    if poi.is_weather_suitable(weather):
        return True, ""

    return (
        False,
        f"{poi.name} is not suitable for "
        f"the current weather ({weather.value}).",
    )


# ============================================================
# ACCESSIBILITY
# ============================================================

def check_accessibility_constraint(
    poi: POI,
    request: TripRequest,
) -> tuple[bool, str]:
    """
    Check accessibility requirements.

    None means that accessibility information is unknown.
    We do not automatically treat unknown as inaccessible.
    """

    if not request.accessibility_required:
        return True, ""

    if poi.wheelchair_accessible is True:
        return True, ""

    if poi.wheelchair_accessible is None:
        return (
            False,
            f"Accessibility information for "
            f"{poi.name} is unavailable.",
        )

    return (
        False,
        f"{poi.name} does not satisfy the "
        f"accessibility requirement.",
    )


# ============================================================
# RESERVATION / CAPACITY
# ============================================================

def check_reservation_constraint(
    poi: POI,
    request: TripRequest,
) -> tuple[bool, str]:
    """
    Check reservation and capacity requirements.
    """

    if poi.requires_reservation:

        if poi.reservation_available is False:
            return (
                False,
                f"No reservation is available for {poi.name}.",
            )

        # Unknown availability is treated conservatively.
        if poi.reservation_available is None:
            return (
                False,
                f"Reservation availability for "
                f"{poi.name} is unknown.",
            )

    if (
        poi.capacity is not None
        and request.group_size > poi.capacity
    ):
        return (
            False,
            f"{poi.name} cannot accommodate the "
            f"requested group size.",
        )

    return True, ""


# ============================================================
# BUDGET CONSTRAINT
# ============================================================

def check_budget_constraint(
    route: Route,
    candidate: POI,
    request: TripRequest,
) -> tuple[bool, str]:
    """
    Check whether adding a POI would exceed the trip budget.
    """

    if request.budget is None:
        return True, ""

    current_cost = sum(
        visit.poi.entry_cost
        for visit in route.visits
    )

    new_cost = current_cost + candidate.entry_cost

    if new_cost > request.budget:
        return (
            False,
            f"Adding {candidate.name} would exceed "
            f"the budget.",
        )

    return True, ""


# ============================================================
# DUPLICATE CONSTRAINT
# ============================================================

def check_duplicate_constraint(
    route: Route,
    candidate: POI,
) -> tuple[bool, str]:
    """
    Prevent the same POI from being scheduled twice
    in the same route.
    """

    if route.contains(candidate.id):
        return (
            False,
            f"{candidate.name} is already in the route.",
        )

    return True, ""


# ============================================================
# MANDATORY / LOCKED POI PROTECTION
# ============================================================

def can_remove_poi(
    visit: Visit,
) -> tuple[bool, str]:
    """
    Determine whether a scheduled visit may be removed.

    Mandatory and locked visits are protected from ALNS
    destruction operators.
    """

    if visit.poi.is_mandatory:
        return (
            False,
            f"{visit.poi.name} is mandatory and "
            f"cannot be removed.",
        )

    if visit.locked or visit.poi.is_locked:
        return (
            False,
            f"{visit.poi.name} is locked and "
            f"cannot be removed.",
        )

    return True, ""


# ============================================================
# TRAVEL + TIME FEASIBILITY
# ============================================================

def calculate_candidate_visit(
    route: Route,
    candidate: POI,
    request: TripRequest,
    travel_matrix: TravelMatrix,
) -> tuple[bool, Optional[Visit], str]:
    """
    Determine whether a candidate POI can be appended to
    the current route.

    This function considers:

        - travel time
        - travel distance
        - opening hours
        - visit duration
        - daily time limit
    """

    if not route.visits:
        current_time = combine_date_time(
            request.start_date,
            request.daily_start_time,
        )

        travel_time, travel_distance = start_leg(request, candidate.id, travel_matrix)
        current_time = after_lunch(current_time, travel_time, candidate.visit_duration_minutes, request)

    else:
        previous_visit = route.visits[-1]

        current_time = previous_visit.departure_time

        travel_info = get_travel_info(
            travel_matrix,
            previous_visit.poi.id,
            candidate.id,
        )

        if isinstance(travel_info, dict):
            travel_time = travel_info["travel_time_minutes"]
            travel_distance = travel_info["distance_km"]
        else:
            travel_time = travel_info.travel_time_minutes
            travel_distance = travel_info.distance_km

        current_time = after_lunch(current_time, travel_time, candidate.visit_duration_minutes, request)

    # Find the earliest time at which the candidate can
    # actually be visited.
    feasible, actual_arrival, reason = (
        check_visit_time_feasibility(
            current_time,
            candidate,
            request,
        )
    )

    if not feasible or actual_arrival is None:
        return False, None, reason

    waiting_time = minutes_between(
        current_time,
        actual_arrival,
    )

    departure_time = (
        actual_arrival
        + timedelta(
            minutes=candidate.visit_duration_minutes
        )
    )

    visit = Visit(
        poi=candidate,
        arrival_time=actual_arrival,
        departure_time=departure_time,
        travel_time_from_previous=travel_time,
        travel_distance_from_previous=travel_distance,
        waiting_time_minutes=waiting_time,
    )

    return True, visit, ""


# ============================================================
# COMPLETE CANDIDATE CHECK
# ============================================================

def check_candidate(
    route: Route,
    candidate: POI,
    request: TripRequest,
    travel_matrix: TravelMatrix,
) -> tuple[bool, Optional[Visit], list[str]]:
    """
    Run all relevant hard constraints for a candidate POI.

    Returns:

        feasible
        proposed Visit
        list of constraint violations
    """

    violations: list[str] = []

    # ----------------------------------------
    # Duplicate
    # ----------------------------------------

    valid, reason = check_duplicate_constraint(
        route,
        candidate,
    )

    if not valid:
        violations.append(reason)

    # ----------------------------------------
    # Budget
    # ----------------------------------------

    valid, reason = check_budget_constraint(
        route,
        candidate,
        request,
    )

    if not valid:
        violations.append(reason)

    # ----------------------------------------
    # Weather
    # ----------------------------------------

    valid, reason = check_weather_constraint(
        candidate,
        request.weather_condition,
    )

    if not valid:
        violations.append(reason)

    # ----------------------------------------
    # Accessibility
    # ----------------------------------------

    valid, reason = check_accessibility_constraint(
        candidate,
        request,
    )

    if not valid:
        violations.append(reason)

    # ----------------------------------------
    # Reservation / capacity
    # ----------------------------------------

    valid, reason = check_reservation_constraint(
        candidate,
        request,
    )

    if not valid:
        violations.append(reason)

    # If any hard constraint has already failed,
    # there is no need to calculate the visit.
    if violations:
        return False, None, violations

    # ----------------------------------------
    # Travel + time
    # ----------------------------------------

    valid, visit, reason = calculate_candidate_visit(
        route,
        candidate,
        request,
        travel_matrix,
    )

    if not valid:
        violations.append(reason)

    if violations:
        return False, None, violations

    return True, visit, []


# ============================================================
# ROUTE VALIDATION
# ============================================================

def validate_route(
    route: Route,
    request: TripRequest,
) -> tuple[bool, list[str]]:
    """
    Validate an already-created route.

    This is useful after Phase 1, after ALNS repair,
    and after local search.
    """

    violations: list[str] = []

    # ----------------------------------------
    # Budget
    # ----------------------------------------

    if request.budget is not None:

        total_cost = sum(
            visit.poi.entry_cost
            for visit in route.visits
        )

        if total_cost > request.budget:
            violations.append(
                "Route exceeds the trip budget."
            )

    # ----------------------------------------
    # Duplicate POIs
    # ----------------------------------------

    seen: set[str] = set()

    for visit in route.visits:

        if visit.poi.id in seen:
            violations.append(
                f"Duplicate POI found: {visit.poi.name}"
            )

        seen.add(visit.poi.id)

    # ----------------------------------------
    # Time ordering
    # ----------------------------------------

    previous_departure: Optional[datetime] = None

    for visit in route.visits:

        if (
            previous_departure is not None
            and visit.arrival_time < previous_departure
        ):
            violations.append(
                f"Invalid time ordering around "
                f"{visit.poi.name}."
            )

        if visit.departure_time < visit.arrival_time:
            violations.append(
                f"Invalid visit duration for "
                f"{visit.poi.name}."
            )

        previous_departure = visit.departure_time

    # ----------------------------------------
    # Mandatory POIs
    # ----------------------------------------

    scheduled_ids = set(route.poi_ids())

    for mandatory_id in request.must_visit:

        if mandatory_id not in scheduled_ids:
            violations.append(
                f"Mandatory POI {mandatory_id} "
                f"is missing from the route."
            )

    return (
        len(violations) == 0,
        violations,
    )


# ============================================================
# ITINERARY VALIDATION
# ============================================================

def validate_itinerary(
    itinerary: Itinerary,
) -> tuple[bool, list[str]]:
    """
    Validate every daily route in a complete itinerary.
    """

    violations: list[str] = []

    for day, route in itinerary.daily_routes.items():

        feasible, route_violations = validate_route(
            route,
            itinerary.trip_request,
        )

        if not feasible:

            violations.extend(
                [
                    f"Day {day}: {violation}"
                    for violation in route_violations
                ]
            )

    return (
        len(violations) == 0,
        violations,
    )