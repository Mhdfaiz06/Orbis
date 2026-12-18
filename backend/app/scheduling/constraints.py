from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, time, timedelta
from typing import Optional

from .models import (
    day_end_at,
    day_start_at,
    windows_on,
    Itinerary,
    POI,
    Route,
    TripRequest,
    Visit,
    WeatherCondition,
)
from .travel import TravelMatrix, get_travel_info, start_leg


# time utilities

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


# group cost

def party_cost(poi: POI, request: Optional[TripRequest]) -> float:
    """Entry cost for the whole party (entry_cost is per person)."""

    group = getattr(request, "group_size", 1) or 1
    return poi.entry_cost * max(1, group)


# time-windowed weather

def unsuitable_weather_windows(
    poi: POI,
    request: Optional[TripRequest],
    day: date,
) -> list[tuple[datetime, datetime, WeatherCondition]]:
    windows = getattr(request, "weather_windows", None) or []

    return [
        (combine_date_time(day, start), combine_date_time(day, end), condition)
        for start, end, condition in windows
        if condition != WeatherCondition.UNKNOWN and not poi.is_weather_suitable(condition)
    ]


def clear_of_weather(
    arrival: datetime,
    poi: POI,
    request: Optional[TripRequest],
) -> datetime:
    """Earliest arrival >= `arrival` whose visit does not overlap a window of unsuitable weather."""

    blocked = unsuitable_weather_windows(poi, request, arrival.date())
    duration = timedelta(minutes=poi.visit_duration_minutes)

    for _ in range(len(blocked) + 1):
        hit = [end for start, end, _ in blocked if arrival < end and arrival + duration > start]

        if not hit:
            return arrival

        arrival = max(hit)

    return arrival


def weather_window_conflict(visit: Visit, request: Optional[TripRequest]) -> Optional[str]:
    for start, end, condition in unsuitable_weather_windows(visit.poi, request, visit.arrival_time.date()):
        if visit.arrival_time < end and visit.departure_time > start:
            return (
                f"{visit.poi.name} overlaps {condition.value} "
                f"{start:%H:%M}-{end:%H:%M}."
            )

    return None


# opening hours

def find_feasible_arrival_time(
    arrival_time: datetime,
    poi: POI,
) -> Optional[datetime]:
    visit_date = arrival_time.date()

    if not poi.is_open_on(visit_date):
        return None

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

        if window_start <= arrival_time <= window_end:
            return arrival_time

        if arrival_time < window_start:
            return window_start

    return None


# visit feasibility

def lunch_window(day: date, request: TripRequest) -> Optional[tuple[datetime, datetime]]:
    start = getattr(request, "lunch_start", None)
    minutes = getattr(request, "lunch_minutes", 0)

    if start is None or minutes <= 0:
        return None

    begin = combine_date_time(day, start)
    return begin, begin + timedelta(minutes=minutes)


def blocked_intervals(day: date, request: TripRequest) -> list[tuple[datetime, datetime]]:
    """Times of `day` with no visit and no travel: the lunch break and the gaps between the day's windows."""
    out = []
    lunch = lunch_window(day, request)
    if lunch is not None:
        out.append(lunch)
    windows = windows_on(request, day)
    for (_, end), (start, _) in zip(windows, windows[1:]):
        out.append((combine_date_time(day, end), combine_date_time(day, start)))
    return sorted(out)


def _clear_of(depart: datetime, travel_minutes: int, duration: int, begin: datetime, end: datetime) -> datetime:
    arrival = depart + timedelta(minutes=travel_minutes)

    if travel_minutes and depart < end and arrival > begin:
        return end + timedelta(minutes=travel_minutes)

    if arrival < end and arrival + timedelta(minutes=duration) > begin:
        return max(arrival, end)

    return arrival


def after_lunch(depart: datetime, travel_minutes: int, duration: int, request: TripRequest) -> datetime:
    """Arrival after leaving at `depart` and driving `travel_minutes`, pushed past the lunch break and the gaps
    between day windows, plus the pace's rest after a drive (`buffer_minutes`)."""
    if travel_minutes:
        travel_minutes += int(getattr(request, "buffer_minutes", 0) or 0)
    blocked = blocked_intervals(depart.date(), request)

    if not blocked:
        return depart + timedelta(minutes=travel_minutes)

    arrival = depart + timedelta(minutes=travel_minutes)
    for begin, end in blocked:  # the drive itself may not cross a break
        arrival = max(arrival, _clear_of(depart, travel_minutes, duration, begin, end))
    for _ in range(len(blocked) + 1):  # then the visit, once arrived, may not overlap one
        settled = arrival
        for begin, end in blocked:
            settled = max(settled, _clear_of(settled, 0, duration, begin, end))
        if settled == arrival:
            break
        arrival = settled
    return arrival


def check_visit_time_feasibility(
    arrival_time: datetime,
    poi: POI,
    request: TripRequest,
) -> tuple[bool, Optional[datetime], str]:
    feasible_arrival = find_feasible_arrival_time(
        arrival_time,
        poi,
    )

    if feasible_arrival is not None:
        shifted = after_lunch(feasible_arrival, 0, poi.visit_duration_minutes, request)

        if shifted != feasible_arrival:
            feasible_arrival = find_feasible_arrival_time(shifted, poi)

    if feasible_arrival is not None and getattr(request, "weather_windows", None):
        shifted = clear_of_weather(feasible_arrival, poi, request)

        if shifted != feasible_arrival:
            feasible_arrival = find_feasible_arrival_time(
                after_lunch(shifted, 0, poi.visit_duration_minutes, request), poi
            )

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

    trip_end = day_end_at(request, feasible_arrival.date())

    if departure_time > trip_end:
        return (
            False,
            None,
            f"{poi.name} cannot be completed before "
            f"the daily end time.",
        )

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


