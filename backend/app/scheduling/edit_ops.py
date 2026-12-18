"""Edit primitives on a scheduled itinerary (V1_API_AND_DATA.md sections 2.1 and 8).

Every op works on a copy: apply -> re-time the touched day(s) -> exact reorder of the movable
stops (unless the op fixed the order) -> validate. An op that cannot be done returns
feasible=False with machine-readable violations and the unchanged itinerary; nothing is dropped
silently. Anchors (completed, locked, user-placed) never move during re-optimisation.
"""

from __future__ import annotations

import math
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass, field, replace
from datetime import datetime, time, timedelta
from typing import Callable, ContextManager, Iterator, Optional

from .constraints import party_cost, weather_window_conflict
from .models import POI, Itinerary, Route, TripRequest, Visit, VisitStatus
from .reorder import reorder_exact
from .timeline import is_anchor, is_completed, is_time_pinned, retime_day
from .travel import TravelMatrix

StageHook = Callable[[str], ContextManager[Optional[dict]]]

MIN_STAY_MINUTES = 20
MIN_STAY_FACTOR = 0.5
MAX_STAY_FACTOR = 3.0

FIXES = {
    "closes_before_arrival": ["move_earlier", "remove_stop"],
    "opens_after_departure": ["move_stop", "remove_stop"],
    "day_window_exceeded": ["remove_stop", "set_duration"],
    "seasonal_closure": ["move_stop", "remove_stop"],
    "closed_on_day": ["move_stop", "remove_stop"],
    "anchor_conflict": ["unlock", "remove_stop"],
    "budget_exceeded": ["remove_stop"],
}

OPS = (
    "remove_stop", "insert_stop", "move_stop", "reorder_day", "set_duration", "set_lock",
    "mark_status", "optimise_day", "swap_days", "set_pace", "regenerate_day", "set_stay", "set_arrival",
)


@dataclass
class EditContext:
    itinerary: Itinerary
    pois: dict[str, POI]
    request: TripRequest
    travel_matrix: TravelMatrix
    seed: int = 0
    stage_hook: Optional[StageHook] = None


@dataclass
class EditOutcome:
    itinerary: Itinerary
    changes: list[dict]
    delta: dict
    violations: list[dict]
    warnings: list[str]
    feasible: bool


@dataclass
class InsertionResult:
    route: Route
    day: int
    index: int
    arrival: datetime
    departure: datetime
    extra_minutes: int
    extra_km: float
    extra_cost: float


@dataclass
class ShiftResult:
    route: Route
    changes: list[dict]
    warnings: list[str]
    violations: list[dict]
    feasible: bool


class _Infeasible(Exception):
    def __init__(self, violations: list[dict]):
        super().__init__(violations[0]["message"] if violations else "infeasible")
        self.violations = violations


@dataclass
class _Applied:
    routes: dict[int, Route]
    warnings: list[str] = field(default_factory=list)


@contextmanager
def _stage(hook: Optional[StageHook], name: str) -> Iterator[dict]:
    if hook is None:
        yield {}
        return

    with hook(name) as info:
        yield info if info is not None else {}


# helpers

def day_request(request: TripRequest, day: int) -> TripRequest:
    return replace(
        request,
        start_date=request.start_date + timedelta(days=day - 1),
        number_of_days=1,
        interests=list(request.interests),
        preferred_categories=list(request.preferred_categories),
        must_visit=[],
        weather_windows=list(request.weather_windows),
    )


def violation(
    code: str,
    day: Optional[int],
    poi_id: Optional[str],
    message: str,
    minutes_over: Optional[int] = None,
    fixes: Optional[list[str]] = None,
) -> dict:
    return {
        "code": code,
        "poi_id": poi_id,
        "day": day,
        "minutes_over": minutes_over,
        "message": message,
        "fixes": list(FIXES.get(code, []) if fixes is None else fixes),
    }


def _from_failure(failure: dict, day: int) -> dict:
    return violation(failure["code"], day, failure.get("poi_id"), failure["message"], failure.get("minutes_over"))


def _drive(route: Route) -> int:
    return sum(v.travel_time_from_previous for v in route.visits)


