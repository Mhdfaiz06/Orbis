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
from ..constraints import after_lunch, check_candidate, clear_of_weather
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


# route rebuilding

def _hhmm(value: datetime) -> str:
    return value.strftime("%H:%M")


def _minutes(delta: timedelta) -> int:
    return max(0, int(delta.total_seconds() // 60))


def _failure(code: str, poi: POI, minutes_over: Optional[int], message: str) -> dict:
    return {"code": code, "poi_id": poi.id, "minutes_over": minutes_over, "message": message}


def _settle(arrival: datetime, poi: POI, request: TripRequest) -> datetime:
    """Push an arrival past the lunch break and past windows of unsuitable weather."""

    for _ in range(4):
        settled = after_lunch(clear_of_weather(arrival, poi, request), 0, poi.visit_duration_minutes, request)

        if settled == arrival:
            break

        arrival = settled

    return arrival


def place_visit(
    previous_poi_id: Optional[str],
    current_time: datetime,
    poi: POI,
    request: TripRequest,
    travel_matrix: TravelMatrix,
    not_before: Optional[datetime] = None,
) -> tuple[Optional[Visit], Optional[dict]]:
    """Time one visit after `current_time`; return (visit, None) or (None, failure dict)."""

    if previous_poi_id is None:
        travel_time, travel_distance = start_leg(request, poi.id, travel_matrix)
    else:
        travel_info = get_travel_info(travel_matrix, previous_poi_id, poi.id)

        if isinstance(travel_info, dict):
            travel_time = travel_info["travel_time_minutes"]
            travel_distance = travel_info["distance_km"]
        else:
            travel_time = travel_info.travel_time_minutes
            travel_distance = travel_info.distance_km

    ready = after_lunch(current_time, travel_time, poi.visit_duration_minutes, request)
    start = ready

    if not_before is not None and start < not_before:
        start = after_lunch(not_before, 0, poi.visit_duration_minutes, request)

    day = ready.date()

    if not poi.is_open_on(day):
        if day in poi.closed_dates:
            return None, _failure("seasonal_closure", poi, None, f"{poi.name} is closed on {day:%d %b}.")

        return None, _failure("closed_on_day", poi, None, f"{poi.name} is closed on {day:%A}s.")

    duration = timedelta(minutes=poi.visit_duration_minutes)
    daily_end = datetime.combine(day, request.daily_end_time)

    if poi.opening_windows:
        arrival_time = departure_time = None

        for window in poi.opening_windows:
            window_start = datetime.combine(day, window.start)
            window_end = datetime.combine(day, window.end)
            candidate_arrival = _settle(max(start, window_start), poi, request)
            candidate_departure = candidate_arrival + duration

            if candidate_arrival <= window_end and candidate_departure <= window_end:
                arrival_time, departure_time = candidate_arrival, candidate_departure
                break

        if arrival_time is None:
            closes = max(datetime.combine(day, w.end) for w in poi.opening_windows)
            attempt = _settle(start, poi, request)

            if attempt >= closes:
                return None, _failure(
                    "closes_before_arrival", poi, _minutes(attempt - closes),
                    f"Closes {_hhmm(closes)}, you would arrive {_hhmm(attempt)}.",
                )

            return None, _failure(
                "closes_before_arrival", poi, _minutes(attempt + duration - closes),
                f"Closes {_hhmm(closes)}, the visit would end {_hhmm(attempt + duration)}.",
            )
    else:
        arrival_time = _settle(start, poi, request)
        departure_time = arrival_time + duration

    if departure_time > daily_end:
        if arrival_time > ready and arrival_time >= daily_end:
            return None, _failure(
                "opens_after_departure", poi, _minutes(departure_time - daily_end),
                f"{poi.name} is only available from {_hhmm(arrival_time)}, after the day ends at {_hhmm(daily_end)}.",
            )

        return None, _failure(
            "day_window_exceeded", poi, _minutes(departure_time - daily_end),
            f"{poi.name} would end {_hhmm(departure_time)}, after the day ends at {_hhmm(daily_end)}.",
        )

    visit = Visit(
        poi=poi,
        arrival_time=arrival_time,
        departure_time=departure_time,
        travel_time_from_previous=travel_time,
        travel_distance_from_previous=travel_distance,
        waiting_time_minutes=_minutes(arrival_time - ready),
    )

    return visit, None


def rebuild_route_detailed(
    visits: list[Visit],
    request: TripRequest,
    travel_matrix: TravelMatrix,
) -> tuple[Optional[Route], Optional[dict]]:
    """Re-time `visits` in order from the day start; on failure return the first failure."""

    route = Route()
    current_time = datetime.combine(request.start_date, request.daily_start_time)
    previous_poi_id: Optional[str] = None

    for old_visit in visits:
        visit, failure = place_visit(previous_poi_id, current_time, old_visit.poi, request, travel_matrix)

        if visit is None:
            return None, failure

        visit.status = getattr(old_visit, "status", VisitStatus.PLANNED)
        visit.locked = bool(getattr(old_visit, "locked", False) or old_visit.poi.is_locked)
        visit.added_by = getattr(old_visit, "added_by", "planner")
        route.add_visit(visit)

        current_time = visit.departure_time
        previous_poi_id = visit.poi.id

    update_route_totals(route, request.group_size)

    return route, None


def rebuild_route(
    visits: list[Visit],
    request: TripRequest,
    travel_matrix: TravelMatrix,
) -> Optional[Route]:
    route, _ = rebuild_route_detailed(visits, request, travel_matrix)
    return route


# route totals

def update_route_totals(route: Route, group_size: int = 1) -> None:
    route.total_cost = sum(
        visit.poi.entry_cost * max(1, group_size)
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


# insertion positions

def generate_insertion_positions(
    route: Route,
) -> list[int]:
    return list(
        range(
            len(route.visits) + 1
        )
    )


# try insertion

def try_insertion(
    route: Route,
    candidate: POI,
    position: int,
    request: TripRequest,
    travel_matrix: TravelMatrix,
    weights: Optional[ScoringWeights] = None,
    config: Optional[ScoringConfig] = None,
) -> tuple[Optional[Route], float]:
    if route.contains(candidate.id):
        return None, float("-inf")

    # copy existing visits

    new_visits = list(route.visits)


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

    # rebuild entire route

    rebuilt_route = rebuild_route(
        new_visits,
        request,
        travel_matrix,
    )

    if rebuilt_route is None:
        return None, float("-inf")

    # budget check

    if (
        request.budget is not None
        and rebuilt_route.total_cost > request.budget
    ):
        return None, float("-inf")


    candidate_valid, _, violations = check_candidate(
        route,
        candidate,
        request,
        travel_matrix,
    )

    if not candidate_valid:
        return None, float("-inf")

    # calculate improvement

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


# find best insertion

def find_best_insertion(
    route: Route,
    candidate: POI,
    request: TripRequest,
    travel_matrix: TravelMatrix,
    weights: Optional[ScoringWeights] = None,
    config: Optional[ScoringConfig] = None,
) -> tuple[Optional[Route], float, Optional[int]]:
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


# insert best candidate

def insert_best_candidate(
    route: Route,
    candidates: list[POI],
    request: TripRequest,
    travel_matrix: TravelMatrix,
    weights: Optional[ScoringWeights] = None,
    config: Optional[ScoringConfig] = None,
) -> tuple[Route, Optional[POI], float, Optional[int]]:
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