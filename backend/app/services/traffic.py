"""Simulator traffic windows applied to travel times (Task Guide 2 v3, PR 1 gap; T8).

The travel matrix has one time per (from, to) pair. A traffic window ({from, to, factor} from runtime.traffic()) slows
the legs that *depart* inside it: their travel_time_minutes is multiplied by the factor and traffic_factor is set.
Only sim mode has windows (live traffic is already in the OSRM times), so live plans are never touched.

Pure functions; the scheduler (scheduling/) is only called, never changed.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Callable, Optional

from ..scheduling.edit_ops import day_request, shift_for_delay
from ..scheduling.models import Itinerary, TravelInfo, VisitStatus

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class TrafficWindow:
    start: datetime
    end: datetime
    factor: float

    def text(self) -> str:
        return f"Traffic x{self.factor:.1f} {self.start:%H:%M}-{self.end:%H:%M}"


@dataclass(frozen=True)
class TrafficLeg:
    """A planned leg that departs inside a traffic window."""

    day: int
    from_id: str
    to_id: str
    to_name: str
    depart: datetime
    base: TravelInfo
    window: TrafficWindow

    @property
    def minutes(self) -> int:
        return scaled(self.base, self.window.factor).travel_time_minutes

    @property
    def extra_minutes(self) -> int:
        return self.minutes - self.base.travel_time_minutes

    def text(self) -> str:
        return f"{self.window.text()} on the way to {self.to_name}"


def parse_windows(rows: list[dict]) -> list[TrafficWindow]:
    """Valid windows that slow traffic (factor > 1); malformed rows are skipped with a log line."""

    out = []

    for row in rows or []:
        try:
            start = datetime.fromisoformat(str(row["from"])).replace(tzinfo=None)
            end = datetime.fromisoformat(str(row["to"])).replace(tzinfo=None)
            factor = float(row["factor"])
        except (KeyError, TypeError, ValueError):
            logger.warning("Ignoring a malformed traffic window: %r", row)
            continue

        if end > start and factor > 1.0:
            out.append(TrafficWindow(start, end, factor))

    return out


def window_at(windows: list[TrafficWindow], at: datetime) -> Optional[TrafficWindow]:
    """The slowest window covering `at` (start inclusive, end exclusive)."""

    covering = [w for w in windows if w.start <= at < w.end]
    return max(covering, key=lambda w: w.factor, default=None)


def scaled(info: TravelInfo, factor: float) -> TravelInfo:
    return replace(info, travel_time_minutes=int(round(info.travel_time_minutes * factor)), traffic_factor=factor)


def legs_in_traffic(itinerary: Itinerary, matrix: dict, windows: list[TrafficWindow],
                    days: Optional[set[int]] = None) -> list[TrafficLeg]:
    """Legs still ahead whose departure falls inside a window, in day and visit order.

    A leg departs when the previous stop ends; the first leg of a day leaves the start point at the day's start time.
    """

    if not windows:
        return []

    request = itinerary.trip_request
    start_id = getattr(request, "start_location_id", None)
    out = []

    for day, route in sorted(itinerary.daily_routes.items()):
        if days is not None and day not in days:
            continue

        day_date = request.start_date + timedelta(days=day - 1)
        previous_id, depart = start_id, datetime.combine(day_date, request.daily_start_time)

        for visit in route.visits:
            info = matrix.get((previous_id, visit.poi.id)) if previous_id is not None else None
            window = window_at(windows, depart)

            if info is not None and window is not None and visit.status not in (VisitStatus.COMPLETED,
                                                                                  VisitStatus.SKIPPED):
                out.append(TrafficLeg(day, previous_id, visit.poi.id, visit.poi.name, depart, info, window))

            previous_id, depart = visit.poi.id, visit.departure_time

    return out


def traffic_matrix(matrix: dict, legs: list[TrafficLeg]) -> dict:
    """A copy of `matrix` with the slowed legs scaled (the stored matrix is never changed)."""

    out = dict(matrix)

    for leg in legs:
        out[(leg.from_id, leg.to_id)] = scaled(leg.base, leg.window.factor)

    return out


def retime_with_traffic(itinerary: Itinerary, matrix: dict, legs: list[TrafficLeg]) -> tuple[dict, list[str]]:
    """Re-time each day that has a slowed leg with the traffic matrix (the scheduler drops a stop that no longer
    fits). Returns ({day: new Route}, warnings); a day that cannot be re-timed keeps its route and gets a warning."""

    slowed = traffic_matrix(matrix, legs)
    routes, warnings = {}, []

    for day in sorted({leg.day for leg in legs}):
        route = itinerary.daily_routes[day]
        result = shift_for_delay(route, day_request(itinerary.trip_request, day), slowed, 0, None)

        if not result.feasible:
            warnings.append(f"Day {day} could not be re-timed for traffic; travel times there are without traffic.")
            continue

        routes[day] = result.route
        warnings += list(result.warnings)

    for leg in legs:
        if leg.day in routes:
            warnings.append(f"{leg.text()}: {leg.base.travel_time_minutes} -> {leg.minutes} min.")

    return routes, warnings


TrafficSource = Callable[[], Optional[list[dict]]]


def read_windows(source: Optional[TrafficSource]) -> tuple[list[TrafficWindow], list[str]]:
    """Windows from the runtime; an unreachable simulator is treated as no traffic plus a warning (never a crash)."""

    if source is None:
        return [], []

    try:
        rows = source()
    except Exception as e:  # SimUnavailable or anything unexpected from the port
        logger.warning("Traffic windows unavailable: %s", e)
        return [], [f"Traffic unavailable ({e}); travel times are without traffic."]

    return parse_windows(rows or []), []