def _find(itinerary: Itinerary, day: int, poi_id: str) -> tuple[Route, int]:
    route = itinerary.daily_routes.get(day)

    if route is None:
        raise _Infeasible([violation("unknown_poi", day, poi_id, f"Day {day} is not part of this trip.", fixes=[])])

    for index, visit in enumerate(route.visits):
        if visit.poi.id == poi_id:
            return route, index

    raise _Infeasible([violation("unknown_poi", day, poi_id, f"{poi_id} is not on day {day}.", fixes=[])])


def _day_of(itinerary: Itinerary, poi_id: str) -> Optional[int]:
    for day, route in itinerary.daily_routes.items():
        if route.contains(poi_id):
            return day

    return None


def _require_day(itinerary: Itinerary, day: Optional[int]) -> int:
    if day is None or day not in itinerary.daily_routes:
        raise _Infeasible([violation("unknown_poi", day, None, f"Day {day} is not part of this trip.", fixes=[])])

    return day


def _anchor_violation(visit: Visit, day: int, action: str) -> dict:
    if is_completed(visit):
        return violation(
            "anchor_conflict", day, visit.poi.id,
            f"{visit.poi.name} is already done and cannot be {action}.", fixes=["mark_status"],
        )

    return violation(
        "anchor_conflict", day, visit.poi.id,
        f"{visit.poi.name} is locked and cannot be {action}. Unlock it first.", fixes=["unlock"],
    )


def _rebuild(ctx: EditContext, day: int, visits: list[Visit], reorder: bool) -> Route:
    """Re-time a day in the given order; optionally re-sequence movable stops. Raises _Infeasible."""

    request = day_request(ctx.request, day)

    with _stage(ctx.stage_hook, "edit.rebuild_day") as info:
        info["day"] = day
        route, failure = retime_day(visits, request, ctx.travel_matrix)

        if reorder and visits:
            candidate = reorder_exact(Route(visits=list(visits)), request, ctx.travel_matrix, anchors=set())
            check, _ = retime_day(candidate.visits, request, ctx.travel_matrix)

            if check is not None and (route is None or _drive(check) < _drive(route)):
                route, failure = check, None

        info["visits"] = len(route.visits) if route is not None else None

    if route is None:
        raise _Infeasible([_from_failure(failure, day)])

    return route


def _trip_cost(itinerary: Itinerary, routes: dict[int, Route]) -> float:
    return sum((routes.get(day) or route).total_cost for day, route in itinerary.daily_routes.items())


def _validate(ctx: EditContext, itinerary: Itinerary, routes: dict[int, Route]) -> tuple[list[dict], list[str]]:
    """Trip-wide checks on the new routes: budget, duplicates, weather windows on pinned stops."""

    violations: list[dict] = []
    warnings: list[str] = []

    with _stage(ctx.stage_hook, "edit.validate") as info:
        merged = {day: routes.get(day, route) for day, route in itinerary.daily_routes.items()}
        seen: dict[str, int] = {}

        for day, route in sorted(merged.items()):
            for visit in route.visits:
                if visit.poi.id in seen:
                    violations.append(violation(
                        "duplicate_poi", day, visit.poi.id,
                        f"{visit.poi.name} is already on day {seen[visit.poi.id]}.", fixes=["remove_stop"],
                    ))

                seen[visit.poi.id] = day

        if ctx.request.budget is not None:
            budget = ctx.request.budget * ctx.request.number_of_days
            cost = _trip_cost(itinerary, routes)

            if cost > budget + 1e-9:
                violations.append(violation(
                    "budget_exceeded", None, None,
                    f"Entry costs would be {cost:g}, over the trip budget of {budget:g}.",
                ))

        for day, route in sorted(routes.items()):
            request = day_request(ctx.request, day)

            for visit in route.visits:
                conflict = weather_window_conflict(visit, request)

                if conflict:
                    warnings.append(f"Day {day}: {conflict}")

        info["violations"] = [v["code"] for v in violations]

    return violations, warnings


# insertion

def _insert_options(
    ctx: EditContext,
    day: int,
    visits: list[Visit],
    new: Visit,
    indices: list[int],
) -> tuple[list[tuple[int, Route]], list[dict]]:
    request = day_request(ctx.request, day)
    options: list[tuple[int, Route]] = []
    failures: list[dict] = []

    for index in indices:
        trial = list(visits)
        trial.insert(index, new)
        route, failure = retime_day(trial, request, ctx.travel_matrix)

        if route is None:
            failures.append(_from_failure(failure, day))
        else:
            options.append((index, route))

    return options, failures


