"""Cluster-first day assignment (backend/app/scheduling/phase1/clustering.py)."""

from datetime import date, time

from backend.app.scheduling import schedule_trip
from backend.app.scheduling.models import POI, Location, POIType, TimeWindow, TripRequest
from backend.app.scheduling.phase1.clustering import TOO_FAR, cluster_by_day, nearest_day
from backend.app.scheduling.travel import build_travel_matrix


def poi(poi_id, lat, lon, minutes=45, score=7.0):
    return POI(
        id=poi_id,
        name=poi_id,
        location=Location(latitude=lat, longitude=lon),
        poi_type=POIType.VIEWPOINT,
        visit_duration_minutes=minutes,
        opening_windows=[TimeWindow(time(8), time(19))],
        entry_cost=0.0,
        preference_score=score,
    )


# Three towns ~25-30 km apart, 6 places each (about 1 km spread inside a town).
TOWNS = {"n": (10.25, 77.06), "e": (10.09, 77.30), "s": (9.90, 77.06)}
PLACES = [poi(f"{t}{i}", lat + i * 0.004, lon + (i % 2) * 0.004) for t, (lat, lon) in TOWNS.items() for i in range(6)]


def test_clusters_follow_geography_and_capacity():
    matrix = build_travel_matrix(PLACES)
    groups = cluster_by_day(PLACES, 3, matrix)

    assert sorted(len(g) for g in groups) == [6, 6, 6]
    # Each group is exactly one town.
    assert sorted({p.id[0] for p in g}.pop() for g in groups if len({p.id[0] for p in g}) == 1) == ["e", "n", "s"]


def test_clustering_is_deterministic_and_order_independent():
    matrix = build_travel_matrix(PLACES)
    first = cluster_by_day(PLACES, 3, matrix)
    again = cluster_by_day(list(reversed(PLACES)), 3, matrix)

    assert [[p.id for p in g] for g in first] == [[p.id for p in g] for g in again]


def test_capacity_is_respected():
    matrix = build_travel_matrix(PLACES)
    groups = cluster_by_day(PLACES, 2, matrix, capacity=10)

    assert all(len(g) <= 10 for g in groups) and sum(len(g) for g in groups) == len(PLACES)


def test_single_day_and_tiny_inputs():
    matrix = build_travel_matrix(PLACES[:2])

    assert [[p.id for p in g] for g in cluster_by_day(PLACES, 1, matrix)] == [sorted(p.id for p in PLACES)]
    assert [len(g) for g in cluster_by_day(PLACES[:2], 3, matrix)] == [1, 1, 0]


def test_nearest_day_respects_the_detour_limit():
    from backend.app.scheduling.models import Route, Visit
    from datetime import datetime

    matrix = build_travel_matrix(PLACES)
    visit = lambda p: Visit(poi=p, arrival_time=datetime(2026, 11, 3, 9), departure_time=datetime(2026, 11, 3, 10))
    routes = {1: Route(visits=[visit(PLACES[0])]), 2: Route(visits=[visit(PLACES[6])])}

    assert nearest_day(PLACES[1], routes, matrix) == 1
    assert nearest_day(PLACES[7], routes, matrix) == 2
    assert nearest_day(PLACES[13], routes, matrix, max_minutes=20) == TOO_FAR
    assert nearest_day(PLACES[1], {1: Route()}, matrix) is None


def test_three_day_trip_gets_one_town_per_day():
    request = TripRequest(
        destination="x", start_date=date(2026, 11, 3), number_of_days=3, budget=1000,
        daily_start_time=time(9), daily_end_time=time(18), return_to_start=False,
    )

    result = schedule_trip(PLACES, request)
    towns = {d: {v.poi.id[0] for v in r.visits} for d, r in result.itinerary.daily_routes.items()}
    counts = [len(r.visits) for r in result.itinerary.daily_routes.values()]

    assert result.feasible, result.violations
    assert all(len(t) == 1 for t in towns.values()), towns
    assert max(counts) - min(counts) <= 2, counts
