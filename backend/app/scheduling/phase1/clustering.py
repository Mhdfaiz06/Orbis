"""
Cluster-first day assignment for multi-day trips.

Places are split into one group per day with capacitated k-medoids on
the travel matrix (minutes, both directions averaged), so each day
covers one compact area and no day gets far more places than the
others. Deterministic: farthest-first seeding, ties broken by POI id.
"""

from __future__ import annotations

import math
from typing import Optional, Sequence

from ..models import POI
from ..travel import TravelMatrix, haversine_distance

# Refinement rounds of assign -> update medoids.
MAX_ROUNDS = 8


def travel_minutes(matrix: TravelMatrix, a: POI, b: POI) -> float:
    """Symmetric travel time; straight line at 30 km/h if the matrix lacks the pair."""

    if a.id == b.id:
        return 0.0

    there, back = matrix.get((a.id, b.id)), matrix.get((b.id, a.id))

    if there is not None and back is not None:
        minutes = lambda info: info["travel_time_minutes"] if isinstance(info, dict) else info.travel_time_minutes
        return (minutes(there) + minutes(back)) / 2

    km = haversine_distance(a.location.latitude, a.location.longitude, b.location.latitude, b.location.longitude)
    return km * 2.0


def cluster_by_day(
    pois: Sequence[POI],
    days: int,
    matrix: TravelMatrix,
    capacity: Optional[int] = None,
) -> list[list[POI]]:
    """Return `days` groups of POIs (each at most `capacity`, default ceil(n/days)+1)."""

    pois = sorted(pois, key=lambda p: p.id)

    if days <= 1:
        return [list(pois)]

    if len(pois) <= days:
        return [[p] for p in pois] + [[] for _ in range(days - len(pois))]

    capacity = capacity or math.ceil(len(pois) / days) + 1
    dist = {(a.id, b.id): travel_minutes(matrix, a, b) for a in pois for b in pois}

    # Multi-start: every place as the first seed (then farthest-first);
    # keep the grouping with the lowest total travel to its medoids.
    best: tuple[float, list[list[POI]]] = (math.inf, [])

    for first in pois:
        medoids = [first]

        while len(medoids) < days:
            medoids.append(max(
                (p for p in pois if p not in medoids),
                key=lambda p: (min(dist[(p.id, m.id)] for m in medoids), p.id),
            ))

        groups = _refine(pois, medoids, dist, capacity)
        cost = sum(dist[(p.id, _medoid(g, dist).id)] for g in groups for p in g)

        if cost < best[0]:
            best = (cost, groups)

    return best[1]


def _medoid(group: list[POI], dist: dict) -> POI:
    return min(group, key=lambda c: (sum(dist[(c.id, q.id)] for q in group), c.id))


def _refine(pois: list[POI], medoids: list[POI], dist: dict, capacity: int) -> list[list[POI]]:
    """Alternate capacitated assignment and medoid update until stable."""

    groups: list[list[POI]] = []

    for _ in range(MAX_ROUNDS):
        # Regret order: places that lose most by missing their nearest group go first.
        def regret(p: POI) -> tuple:
            d = sorted(dist[(p.id, m.id)] for m in medoids)
            return (-(d[1] - d[0]) if len(d) > 1 else 0.0, p.id)

        groups = [[] for _ in medoids]

        for poi in sorted(pois, key=regret):
            for _, i in sorted((dist[(poi.id, m.id)], i) for i, m in enumerate(medoids)):
                if len(groups[i]) < capacity:
                    groups[i].append(poi)
                    break

        new = [_medoid(g, dist) if g else medoids[i] for i, g in enumerate(groups)]

        if [m.id for m in new] == [m.id for m in medoids]:
            break

        medoids = new

    return groups


# A leftover joins a day only if one of its stops is this close (minutes).
MAX_DETOUR_MINUTES = 40

# nearest_day() result for a place that is too far from every day.
TOO_FAR = -1


def nearest_day(poi: POI, routes: dict, matrix: TravelMatrix, max_minutes: Optional[float] = None) -> Optional[int]:
    """
    Day whose scheduled stops are closest to `poi`; None if every day is
    empty, TOO_FAR if the closest stop is more than max_minutes away.
    """

    options = [
        (min(travel_minutes(matrix, v.poi, poi) for v in route.visits), day)
        for day, route in routes.items()
        if route.visits
    ]

    if not options:
        return None

    minutes, day = min(options)
    return TOO_FAR if max_minutes is not None and minutes > max_minutes else day