def _closest_failure(failures: list[dict]) -> list[dict]:
    if not failures:
        return []

    return [min(failures, key=lambda v: (v["minutes_over"] is None, v["minutes_over"] or 0, v["poi_id"] or ""))]


def _insertion_result(day: int, index: int, before: Route, after: Route, poi: POI, request: TripRequest) -> InsertionResult:
    visit = after.visits[index]

    return InsertionResult(
        route=after,
        day=day,
        index=index,
        arrival=visit.arrival_time,
        departure=visit.departure_time,
        extra_minutes=_drive(after) - _drive(before),
        extra_km=round(after.total_distance_km - before.total_distance_km, 2),
        extra_cost=party_cost(poi, request),
    )


def try_insert_in_day(
    ctx: EditContext,
    day: int,
    poi: POI,
    position: str = "best",
    index: Optional[int] = None,
) -> Optional[InsertionResult]:
    """Feasible insertion of `poi` into `day` (lowest added drive time for "best"), or None.

    Does not change ctx.itinerary. Used by the suggestion engine as its feasibility check.
    """

    result, _ = _try_insert(ctx, ctx.itinerary, day, poi, position, index, added_by="user")
    return result


def _try_insert(
    ctx: EditContext,
    itinerary: Itinerary,
    day: int,
    poi: POI,
    position: str,
    index: Optional[int],
    added_by: str,
) -> tuple[Optional[InsertionResult], list[dict]]:
    route = itinerary.daily_routes.get(day)

    if route is None:
        return None, [violation("unknown_poi", day, poi.id, f"Day {day} is not part of this trip.", fixes=[])]

    if _day_of(itinerary, poi.id) is not None:
        return None, [violation("duplicate_poi", day, poi.id, f"{poi.name} is already in the trip.", fixes=[])]

    request = day_request(ctx.request, day)
    new = Visit(poi=poi, arrival_time=datetime.combine(request.start_date, request.daily_start_time),
                departure_time=datetime.combine(request.start_date, request.daily_start_time), added_by=added_by)

    if position == "index":
        if index is None or not 0 <= index <= len(route.visits):
            return None, [violation("unknown_poi", day, poi.id, f"Position {index} is not valid on day {day}.", fixes=[])]

        indices = [index]
    else:
        indices = list(range(len(route.visits) + 1))

    before, _ = retime_day(route.visits, request, ctx.travel_matrix)
    before = before or route
    options, failures = _insert_options(ctx, day, route.visits, new, indices)

    if ctx.request.budget is not None:
        budget = ctx.request.budget * ctx.request.number_of_days
        affordable = [(i, r) for i, r in options if _trip_cost(itinerary, {day: r}) <= budget + 1e-9]

        if options and not affordable:
            cost = _trip_cost(itinerary, {day: options[0][1]})
            return None, [violation(
                "budget_exceeded", day, poi.id,
                f"Adding {poi.name} would bring entry costs to {cost:g}, over the trip budget of {budget:g}.",
            )]

        options = affordable

    if not options:
        return None, _closest_failure(failures)

    chosen_index, chosen = min(options, key=lambda option: (_drive(option[1]), option[0]))
    return _insertion_result(day, chosen_index, before, chosen, poi, request), []


# ops

def _op_remove_stop(ctx: EditContext, itinerary: Itinerary, op: dict) -> _Applied:
    day = _require_day(itinerary, op.get("day"))
    route, index = _find(itinerary, day, op.get("poi_id"))
    visit = route.visits[index]

    if is_time_pinned(visit):
        raise _Infeasible([_anchor_violation(visit, day, "removed")])

    rest = [v for i, v in enumerate(route.visits) if i != index]
    warnings = []

    if visit.poi.is_mandatory:
        warnings.append(f"{visit.poi.name} was a must-visit place.")

    return _Applied({day: _rebuild(ctx, day, rest, reorder=True)}, warnings)


def _poi_for(ctx: EditContext, itinerary: Itinerary, poi_id: Optional[str], day: Optional[int]) -> POI:
    poi = ctx.pois.get(poi_id) if poi_id else None

    if poi is None:
        raise _Infeasible([violation("unknown_poi", day, poi_id, f"{poi_id} is not a verified place in this plan's pool.", fixes=[])])

    return poi