# weather constraint

def check_weather_constraint(
    poi: POI,
    weather: WeatherCondition,
) -> tuple[bool, str]:
    if weather == WeatherCondition.UNKNOWN:
        return True, ""

    if poi.is_weather_suitable(weather):
        return True, ""

    return (
        False,
        f"{poi.name} is not suitable for "
        f"the current weather ({weather.value}).",
    )


# accessibility

def check_accessibility_constraint(
    poi: POI,
    request: TripRequest,
) -> tuple[bool, str]:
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


# reservation / capacity

def check_reservation_constraint(
    poi: POI,
    request: TripRequest,
) -> tuple[bool, str]:
    if poi.requires_reservation:
        if poi.reservation_available is False:
            return (
                False,
                f"No reservation is available for {poi.name}.",
            )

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


# budget constraint

def check_budget_constraint(
    route: Route,
    candidate: POI,
    request: TripRequest,
) -> tuple[bool, str]:
    if request.budget is None:
        return True, ""

    current_cost = sum(
        party_cost(visit.poi, request)
        for visit in route.visits
    )

    new_cost = current_cost + party_cost(candidate, request)

    if new_cost > request.budget:
        return (
            False,
            f"Adding {candidate.name} would exceed "
            f"the budget.",
        )

    return True, ""


# duplicate constraint

def check_duplicate_constraint(
    route: Route,
    candidate: POI,
) -> tuple[bool, str]:
    if route.contains(candidate.id):
        return (
            False,
            f"{candidate.name} is already in the route.",
        )

    return True, ""


# mandatory / locked poi protection

def can_remove_poi(
    visit: Visit,
) -> tuple[bool, str]:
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


# travel + time feasibility

def calculate_candidate_visit(
    route: Route,
    candidate: POI,
    request: TripRequest,
    travel_matrix: TravelMatrix,
) -> tuple[bool, Optional[Visit], str]:
    if not route.visits:
        current_time = day_start_at(request)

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


# complete candidate check

def check_candidate(
    route: Route,
    candidate: POI,
    request: TripRequest,
    travel_matrix: TravelMatrix,
) -> tuple[bool, Optional[Visit], list[str]]:
    violations: list[str] = []

    # duplicate

    valid, reason = check_duplicate_constraint(
        route,
        candidate,
    )

    if not valid:
        violations.append(reason)

    # budget

    valid, reason = check_budget_constraint(
        route,
        candidate,
        request,
    )

    if not valid:
        violations.append(reason)

    # weather

    valid, reason = check_weather_constraint(
        candidate,
        request.weather_condition,
    )

    if not valid:
        violations.append(reason)

    # accessibility

    valid, reason = check_accessibility_constraint(
        candidate,
        request,
    )

    if not valid:
        violations.append(reason)

    # pace: stops a day

    cap = getattr(request, "max_visits_per_day", None)

    if cap is not None and len(route.visits) >= cap and not candidate.is_mandatory:
        violations.append(f"The day already has {cap} stops (the most for this pace).")

    # reservation / capacity

    valid, reason = check_reservation_constraint(
        candidate,
        request,
    )

    if not valid:
        violations.append(reason)

    if violations:
        return False, None, violations

    # travel + time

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


# route validation

def validate_route(
    route: Route,
    request: TripRequest,
) -> tuple[bool, list[str]]:
    violations: list[str] = []

    # budget

    if request.budget is not None:
        total_cost = sum(
            party_cost(visit.poi, request)
            for visit in route.visits
        )

        if total_cost > request.budget:
            violations.append(
                "Route exceeds the trip budget."
            )

    # pace: stops a day (must-visit places may go over)

    cap = getattr(request, "max_visits_per_day", None)
    optional = [v for v in route.visits if not v.poi.is_mandatory]

    if cap is not None and len(optional) > cap:
        violations.append(f"The day has {len(optional)} stops; this pace allows {cap}.")

    # duplicate pois

    seen: set[str] = set()

    for visit in route.visits:
        if visit.poi.id in seen:
            violations.append(
                f"Duplicate POI found: {visit.poi.name}"
            )

        seen.add(visit.poi.id)

    # time ordering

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

        conflict = weather_window_conflict(visit, request)

        if conflict:
            violations.append(conflict)

    # mandatory pois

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


# itinerary validation

def validate_itinerary(
    itinerary: Itinerary,
) -> tuple[bool, list[str]]:
    violations: list[str] = []
    per_day_request = replace(itinerary.trip_request, must_visit=[])

    for day, route in itinerary.daily_routes.items():
        feasible, route_violations = validate_route(
            route,
            per_day_request,
        )

        if not feasible:
            violations.extend(
                [
                    f"Day {day}: {violation}"
                    for violation in route_violations
                ]
            )

    scheduled_ids = {
        visit.poi.id
        for route in itinerary.daily_routes.values()
        for visit in route.visits
    }
    for mandatory_id in itinerary.trip_request.must_visit:
        if mandatory_id not in scheduled_ids:
            violations.append(
                f"Mandatory POI {mandatory_id} is missing from the itinerary."
            )

    return (
        len(violations) == 0,
        violations,
    )