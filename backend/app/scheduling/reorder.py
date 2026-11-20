from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from .models import Route, TripRequest, Visit
from .phase2.local_search import local_search
from .timeline import day_start, is_anchor, retime_day, step
from .travel import TravelMatrix

EXACT_LIMIT = 9


@dataclass(frozen=True)
class _Label:
    clock: datetime
    drive: int
    order: tuple[int, ...]


def _drive(route: Route) -> int:
    return sum(v.travel_time_from_previous for v in route.visits)


def _run_fixed(
    visits: list[Visit],
    positions: range,
    previous: Optional[str],
    clock: datetime,
    request: TripRequest,
    matrix: TravelMatrix,
) -> Optional[tuple[Optional[str], datetime, int]]:
    """Time the fixed visits at `positions` (in order); None if one fails."""

    drive = 0

    for index in positions:
        visit, _ = step(previous, clock, visits[index], request, matrix)

        if visit is None:
            return None

        drive += visit.travel_time_from_previous
        clock = visit.departure_time
        previous = visit.poi.id

    return previous, clock, drive


def _exact(
    visits: list[Visit],
    fixed: set[int],
    request: TripRequest,
    matrix: TravelMatrix,
    bound: Optional[int],
) -> Optional[list[Visit]]:
    """Held-Karp with (departure time, drive) Pareto labels over the movable positions."""

    n = len(visits)
    slots = [i for i in range(n) if i not in fixed]
    movable = [visits[i] for i in slots]
    m = len(movable)

    def fixed_between(k: int) -> range:
        # Fixed positions after movable slot k-1 and before slot k (k == m: to the end).
        begin = slots[k - 1] + 1 if k > 0 else 0
        end = slots[k] if k < m else n
        return range(begin, end)

    head = _run_fixed(visits, fixed_between(0), None, day_start(request), request, matrix)

    if head is None:
        return None

    previous0, clock0, drive0 = head
    layer: dict[tuple[int, int], list[_Label]] = {}
    start = {(0, -1): [_Label(clock0, drive0, ())]}
    last_of: dict[tuple[int, int], Optional[str]] = {(0, -1): previous0}

    for k in range(m):
        layer = {}
        last_next: dict[tuple[int, int], Optional[str]] = {}

        for (mask, last), labels in start.items():
            previous = last_of[(mask, last)]

            for c in range(m):
                if mask & (1 << c):
                    continue

                for label in labels:
                    visit, _ = step(previous, label.clock, movable[c], request, matrix)

                    if visit is None:
                        continue

                    tail = _run_fixed(
                        visits, fixed_between(k + 1), visit.poi.id, visit.departure_time, request, matrix
                    )

                    if tail is None:
                        continue

                    after, clock, extra = tail
                    drive = label.drive + visit.travel_time_from_previous + extra

                    if bound is not None and drive > bound:
                        continue

                    key = (mask | (1 << c), c)
                    kept = layer.setdefault(key, [])
                    new = _Label(clock, drive, label.order + (c,))

                    if any(o.clock <= new.clock and o.drive <= new.drive for o in kept):
                        continue

                    kept[:] = [o for o in kept if not (new.clock <= o.clock and new.drive <= o.drive)]
                    kept.append(new)
                    last_next[key] = after

        start, last_of = layer, last_next

        if not start:
            return None

    best = min(
        (label for labels in start.values() for label in labels),
        key=lambda label: (label.drive, label.order),
    )

    order = list(visits)

    for slot, c in zip(slots, best.order):
        order[slot] = movable[c]

    return order


def _local_search_fallback(route: Route, request: TripRequest, matrix: TravelMatrix, anchors: set[str]) -> Route:
    """Above EXACT_LIMIT movable stops: local search, with user-placed anchors held as locked."""

    held = [v for v in route.visits if v.poi.id in anchors and not v.locked]

    for visit in held:
        visit.locked = True

    try:
        result = local_search(route=route, request=request, travel_matrix=matrix)
    finally:
        for visit in held:
            visit.locked = False

    best = result.best_route

    for visit in best.visits:
        if any(visit.poi.id == h.poi.id for h in held):
            visit.locked = False

    return best


def reorder_exact(
    route: Route,
    request: TripRequest,
    matrix: TravelMatrix,
    anchors: set[str],
) -> Route:
    """Best feasible order of a day's movable stops: feasibility first, then total drive time.

    Anchors (`anchors` plus completed, locked and user-placed visits) keep their positions. Up to
    EXACT_LIMIT movable stops this is exact (Held-Karp); above it falls back to local search. The
    result is never worse than the input order: a tie or a failed search returns the input re-timed.
    """

    visits = list(route.visits)
    fixed = {i for i, v in enumerate(visits) if v.poi.id in anchors or is_anchor(v)}
    movable = len(visits) - len(fixed)

    current, _ = retime_day(visits, request, matrix)

    if movable < 2:
        return current if current is not None else route

    bound = _drive(current) if current is not None else None

    if movable > EXACT_LIMIT:
        if current is None:
            return route

        improved = _local_search_fallback(current, request, matrix, anchors | {visits[i].poi.id for i in fixed})
        return improved if _drive(improved) <= bound else current

    order = _exact(visits, fixed, request, matrix, bound)

    if order is None:
        return current if current is not None else route

    best, _ = retime_day(order, request, matrix)

    if best is None:
        return current if current is not None else route

    if current is not None and _drive(best) >= _drive(current):
        return current

    best.score = route.score
    return best


__all__ = ["EXACT_LIMIT", "reorder_exact"]