def _op_insert_stop(ctx: EditContext, itinerary: Itinerary, op: dict) -> _Applied:
    day = _require_day(itinerary, op.get("day"))
    poi = _poi_for(ctx, itinerary, op.get("poi_id"), day)
    position = op.get("position") or "best"
    result, violations = _try_insert(ctx, itinerary, day, poi, position, op.get("index"), added_by="user")

    if result is None:
        raise _Infeasible(violations)

    route = result.route

    if position != "index":
        route = _rebuild(ctx, day, route.visits, reorder=True)

    return _Applied({day: route})


def _op_move_stop(ctx: EditContext, itinerary: Itinerary, op: dict) -> _Applied:
    day = _require_day(itinerary, op.get("day"))
    to_day = _require_day(itinerary, op.get("to_day", day))
    route, index = _find(itinerary, day, op.get("poi_id"))
    visit = route.visits[index]

    if is_time_pinned(visit):
        raise _Infeasible([_anchor_violation(visit, day, "moved")])

    rest = [v for i, v in enumerate(route.visits) if i != index]
    moved = replace(visit, added_by="user")
    to_index = op.get("to_index")
    target = rest if to_day == day else list(itinerary.daily_routes[to_day].visits)

    if to_index is None:
        stripped = deepcopy(itinerary)
        stripped.daily_routes[day] = Route(visits=rest)
        stripped.daily_routes[to_day] = Route(visits=target)
        result, violations = _try_insert(ctx, stripped, to_day, visit.poi, "best", None, added_by="user")

        if result is None:
            raise _Infeasible(violations)

        target_route = _rebuild(ctx, to_day, result.route.visits, reorder=True)
    else:
        if not 0 <= to_index <= len(target):
            raise _Infeasible([violation("unknown_poi", to_day, visit.poi.id, f"Position {to_index} is not valid on day {to_day}.", fixes=[])])

        ordered = list(target)
        ordered.insert(to_index, moved)
        target_route = _rebuild(ctx, to_day, ordered, reorder=False)

    if to_day == day:
        return _Applied({day: target_route})

    return _Applied({day: _rebuild(ctx, day, rest, reorder=True), to_day: target_route})


def _op_reorder_day(ctx: EditContext, itinerary: Itinerary, op: dict) -> _Applied:
    day = _require_day(itinerary, op.get("day"))
    route = itinerary.daily_routes[day]
    order = list(op.get("order") or [])
    current = route.poi_ids()

    if sorted(order) != sorted(current):
        unknown = [p for p in order if p not in current]
        raise _Infeasible([violation(
            "unknown_poi", day, unknown[0] if unknown else None,
            f"The new order must list exactly the {len(current)} stops of day {day}.", fixes=[],
        )])

    by_id = {v.poi.id: v for v in route.visits}

    for index, visit in enumerate(route.visits):
        if is_time_pinned(visit) and order[index] != visit.poi.id:
            raise _Infeasible([_anchor_violation(visit, day, "moved")])

    visits = [
        by_id[p] if by_id[p].poi.id == current[i] else replace(by_id[p], added_by="user")
        for i, p in enumerate(order)
    ]

    return _Applied({day: _rebuild(ctx, day, visits, reorder=False)})


def stay_bounds(default_minutes: int) -> tuple[int, int]:
    """[min_stay, max_stay] for a place whose default visit is `default_minutes` (F1.4)."""

    return max(MIN_STAY_MINUTES, math.ceil(MIN_STAY_FACTOR * default_minutes)), int(MAX_STAY_FACTOR * default_minutes)


def _op_set_duration(ctx: EditContext, itinerary: Itinerary, op: dict) -> _Applied:
    day = _require_day(itinerary, op.get("day"))
    route, index = _find(itinerary, day, op.get("poi_id"))
    visit = route.visits[index]
    minutes = op.get("minutes")

    if is_completed(visit):
        raise _Infeasible([_anchor_violation(visit, day, "changed")])

    default = (ctx.pois.get(visit.poi.id) or visit.poi).visit_duration_minutes
    low, high = stay_bounds(default)

    if not isinstance(minutes, int) or not low <= minutes <= high:
        raise _Infeasible([violation(
            "duration_out_of_range", day, visit.poi.id,
            f"Stay at {visit.poi.name} must be between {low} and {high} min.", fixes=[],
        )])

    visits = list(route.visits)
    visits[index] = replace(visit, poi=replace(visit.poi, visit_duration_minutes=minutes))

    return _Applied({day: _rebuild(ctx, day, visits, reorder=True)})


