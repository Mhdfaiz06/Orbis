from __future__ import annotations

from datetime import datetime, timedelta
from typing import Optional

from .constraints import after_lunch
from .models import POI, Route, TripRequest, Visit, VisitStatus
from .phase1.insertion import place_visit, update_route_totals
from .travel import TravelMatrix, get_travel_info, start_leg


def is_completed(visit: Visit) -> bool:
    return visit.status == VisitStatus.COMPLETED


def is_time_pinned(visit: Visit) -> bool:
    """Completed visits keep their exact times; locked visits keep their arrival."""

    return is_completed(visit) or bool(visit.locked or visit.poi.is_locked)


def is_anchor(visit: Visit) -> bool:
    """Never moved or removed by re-optimisation: completed, locked or placed by the user."""

    return is_time_pinned(visit) or visit.added_by == "user"


def _leg(previous_poi_id: Optional[str], poi: POI, request: TripRequest, matrix: TravelMatrix) -> tuple[int, float]:
    if previous_poi_id is None:
        return start_leg(request, poi.id, matrix)

    info = get_travel_info(matrix, previous_poi_id, poi.id)

    if isinstance(info, dict):
        return info["travel_time_minutes"], info["distance_km"]

    return info.travel_time_minutes, info.distance_km


def _copy_flags(visit: Visit, old: Visit) -> Visit:
    visit.status = old.status
    visit.locked = bool(old.locked or old.poi.is_locked)
    visit.added_by = old.added_by
    return visit


def place_pinned(
    previous_poi_id: Optional[str],
    clock: datetime,
    old: Visit,
    request: TripRequest,
    matrix: TravelMatrix,
) -> tuple[Optional[Visit], Optional[dict]]:
    """Keep a pinned visit's arrival; check that it can still be reached in time."""

    poi = old.poi
    travel, km = _leg(previous_poi_id, poi, request, matrix)
    arrival = old.arrival_time

    if is_completed(old):
        departure = old.departure_time
        ready = arrival
    else:
        departure = arrival + timedelta(minutes=poi.visit_duration_minutes)
        ready = after_lunch(clock, travel, poi.visit_duration_minutes, request)

        if ready > arrival:
            over = int((ready - arrival).total_seconds() // 60)
            return None, {
                "code": "anchor_conflict", "poi_id": poi.id, "minutes_over": over,
                "message": f"{poi.name} is locked at {arrival:%H:%M}; you would arrive {ready:%H:%M}.",
            }

        day_end = datetime.combine(arrival.date(), request.daily_end_time)

        if departure > day_end:
            over = int((departure - day_end).total_seconds() // 60)
            return None, {
                "code": "day_window_exceeded", "poi_id": poi.id, "minutes_over": over,
                "message": f"{poi.name} would end {departure:%H:%M}, after the day ends at {day_end:%H:%M}.",
            }

    visit = Visit(
        poi=poi,
        arrival_time=arrival,
        departure_time=departure,
        travel_time_from_previous=travel,
        travel_distance_from_previous=km,
        waiting_time_minutes=max(0, int((arrival - ready).total_seconds() // 60)),
    )

    return _copy_flags(visit, old), None


def step(
    previous_poi_id: Optional[str],
    clock: datetime,
    old: Visit,
    request: TripRequest,
    matrix: TravelMatrix,
    not_before: Optional[datetime] = None,
) -> tuple[Optional[Visit], Optional[dict]]:
    """Time one visit after `clock` (pinned visits keep their times)."""

    if is_time_pinned(old):
        return place_pinned(previous_poi_id, clock, old, request, matrix)

    visit, failure = place_visit(previous_poi_id, clock, old.poi, request, matrix, not_before=not_before)

    if visit is None:
        return None, failure

    return _copy_flags(visit, old), None


def day_start(request: TripRequest) -> datetime:
    return datetime.combine(request.start_date, request.daily_start_time)


def retime_day(
    visits: list[Visit],
    request: TripRequest,
    matrix: TravelMatrix,
    not_before: Optional[dict[str, datetime]] = None,
) -> tuple[Optional[Route], Optional[dict]]:
    """Re-time a day in the given order. Pinned visits keep their times; returns (route, None) or (None, failure)."""

    route = Route()
    clock = day_start(request)
    previous: Optional[str] = None
    not_before = not_before or {}

    for old in visits:
        visit, failure = step(previous, clock, old, request, matrix, not_before.get(old.poi.id))

        if visit is None:
            return None, failure

        route.add_visit(visit)
        clock = visit.departure_time
        previous = visit.poi.id

    update_route_totals(route, request.group_size)

    return route, None


__all__ = [
    "day_start",
    "is_anchor",
    "is_completed",
    "is_time_pinned",
    "place_pinned",
    "retime_day",
    "step",
]
