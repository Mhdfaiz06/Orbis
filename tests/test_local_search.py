"""Comprehensive integration-style tests for the tour planner Local Search.

Run from the project root:
    python -m pytest -v tests/test_local_search.py

These tests use deterministic synthetic travel times (not a live OSRM call),
so they are repeatable and do not require an internet connection.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

import pytest

from backend.app.scheduling.models import (
    Location,
    POI,
    Route,
    TimeWindow,
    TripRequest,
    TravelInfo,
    TravelMode,
    Visit,
    VisitStatus,
)
from backend.app.scheduling.travel import TravelMatrix, build_travel_matrix
from backend.app.scheduling.scoring import (
    ScoringConfig,
    ScoringWeights,
    calculate_route_score,
)
from backend.app.scheduling.constraints import validate_route
from backend.app.scheduling.phase1.insertion import rebuild_route
from backend.app.scheduling.phase2.local_search import (
    LocalSearchConfig,
    local_search,
)

TEST_DATE = date(2026, 10, 12)  # Monday


def make_poi(
    poi_id: str,
    *,
    latitude: float = 10.0,
    longitude: float = 76.0,
    duration: int = 30,
    preference: float = 1.0,
    cost: float = 0.0,
    mandatory: bool = False,
    locked: bool = False,
    opening_windows: list[TimeWindow] | None = None,
    operating_days: set[int] | None = None,
) -> POI:
    return POI(
        id=poi_id,
        name=f"POI {poi_id}",
        location=Location(latitude=latitude, longitude=longitude),
        visit_duration_minutes=duration,
        preference_score=preference,
        entry_cost=cost,
        is_mandatory=mandatory,
        is_locked=locked,
        opening_windows=opening_windows or [],
        operating_days=operating_days if operating_days is not None else set(range(7)),
    )


def make_request(
    *,
    start: time = time(9, 0),
    end: time = time(20, 0),
    budget: float | None = None,
    must_visit: list[str] | None = None,
) -> TripRequest:
    return TripRequest(
        destination="Test City",
        start_date=TEST_DATE,
        number_of_days=1,
        budget=budget,
        daily_start_time=start,
        daily_end_time=end,
        travel_mode=TravelMode.DRIVING,
        must_visit=must_visit or [],
        return_to_start=False,
    )


def make_matrix(
    pois: list[POI],
    default_minutes: int = 10,
    default_km: float = 5.0,
    overrides: dict[tuple[str, str], tuple[int, float]] | None = None,
) -> TravelMatrix:
    """Create a complete directed matrix with optional edge overrides."""
    overrides = overrides or {}
    matrix: TravelMatrix = {}
    for source in pois:
        for destination in pois:
            if source.id == destination.id:
                minutes, distance = 0, 0.0
            else:
                minutes, distance = overrides.get(
                    (source.id, destination.id),
                    (default_minutes, default_km),
                )
            # Current insertion.py accesses travel records by dictionary keys.
            # Keep fixtures in that runtime format until the project standardizes
            # on either TravelInfo objects or dictionaries end-to-end.
            matrix[(source.id, destination.id)] = {
                "from_poi_id": source.id,
                "to_poi_id": destination.id,
                "distance_km": distance,
                "travel_time_minutes": minutes,
                "travel_mode": TravelMode.DRIVING,
                "is_estimated": False,
            }
    return matrix


def make_route(
    ordered_pois: list[POI],
    request: TripRequest,
    matrix: TravelMatrix,
) -> Route:
    """Use the real route-rebuilding code so timings/totals are consistent."""
    placeholder_visits = [
        Visit(
            poi=poi,
            arrival_time=datetime.combine(TEST_DATE, request.daily_start_time),
            departure_time=datetime.combine(TEST_DATE, request.daily_start_time)
            + timedelta(minutes=poi.visit_duration_minutes),
            locked=poi.is_locked,
        )
        for poi in ordered_pois
    ]
    route = rebuild_route(placeholder_visits, request, matrix)
    assert route is not None, "Test fixture route unexpectedly infeasible"
    return route


def travel_only_weights() -> ScoringWeights:
    """Make route order/travel time the only objective component."""
    return ScoringWeights(
        preference=0.0,
        visit_reward=0.0,
        travel_time=10.0,
        travel_distance=0.0,
        waiting_time=0.0,
        monetary_cost=0.0,
        stability=0.0,
    )


def run_search(route, request, matrix, **kwargs):
    return local_search(
        route=route,
        request=request,
        travel_matrix=matrix,
        weights=kwargs.pop("weights", travel_only_weights()),
        scoring_config=kwargs.pop("scoring_config", ScoringConfig()),
        config=kwargs.pop("config", LocalSearchConfig(max_iterations=10)),
        **kwargs,
    )



def test_real_travel_matrix_builder_is_compatible_with_route_rebuild():
    """Integration contract: production matrix output must work with the scheduler.

    This currently exposes a known mismatch: build_travel_matrix returns
    TravelInfo dataclass objects, while phase2/insertion.py indexes each value
    as a dictionary (travel_info["travel_time_minutes"]). Keep this test so the
    integration regression is visible until that interface is standardized.
    """
    a, b = make_poi("A"), make_poi("B", longitude=76.1)
    request = make_request()
    real_matrix = build_travel_matrix([a, b], travel_mode=TravelMode.DRIVING)

    # This should work after the TravelMatrix/route-rebuild contract is fixed.
    route = make_route([a, b], request, real_matrix)
    assert route.poi_ids() == ["A", "B"]
    assert route.total_travel_time_minutes > 0


def test_empty_route_returns_feasible_empty_route():
    request = make_request()
    result = run_search(Route(), request, {})
    assert result.feasible is True
    assert result.best_route.visits == []
    assert result.moves_accepted == 0


def test_single_visit_is_stable_and_no_move_is_accepted():
    a = make_poi("A")
    request = make_request()
    matrix = make_matrix([a])
    route = make_route([a], request, matrix)

    result = run_search(route, request, matrix)

    assert result.feasible
    assert result.best_route.poi_ids() == ["A"]
    assert result.moves_accepted == 0


def test_local_search_improves_a_bad_order_using_travel_time():
    a, b, c = make_poi("A"), make_poi("B"), make_poi("C")
    matrix = make_matrix(
        [a, b, c],
        default_minutes=60,
        default_km=30.0,
        overrides={
            ("A", "B"): (5, 2.0),
            ("B", "C"): (5, 2.0),
            ("A", "C"): (60, 30.0),
            ("C", "B"): (60, 30.0),
        },
    )
    request = make_request()
    bad_route = make_route([a, c, b], request, matrix)

    baseline_score = calculate_route_score(
        route=bad_route, weights=travel_only_weights(), config=ScoringConfig()
    )
    result = run_search(bad_route, request, matrix)

    assert result.feasible
    assert result.best_score > baseline_score
    assert result.best_route.poi_ids() == ["A", "B", "C"]
    assert result.moves_accepted >= 1
    assert result.history[-1] == pytest.approx(result.best_score)


def test_route_is_not_mutated_in_place():
    a, b, c = make_poi("A"), make_poi("B"), make_poi("C")
    matrix = make_matrix([a, b, c], default_minutes=15)
    request = make_request()
    route = make_route([a, b, c], request, matrix)
    original_ids = route.poi_ids().copy()
    original_times = [(v.arrival_time, v.departure_time) for v in route.visits]

    run_search(route, request, matrix)

    assert route.poi_ids() == original_ids
    assert [(v.arrival_time, v.departure_time) for v in route.visits] == original_times


def test_budget_violation_is_reported_and_route_is_not_optimized():
    a = make_poi("A", cost=500)
    request = make_request(budget=100)
    matrix = make_matrix([a])
    route = make_route([a], request, matrix)

    result = run_search(route, request, matrix)

    assert not result.feasible
    assert any("budget" in item.lower() for item in result.violations)
    assert result.moves_accepted == 0
    assert result.best_route.poi_ids() == ["A"]


def test_missing_mandatory_poi_is_reported():
    a = make_poi("A")
    request = make_request(must_visit=["MISSING"])
    matrix = make_matrix([a])
    route = make_route([a], request, matrix)

    result = run_search(route, request, matrix)

    assert not result.feasible
    assert any("mandatory" in item.lower() for item in result.violations)


def test_duplicate_poi_initial_route_is_rejected_by_validation():
    a = make_poi("A")
    request = make_request()
    matrix = make_matrix([a])
    route = make_route([a], request, matrix)
    duplicate = route.visits[0]
    route.visits.append(duplicate)

    result = run_search(route, request, matrix)

    assert not result.feasible
    assert any("duplicate" in item.lower() for item in result.violations)


def test_locked_visit_keeps_position_status_and_times():
    a, b, c, d = [make_poi(x) for x in ("A", "B", "C", "D")]
    b.is_locked = True
    matrix = make_matrix([a, b, c, d], default_minutes=10)
    request = make_request()
    route = make_route([a, b, c, d], request, matrix)
    route.visits[1].locked = True
    before = (
        route.visits[1].poi.id,
        route.visits[1].arrival_time,
        route.visits[1].departure_time,
        route.visits[1].status,
    )

    result = run_search(route, request, matrix)

    locked = result.best_route.visits[1]
    after = (locked.poi.id, locked.arrival_time, locked.departure_time, locked.status)
    assert after == before
    assert result.best_route.poi_ids().index("B") == 1


def test_completed_visit_is_not_reordered_or_rescheduled():
    a, b, c, d = [make_poi(x) for x in ("A", "B", "C", "D")]
    matrix = make_matrix([a, b, c, d], default_minutes=10)
    request = make_request()
    route = make_route([a, b, c, d], request, matrix)
    route.visits[1].status = VisitStatus.COMPLETED
    completed_before = (
        route.visits[1].poi.id,
        route.visits[1].arrival_time,
        route.visits[1].departure_time,
        route.visits[1].status,
    )

    result = run_search(route, request, matrix)

    completed = result.best_route.visits[1]
    completed_after = (
        completed.poi.id,
        completed.arrival_time,
        completed.departure_time,
        completed.status,
    )
    assert completed_after == completed_before


def test_opening_hours_are_respected_when_candidate_order_is_rebuilt():
    # B can only be visited 09:00-10:00. The original order is feasible,
    # but moving B after long C should be rejected by rebuild_route.
    a = make_poi("A", duration=10)
    b = make_poi(
        "B",
        duration=20,
        opening_windows=[TimeWindow(time(9, 0), time(10, 0))],
    )
    c = make_poi("C", duration=120)
    matrix = make_matrix([a, b, c], default_minutes=15)
    request = make_request(start=time(9, 0), end=time(18, 0))
    route = make_route([a, b, c], request, matrix)
    assert route.visits[1].arrival_time.time() <= time(10, 0)

    result = run_search(route, request, matrix)

    assert result.feasible
    assert validate_route(result.best_route, request)[0]
    # Every visit in the returned route must have a valid, non-negative duration.
    assert all(v.departure_time >= v.arrival_time for v in result.best_route.visits)


def test_daily_end_time_prevents_an_infeasible_reordering():
    a = make_poi("A", duration=60)
    b = make_poi("B", duration=60)
    c = make_poi("C", duration=60)
    matrix = make_matrix(
        [a, b, c],
        default_minutes=60,
        overrides={("A", "B"): (5, 1), ("B", "C"): (5, 1)},
    )
    request = make_request(start=time(9, 0), end=time(13, 0))
    route = make_route([a, b, c], request, matrix)

    result = run_search(route, request, matrix)

    assert result.feasible
    assert all(v.departure_time.time() <= request.daily_end_time for v in result.best_route.visits)


def test_zero_iteration_budget_returns_feasible_route_unchanged():
    a, b, c = make_poi("A"), make_poi("B"), make_poi("C")
    matrix = make_matrix([a, b, c])
    request = make_request()
    route = make_route([a, b, c], request, matrix)

    result = run_search(
        route,
        request,
        matrix,
        config=LocalSearchConfig(max_iterations=0),
    )

    assert result.feasible
    assert result.best_route.poi_ids() == ["A", "B", "C"]
    assert result.moves_accepted == 0


def test_unknown_operator_raises_clear_error():
    a, b = make_poi("A"), make_poi("B")
    matrix = make_matrix([a, b])
    request = make_request()
    route = make_route([a, b], request, matrix)

    with pytest.raises(ValueError, match="Unknown local-search operator"):
        run_search(
            route,
            request,
            matrix,
            config=LocalSearchConfig(operators=("teleport",)),
        )


def test_final_route_has_no_duplicate_ids_and_passes_validator():
    pois = [make_poi(x) for x in ("A", "B", "C", "D", "E")]
    matrix = make_matrix(pois, default_minutes=12, default_km=3.0)
    request = make_request()
    route = make_route(pois, request, matrix)

    result = run_search(route, request, matrix)

    ids = result.best_route.poi_ids()
    assert len(ids) == len(set(ids))
    assert result.feasible
    assert validate_route(result.best_route, request) == (True, [])
    assert result.best_score == pytest.approx(result.best_route.score)


def test_mandatory_pois_already_in_route_remain_present():
    a = make_poi("A", mandatory=True)
    b = make_poi("B", mandatory=True)
    c = make_poi("C")
    matrix = make_matrix([a, b, c])
    request = make_request(must_visit=["A", "B"])
    route = make_route([a, c, b], request, matrix)

    result = run_search(route, request, matrix)

    assert result.feasible
    assert {"A", "B"}.issubset(set(result.best_route.poi_ids()))


def test_all_three_neighbourhoods_can_be_configured():
    pois = [make_poi(x) for x in ("A", "B", "C", "D")]
    matrix = make_matrix(pois)
    request = make_request()
    route = make_route(pois, request, matrix)

    result = run_search(
        route,
        request,
        matrix,
        config=LocalSearchConfig(
            max_iterations=3,
            operators=("relocate", "swap", "2-opt"),
        ),
    )

    assert result.feasible
    assert set(result.operator_counts) == {"relocate", "swap", "2-opt"}
    assert result.best_score >= result.history[0]