def _arrival_route(ctx: EditContext, day: int, route: Route, index: int, at: datetime) -> Optional[Route]:
    visits = list(route.visits)
    visit = visits[index]
    stay = visit.visit_duration()
    visits[index] = replace(visit, arrival_time=at, departure_time=at + timedelta(minutes=stay), locked=True)
    try:
        return _rebuild(ctx, day, visits, reorder=False)
    except _Infeasible:
        return None


def _op_set_arrival(ctx: EditContext, itinerary: Itinerary, op: dict) -> _Applied:
    """Pin a stop's arrival at `arrival` (HH:MM) on its day (spec 16 section 5). The day is re-timed around it and
    checked against opening hours, the day's windows and travel times; when the time does not work, the violation
    names the nearest time that does (5-minute steps, up to 3 hours either way)."""
    day = _require_day(itinerary, op.get("day"))
    route, index = _find(itinerary, day, op.get("poi_id"))
    visit = route.visits[index]

    if is_completed(visit):
        raise _Infeasible([_anchor_violation(visit, day, "changed")])

    try:
        hh, mm = (int(x) for x in str(op.get("arrival") or "").split(":"))
        at = datetime.combine(visit.arrival_time.date(), time(hh, mm))
    except ValueError:
        raise _Infeasible([violation("bad_time", day, visit.poi.id, "Give the arrival as HH:MM.", fixes=[])])

    rebuilt = _arrival_route(ctx, day, route, index, at)

    if rebuilt is not None:
        return _Applied({day: rebuilt})

    for step in range(1, 37):
        for sign in (1, -1):
            other = at + timedelta(minutes=5 * step * sign)
            if other.date() == at.date() and _arrival_route(ctx, day, route, index, other) is not None:
                v = violation("arrival_not_possible", day, visit.poi.id,
                              f"{visit.poi.name} cannot start at {at:%H:%M}. Nearest time that works: {other:%H:%M}.",
                              fixes=["set_arrival"])
                v["suggested_arrival"] = other.strftime("%H:%M")
                raise _Infeasible([v])

    raise _Infeasible([violation("arrival_not_possible", day, visit.poi.id,
                                 f"{visit.poi.name} cannot start at {at:%H:%M}, and no time within 3 hours works.",
                                 fixes=["remove_stop"])])


def _op_set_lock(ctx: EditContext, itinerary: Itinerary, op: dict) -> _Applied:
    day = _require_day(itinerary, op.get("day"))
    route, index = _find(itinerary, day, op.get("poi_id"))
    visits = list(route.visits)
    visits[index] = replace(visits[index], locked=bool(op.get("locked", True)))

    return _Applied({day: _rebuild(ctx, day, visits, reorder=False)})


def _op_mark_status(ctx: EditContext, itinerary: Itinerary, op: dict) -> _Applied:
    day = _require_day(itinerary, op.get("day"))
    route, index = _find(itinerary, day, op.get("poi_id"))
    status = op.get("status")
    visits = list(route.visits)

    if status == "skipped":
        visits.pop(index)
        return _Applied({day: _rebuild(ctx, day, visits, reorder=False)})

    if status not in ("completed", "planned"):
        raise _Infeasible([violation("unknown_poi", day, route.visits[index].poi.id, f"Unknown status {status!r}.", fixes=[])])

    visits[index] = replace(visits[index], status=VisitStatus(status))

    return _Applied({day: _rebuild(ctx, day, visits, reorder=False)})


def _op_optimise_day(ctx: EditContext, itinerary: Itinerary, op: dict) -> _Applied:
    day = _require_day(itinerary, op.get("day"))
    route = itinerary.daily_routes[day]
    before, _ = retime_day(route.visits, day_request(ctx.request, day), ctx.travel_matrix)
    after = _rebuild(ctx, day, route.visits, reorder=True)
    saved = _drive(before) - _drive(after) if before is not None else 0

    return _Applied({day: after}, [f"Saves {saved} min driving." if saved > 0 else "Already the best order."])


def _shift_date(visit: Visit, days: int) -> Visit:
    if not days:
        return visit

    delta = timedelta(days=days)
    return replace(visit, arrival_time=visit.arrival_time + delta, departure_time=visit.departure_time + delta)


