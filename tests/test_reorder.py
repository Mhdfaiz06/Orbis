from __future__ import annotations

import itertools
import random
from datetime import time

from backend.app.scheduling.edit_ops import day_request
from backend.app.scheduling.models import Route, VisitStatus
from backend.app.scheduling.reorder import EXACT_LIMIT, reorder_exact
from backend.app.scheduling.timeline import retime_day
from tests.v1_scheduler_fixtures import day_route, matrix_for, poi, request, town_pois, visit


def _drive(route) -> int:
    return sum(v.travel_time_from_previous for v in route.visits)


def _random_day(rng: random.Random, n: int):
    pois = [
        poi(
            f"p{i}",
            10.03 + rng.random() * 0.12,
            77.00 + rng.random() * 0.12,
            duration=rng.choice([30, 45, 60, 90]),
            opens=rng.choice([time(8, 0), time(9, 0), time(10, 0), time(14, 0)]),
            closes=rng.choice([time(16, 0), time(17, 0), time(18, 0)]),
        )
        for i in range(n)
    ]
    rng.shuffle(pois)
    return pois


def test_reorder_never_worse_than_input_on_50_random_days():
    rng = random.Random(7)
    req = day_request(request(), 1)
    improved = 0

    for _ in range(50):
        pois = _random_day(rng, rng.randint(3, 7))
        matrix = matrix_for(pois)
        current, _ = retime_day([visit(p) for p in pois], req, matrix)
        result = reorder_exact(current or Route(visits=[visit(p) for p in pois]), req, matrix, anchors=set())
        check, _ = retime_day(result.visits, req, matrix)

        if current is not None:
            assert check is not None
            assert _drive(result) <= _drive(current)
            improved += _drive(result) < _drive(current)

    assert improved > 0


def test_reorder_matches_brute_force_on_small_days():
    rng = random.Random(11)
    req = day_request(request(), 1)

    for _ in range(12):
        pois = _random_day(rng, 5)
        matrix = matrix_for(pois)
        best = None

        for order in itertools.permutations(pois):
            route, _ = retime_day([visit(p) for p in order], req, matrix)

            if route is not None and (best is None or _drive(route) < best):
                best = _drive(route)

        result = reorder_exact(Route(visits=[visit(p) for p in pois]), req, matrix, anchors=set())
        feasible, _ = retime_day(result.visits, req, matrix)

        if best is None:
            continue

        assert feasible is not None
        assert _drive(result) == best


def test_infeasible_input_order_is_made_feasible():
    req = day_request(request(lunch_start=None, lunch_minutes=0), 1)
    early = poi("early", 10.10, 77.06, opens=time(9, 0), closes=time(10, 30))
    late = poi("late", 10.09, 77.07, opens=time(9, 0), closes=time(18, 0))
    matrix = matrix_for([early, late])

    blocked, failure = retime_day([visit(late), visit(early)], req, matrix)
    assert blocked is None and failure["code"] == "closes_before_arrival"

    result = reorder_exact(Route(visits=[visit(late), visit(early)]), req, matrix, anchors=set())
    assert [v.poi.id for v in result.visits] == ["early", "late"]


def test_anchors_keep_position_and_locked_keeps_time():
    req = request()
    town = town_pois()
    pois = [town[k] for k in "hagdbe"]
    matrix = matrix_for(pois)
    route = day_route(pois, req, matrix)
    route.visits[2].locked = True
    route.visits[4].added_by = "user"
    locked_time = route.visits[2].arrival_time

    result = reorder_exact(route, day_request(req, 1), matrix, anchors=set())

    assert result.visits[2].poi.id == pois[2].id
    assert result.visits[2].arrival_time == locked_time
    assert result.visits[4].poi.id == pois[4].id


def test_completed_prefix_keeps_exact_times():
    req = request()
    town = town_pois()
    pois = [town[k] for k in "ifcgb"]
    matrix = matrix_for(pois)
    route = day_route(pois, req, matrix)
    route.visits[0].status = VisitStatus.COMPLETED
    before = (route.visits[0].arrival_time, route.visits[0].departure_time)

    result = reorder_exact(route, day_request(req, 1), matrix, anchors=set())

    assert result.visits[0].poi.id == pois[0].id
    assert (result.visits[0].arrival_time, result.visits[0].departure_time) == before


def test_lunch_is_respected_after_reorder():
    rng = random.Random(9)
    req = day_request(request(), 1)
    pois = _random_day(rng, 6)
    matrix = matrix_for(pois)
    result = reorder_exact(Route(visits=[visit(p) for p in pois]), req, matrix, anchors=set())

    for v in result.visits:
        assert not (v.arrival_time.time() < time(13, 45) and v.departure_time.time() > time(13, 0))


def test_above_exact_limit_falls_back_and_is_not_worse():
    rng = random.Random(21)
    req = day_request(request(daily_end_time=time(22, 0), lunch_start=None, lunch_minutes=0), 1)
    pois = [poi(f"q{i}", 10.03 + rng.random() * 0.1, 77.0 + rng.random() * 0.1, duration=20) for i in range(EXACT_LIMIT + 2)]
    matrix = matrix_for(pois)
    current, _ = retime_day([visit(p) for p in pois], req, matrix)

    result = reorder_exact(current, req, matrix, anchors=set())

    assert len(result.visits) == len(pois)
    assert _drive(result) <= _drive(current)