def _op_swap_days(ctx: EditContext, itinerary: Itinerary, op: dict) -> _Applied:
    day = _require_day(itinerary, op.get("day"))
    other = _require_day(itinerary, op.get("other_day"))

    for d in (day, other):
        for visit in itinerary.daily_routes[d].visits:
            if is_completed(visit):
                raise _Infeasible([_anchor_violation(visit, d, "moved to another day")])

    routes: dict[int, Route] = {}
    violations: list[dict] = []

    for source, target in ((day, other), (other, day)):
        visits = [_shift_date(v, target - source) for v in itinerary.daily_routes[source].visits]

        try:
            routes[target] = _rebuild(ctx, target, visits, reorder=False)
        except _Infeasible:
            try:
                routes[target] = _rebuild(ctx, target, visits, reorder=True)
            except _Infeasible as e:
                violations.extend(e.violations)

    if violations:
        raise _Infeasible(violations)

    return _Applied(routes)


def _value(poi: POI) -> float:
    return float(poi.preference_score or 0.0)


def _fill(ctx: EditContext, itinerary: Itinerary, day: int, route: Route, target: Optional[int]) -> tuple[Route, int]:
    """Greedy fill from the pool: best (value - added hours of driving), then poi_id. Returns (route, added)."""

    added = 0
    working = deepcopy(itinerary)
    working.daily_routes[day] = route
    used = {v.poi.id for r in working.daily_routes.values() for v in r.visits}
    pool = sorted((p for pid, p in ctx.pois.items() if pid not in used), key=lambda p: p.id)

    while target is None or len(route.visits) < target:
        best: Optional[tuple[tuple, InsertionResult]] = None

        for poi in pool:
            if poi.id in used:
                continue

            result, _ = _try_insert(ctx, working, day, poi, "best", None, added_by="planner")

            if result is None:
                continue

            key = (-(_value(poi) - result.extra_minutes / 60.0), result.extra_minutes, poi.id)

            if best is None or key < best[0]:
                best = (key, result)

        if best is None or (target is None and -best[0][0] <= 0):
            break

        route = best[1].route
        working.daily_routes[day] = route
        used.add(route.visits[best[1].index].poi.id)
        added += 1

    return route, added


def _op_set_pace(ctx: EditContext, itinerary: Itinerary, op: dict) -> _Applied:
    day = _require_day(itinerary, op.get("day"))
    target = op.get("stops_per_day")

    if not isinstance(target, int) or target < 1:
        raise _Infeasible([violation("unknown_poi", day, None, "stops_per_day must be a positive whole number.", fixes=[])])

    route = itinerary.daily_routes[day]
    visits = list(route.visits)
    warnings: list[str] = []

    while len(visits) > target:
        removable = [v for v in visits if not is_anchor(v) and not v.poi.is_mandatory]

        if not removable:
            warnings.append(f"Day {day} keeps {len(visits)} stops: the rest are locked, done, placed by you or must-visits.")
            break

        drop = min(removable, key=lambda v: (_value(v.poi), -v.travel_time_from_previous, v.poi.id))
        visits = [v for v in visits if v.poi.id != drop.poi.id]

    rebuilt = _rebuild(ctx, day, visits, reorder=True)

    if len(rebuilt.visits) < target:
        rebuilt, _ = _fill(ctx, itinerary, day, rebuilt, target)

        if len(rebuilt.visits) < target:
            warnings.append(f"Only {len(rebuilt.visits)} stops fit on day {day}.")

        rebuilt = _rebuild(ctx, day, rebuilt.visits, reorder=True)

    return _Applied({day: rebuilt}, warnings)


def _op_regenerate_day(ctx: EditContext, itinerary: Itinerary, op: dict) -> _Applied:
    day = _require_day(itinerary, op.get("day"))
    route = itinerary.daily_routes[day]
    kept = [v for v in route.visits if is_anchor(v) or v.poi.is_mandatory]
    target = max(len(route.visits), 1)
    base = _rebuild(ctx, day, kept, reorder=False)
    rebuilt, _ = _fill(ctx, itinerary, day, base, target)
    rebuilt = _rebuild(ctx, day, rebuilt.visits, reorder=True)
    warnings = [] if len(rebuilt.visits) >= target else [f"Only {len(rebuilt.visits)} stops fit on day {day}."]

    return _Applied({day: rebuilt}, warnings)


HANDLERS = {
    "remove_stop": _op_remove_stop,
    "insert_stop": _op_insert_stop,
    "move_stop": _op_move_stop,
    "reorder_day": _op_reorder_day,
    "set_duration": _op_set_duration,
    "set_stay": _op_set_duration,  # spec 16 name for the same edit
    "set_arrival": _op_set_arrival,
    "set_lock": _op_set_lock,
    "mark_status": _op_mark_status,
    "optimise_day": _op_optimise_day,
    "swap_days": _op_swap_days,
    "set_pace": _op_set_pace,
    "regenerate_day": _op_regenerate_day,
}


# diff

def _hhmm(value: datetime) -> str:
    return value.strftime("%H:%M")


def diff_changes(before: Itinerary, after: Itinerary) -> list[dict]:
    """removed / added / moved (day) / retimed / resized / locked / status, in day order."""

    def index(itinerary: Itinerary) -> dict[str, tuple[int, Visit]]:
        return {v.poi.id: (d, v) for d, r in sorted(itinerary.daily_routes.items()) for v in r.visits}

    old, new = index(before), index(after)
    changes: list[dict] = []

    def change(action, day, visit, frm=None, to=None, detail=""):
        changes.append({"action": action, "day": day, "poi_id": visit.poi.id, "name": visit.poi.name,
                        "from": frm, "to": to, "detail": detail})

    for poi_id, (day, visit) in old.items():
        if poi_id not in new:
            change("removed", day, visit, _hhmm(visit.arrival_time), None)

    for poi_id, (day, visit) in new.items():
        if poi_id not in old:
            change("added", day, visit, None, _hhmm(visit.arrival_time))
            continue

        old_day, previous = old[poi_id]

        if old_day != day:
            change("moved", day, visit, _hhmm(previous.arrival_time), _hhmm(visit.arrival_time), f"Day {old_day} to day {day}")
        elif visit.arrival_time != previous.arrival_time:
            change("retimed", day, visit, _hhmm(previous.arrival_time), _hhmm(visit.arrival_time))

        if visit.visit_duration() != previous.visit_duration():
            change("resized", day, visit, None, None, f"{previous.visit_duration()} to {visit.visit_duration()} min")

        if bool(visit.locked) != bool(previous.locked):
            change("locked", day, visit, None, None, "locked" if visit.locked else "unlocked")

        if visit.status != previous.status:
            change("status", day, visit, None, None, visit.status.value)

    order = {"removed": 0, "added": 1, "moved": 2, "retimed": 3, "resized": 4, "locked": 5, "status": 6}
    changes.sort(key=lambda c: (c["day"], order[c["action"]], c["poi_id"]))
    return changes


def _totals(itinerary: Itinerary) -> dict:
    routes = itinerary.daily_routes.values()

    return {
        "travel_minutes": sum(r.total_travel_time_minutes for r in routes),
        "travel_km": sum(r.total_distance_km for r in routes),
        "cost": sum(r.total_cost for r in routes),
        "score": sum(r.score for r in routes),
        "visits": sum(len(r.visits) for r in routes),
    }


def _delta(before: Itinerary, after: Itinerary) -> dict:
    old, new = _totals(before), _totals(after)

    return {
        "travel_minutes": new["travel_minutes"] - old["travel_minutes"],
        "travel_km": round(new["travel_km"] - old["travel_km"], 2),
        "cost": round(new["cost"] - old["cost"], 2),
        "score": round(new["score"] - old["score"], 4),
        "visits": new["visits"] - old["visits"],
    }


def _recalculate(itinerary: Itinerary) -> None:
    from .scoring import calculate_route_score

    for route in itinerary.daily_routes.values():
        route.score = calculate_route_score(route)

    itinerary.total_cost = sum(r.total_cost for r in itinerary.daily_routes.values())
    itinerary.total_distance_km = sum(r.total_distance_km for r in itinerary.daily_routes.values())
    itinerary.total_travel_time_minutes = sum(r.total_travel_time_minutes for r in itinerary.daily_routes.values())
    itinerary.score = sum(r.score for r in itinerary.daily_routes.values())


# entry point

def apply_edit(ctx: EditContext, op: dict) -> EditOutcome:
    """Apply one edit op (V1_API_AND_DATA.md 2.1) to a copy of ctx.itinerary."""

    name = op.get("op")
    original = ctx.itinerary

    with _stage(ctx.stage_hook, "edit.apply") as info:
        info["op"] = name

        if name not in HANDLERS:
            outcome = EditOutcome(original, [], _delta(original, original), [
                violation("unknown_op", op.get("day"), op.get("poi_id"), f"Unknown edit op {name!r}.", fixes=[])
            ], [], False)
            info["feasible"] = False
            return outcome

        working = deepcopy(original)

        try:
            applied = HANDLERS[name](ctx, working, op)
            violations, warnings = _validate(ctx, working, applied.routes)
        except _Infeasible as e:
            info["feasible"] = False
            info["violations"] = [v["code"] for v in e.violations]
            return EditOutcome(original, [], _delta(original, original), e.violations, [], False)

        if violations:
            info["feasible"] = False
            info["violations"] = [v["code"] for v in violations]
            return EditOutcome(original, [], _delta(original, original), violations, [], False)

        for day, route in applied.routes.items():
            working.daily_routes[day] = route

        _recalculate(working)
        changes = diff_changes(original, working)
        info["feasible"] = True
        info["changes"] = len(changes)

        return EditOutcome(working, changes, _delta(original, working), [], applied.warnings + warnings, True)


# delay

def shift_for_delay(
    route: Route,
    request: TripRequest,
    matrix: TravelMatrix,
    minutes: int,
    since: Optional[datetime],
) -> ShiftResult:
    """Shift the rest of the day by `minutes` from `since` (KNOWN_ISSUES #19).

    Visits that ended by `since` (or are completed) keep their times; a visit in progress ends
    `minutes` later; the next visit starts no earlier than its old arrival + `minutes` and the rest
    follow (absorbing waiting time where they can). If the day no longer fits, the movable stop
    with the lowest value is dropped (one at a time) and reported. `request` is the day's request.
    """

    visits = list(route.visits)
    frozen: list[Visit] = []
    rest: list[Visit] = []

    for visit in visits:
        done = is_completed(visit) or (since is not None and visit.departure_time <= since)

        if done and not rest:
            frozen.append(replace(visit, status=VisitStatus.COMPLETED))
        elif since is not None and visit.arrival_time <= since < visit.departure_time and not rest:
            frozen.append(replace(
                visit, status=VisitStatus.COMPLETED,
                departure_time=visit.departure_time + timedelta(minutes=minutes),
            ))
        else:
            rest.append(visit)

    statuses = {v.poi.id: v.status for v in visits}
    in_progress = any(f.departure_time != v.departure_time for f, v in zip(frozen, visits))
    warnings: list[str] = []
    dropped: list[Visit] = []

    def attempt(remaining: list[Visit]) -> tuple[Optional[Route], Optional[dict]]:
        not_before = {}

        if remaining and not in_progress:
            first = remaining[0]
            not_before[first.poi.id] = first.arrival_time + timedelta(minutes=minutes)

        return retime_day(frozen + remaining, request, matrix, not_before=not_before)

    shifted, failure = attempt(rest)

    while shifted is None:
        movable = [v for v in rest if not is_anchor(v) and not v.poi.is_mandatory]
        options = []

        for visit in movable:
            trial = [v for v in rest if v.poi.id != visit.poi.id]
            route_try, _ = attempt(trial)
            options.append((route_try is None, _value(visit.poi), -rest.index(visit), visit.poi.id, visit))

        if not options:
            break

        _, _, _, _, drop = min(options, key=lambda o: o[:4])
        rest = [v for v in rest if v.poi.id != drop.poi.id]
        dropped.append(drop)
        warnings.append(f"{drop.poi.name} no longer fits after the {minutes} min delay and was dropped.")
        shifted, failure = attempt(rest)

    if shifted is None:
        return ShiftResult(route, [], warnings, [_from_failure(failure, 1)], False)

    for visit in shifted.visits:
        visit.status = statuses.get(visit.poi.id, visit.status)

    before = Itinerary(trip_request=request, daily_routes={1: route})
    after = Itinerary(trip_request=request, daily_routes={1: shifted})

    return ShiftResult(shifted, diff_changes(before, after), warnings, [], True)


__all__ = [
    "EditContext",
    "EditOutcome",
    "InsertionResult",
    "OPS",
    "ShiftResult",
    "apply_edit",
    "day_request",
    "diff_changes",
    "reorder_exact",
    "shift_for_delay",
    "stay_bounds",
    "try_insert_in_day",
]
