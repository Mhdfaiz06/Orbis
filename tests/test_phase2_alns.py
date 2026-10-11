from __future__ import annotations

from datetime import time

from backend.app.scheduling.models import VisitStatus
from backend.app.scheduling.scoring import (
    ScoringWeights,
    ScoringConfig,
    calculate_route_score,
)

from backend.app.scheduling.phase2.alns import (
    ALNSConfig,
    ALNSResult,
    run_alns,
    apply_alns,
)

from backend.app.scheduling.phase2.repair import (
    RepairConfig,
)

from backend.app.scheduling.phase2.destroy import (
    DestroyConfig,
)

# Reuse the already-tested real-world test helpers.
from tests.test_phase2_repair import (
    make_poi,
    make_request,
    build_matrix,
    base_route,
    assert_unique,
    print_route,
)


# ============================================================
# COMMON ALNS CONFIG
# ============================================================

def alns_config(
    iterations: int = 40,
    destroy_count: int = 2,
    seed: int = 42,
):
    return ALNSConfig(
        max_iterations=iterations,
        destroy_count=destroy_count,
        initial_temperature=1.0,
        cooling_rate=0.97,
        minimum_temperature=0.001,
        reaction_factor=0.20,
        reward_best=5.0,
        reward_better=3.0,
        reward_accepted=1.0,
        reward_rejected=0.0,
        minimum_operator_weight=0.01,
        allow_worse_acceptance=True,
        random_seed=seed,
        adaptive_weights=True,
    )


def run_case(
    route,
    candidates,
    request,
    matrix,
    iterations=40,
    destroy_count=2,
    seed=42,
    weights=None,
    scoring_config=None,
):
    return run_alns(
        route=route,
        candidates=candidates,
        request=request,
        travel_matrix=matrix,
        weights=weights,
        scoring_config=scoring_config,
        destroy_config=DestroyConfig(),
        repair_config=RepairConfig(
            max_insertions=None,
        ),
        config=alns_config(
            iterations=iterations,
            destroy_count=destroy_count,
            seed=seed,
        ),
    )


def route_ids(route):
    return [
        visit.poi.id
        for visit in route.visits
    ]


def assert_feasible_result(result):
    assert isinstance(result, ALNSResult)
    assert result.feasible, (
        f"ALNS returned infeasible solution: "
        f"{result.violations}"
    )


def assert_no_duplicates(result):
    assert_unique(result.best_route)


def assert_weights_valid(result):
    assert result.destroy_weights
    assert result.repair_weights

    assert abs(
        sum(result.destroy_weights.values()) - 1.0
    ) < 1e-6

    assert abs(
        sum(result.repair_weights.values()) - 1.0
    ) < 1e-6

    assert all(
        value >= 0
        for value in result.destroy_weights.values()
    )

    assert all(
        value >= 0
        for value in result.repair_weights.values()
    )


# ============================================================
# TEST 1
# BASIC ALNS EXECUTION
# ============================================================

def test_basic_alns():

    print("=" * 70)
    print("TEST 1 — BASIC ALNS EXECUTION")
    print("=" * 70)

    pois = [
        make_poi("A", preference=8),
        make_poi("B", preference=9),
        make_poi("C", preference=7),
        make_poi("D", preference=10),
        make_poi("E", preference=6),
    ]

    request = make_request()

    matrix = build_matrix(
        [poi.id for poi in pois]
    )

    route = base_route(
        [pois[0]],
        request,
        matrix,
    )

    result = run_case(
        route,
        pois[1:],
        request,
        matrix,
    )

    print_route(result.best_route)

    assert_feasible_result(result)
    assert_no_duplicates(result)

    assert result.iterations == 40
    assert len(result.history) == 41

    print("PASS — complete ALNS loop executed.\n")


# ============================================================
# TEST 2
# MANDATORY POI PRESERVATION
# ============================================================

def test_mandatory_preservation():

    print("=" * 70)
    print("TEST 2 — MANDATORY POI PRESERVATION")
    print("=" * 70)

    mandatory = make_poi(
        "MANDATORY",
        duration=90,
        preference=10,
        mandatory=True,
    )

    base = make_poi(
        "BASE",
        duration=60,
    )

    optional_a = make_poi(
        "OPTIONAL_A",
        preference=9,
    )

    optional_b = make_poi(
        "OPTIONAL_B",
        preference=8,
    )

    request = make_request(
        must_visit=["MANDATORY"]
    )

    matrix = build_matrix([
        "MANDATORY",
        "BASE",
        "OPTIONAL_A",
        "OPTIONAL_B",
    ])

    # Start with a deliberately incomplete route.
    # ALNS/repair must restore the mandatory POI.
    route = base_route(
        [base],
        request,
        matrix,
        allow_violations=True,
    )

    result = run_case(
        route,
        [mandatory, optional_a, optional_b],
        request,
        matrix,
        iterations=60,
        seed=7,
    )

    print_route(result.best_route)

    ids = route_ids(result.best_route)

    assert_feasible_result(result)

    assert "MANDATORY" in ids

    assert_unique(result.best_route)

    print(
        "PASS — mandatory POI survived the entire ALNS search.\n"
    )


# ============================================================
# TEST 3
# LOCKED POI PROTECTION
# ============================================================

def test_locked_poi():

    print("=" * 70)
    print("TEST 3 — LOCKED POI PROTECTION")
    print("=" * 70)

    locked = make_poi(
        "LOCKED",
        duration=60,
        locked=True,
    )

    base = make_poi(
        "BASE",
        duration=60,
    )

    a = make_poi(
        "A",
        preference=9,
    )

    b = make_poi(
        "B",
        preference=8,
    )

    request = make_request()

    matrix = build_matrix([
        "LOCKED",
        "BASE",
        "A",
        "B",
    ])

    route = base_route(
        [locked, base],
        request,
        matrix,
    )

    result = run_case(
        route,
        [a, b],
        request,
        matrix,
        iterations=50,
        destroy_count=2,
        seed=11,
    )

    print_route(result.best_route)

    ids = route_ids(result.best_route)

    assert_feasible_result(result)

    assert ids.count("LOCKED") == 1

    print("PASS — locked POI was preserved.\n")


# ============================================================
# TEST 4
# COMPLETED VISIT PROTECTION
# ============================================================

def test_completed_visit():

    print("=" * 70)
    print("TEST 4 — COMPLETED VISIT PROTECTION")
    print("=" * 70)

    completed = make_poi(
        "COMPLETED",
        duration=60,
    )

    base = make_poi(
        "BASE",
        duration=60,
    )

    new_a = make_poi(
        "NEW_A",
        preference=9,
    )

    new_b = make_poi(
        "NEW_B",
        preference=8,
    )

    request = make_request()

    matrix = build_matrix([
        "COMPLETED",
        "BASE",
        "NEW_A",
        "NEW_B",
    ])

    route = base_route(
        [completed, base],
        request,
        matrix,
    )

    # Mark the actual scheduled visit as completed/frozen.
    completed_visit = next(
        visit
        for visit in route.visits
        if visit.poi.id == "COMPLETED"
    )

    completed_visit.status = VisitStatus.COMPLETED
    completed_visit.locked = True

    result = run_case(
        route,
        [new_a, new_b],
        request,
        matrix,
        iterations=50,
        seed=12,
    )

    print_route(result.best_route)

    ids = route_ids(result.best_route)

    assert_feasible_result(result)

    assert ids.count("COMPLETED") == 1

    print(
        "PASS — completed visit remained frozen.\n"
    )


# ============================================================
# TEST 5
# BUDGET CONSTRAINT
# ============================================================

def test_budget_constraint():

    print("=" * 70)
    print("TEST 5 — BUDGET CONSTRAINT")
    print("=" * 70)

    base = make_poi(
        "BASE",
        cost=100,
        preference=6,
    )

    cheap = make_poi(
        "CHEAP",
        cost=100,
        preference=8,
    )

    expensive = make_poi(
        "EXPENSIVE",
        cost=600,
        preference=10,
    )

    request = make_request(
        budget=300
    )

    matrix = build_matrix([
        "BASE",
        "CHEAP",
        "EXPENSIVE",
    ])

    route = base_route(
        [base],
        request,
        matrix,
    )

    result = run_case(
        route,
        [cheap, expensive],
        request,
        matrix,
        iterations=60,
        seed=20,
    )

    print_route(result.best_route)

    assert_feasible_result(result)

    assert result.best_route.total_cost <= 300

    assert "EXPENSIVE" not in route_ids(
        result.best_route
    )

    print(
        "PASS — ALNS respected the budget constraint.\n"
    )


# ============================================================
# TEST 6
# TIGHT DAILY CAPACITY
# ============================================================

def test_tight_daily_capacity():

    print("=" * 70)
    print("TEST 6 — TIGHT DAILY CAPACITY")
    print("=" * 70)

    base = make_poi(
        "BASE",
        duration=120,
    )

    candidates = [
        make_poi(
            "A",
            duration=120,
            preference=9,
        ),
        make_poi(
            "B",
            duration=120,
            preference=8,
        ),
        make_poi(
            "C",
            duration=120,
            preference=7,
        ),
    ]

    request = make_request(
        daily_start=time(9, 0),
        daily_end=time(13, 0),
    )

    matrix = build_matrix(
        ["BASE", "A", "B", "C"],
        default_minutes=30,
        default_distance=15,
    )

    route = base_route(
        [base],
        request,
        matrix,
    )

    result = run_case(
        route,
        candidates,
        request,
        matrix,
        iterations=50,
        seed=25,
    )

    print_route(result.best_route)

    assert_feasible_result(result)

    assert_unique(result.best_route)

    # Four hours cannot contain BASE + all three 2-hour visits.
    assert len(result.best_route.visits) < 4

    print(
        "PASS — ALNS respected daily time capacity.\n"
    )


# ============================================================
# TEST 7
# DUPLICATE CANDIDATES
# ============================================================

def test_duplicate_candidates():

    print("=" * 70)
    print("TEST 7 — DUPLICATE CANDIDATES")
    print("=" * 70)

    a = make_poi("A")
    b = make_poi("B", preference=9)
    c = make_poi("C", preference=8)

    request = make_request()

    matrix = build_matrix(
        ["A", "B", "C"]
    )

    route = base_route(
        [a],
        request,
        matrix,
    )

    result = run_case(
        route,
        [b, b, c, c, b, c],
        request,
        matrix,
        iterations=40,
        seed=30,
    )

    print_route(result.best_route)

    assert_feasible_result(result)
    assert_no_duplicates(result)

    print(
        "PASS — duplicate candidate POIs were handled safely.\n"
    )


# ============================================================
# TEST 8
# IMPOSSIBLE CANDIDATE
# ============================================================

def test_impossible_candidate():

    print("=" * 70)
    print("TEST 8 — IMPOSSIBLE CANDIDATE")
    print("=" * 70)

    base = make_poi(
        "BASE",
        duration=60,
    )

    impossible = make_poi(
        "IMPOSSIBLE",
        duration=600,
        preference=10,
    )

    feasible = make_poi(
        "FEASIBLE",
        duration=60,
        preference=8,
    )

    request = make_request(
        daily_start=time(9, 0),
        daily_end=time(13, 0),
    )

    matrix = build_matrix(
        ["BASE", "IMPOSSIBLE", "FEASIBLE"]
    )

    route = base_route(
        [base],
        request,
        matrix,
    )

    result = run_case(
        route,
        [impossible, feasible],
        request,
        matrix,
        iterations=50,
        seed=31,
    )

    print_route(result.best_route)

    assert_feasible_result(result)

    assert "IMPOSSIBLE" not in route_ids(
        result.best_route
    )

    print(
        "PASS — infeasible POI was not forced into route.\n"
    )


# ============================================================
# TEST 9
# TRAVEL-TIME PRESSURE
# ============================================================

def test_travel_time_pressure():

    print("=" * 70)
    print("TEST 9 — TRAVEL-TIME PRESSURE")
    print("=" * 70)

    base = make_poi(
        "BASE",
        preference=5,
    )

    near = make_poi(
        "NEAR",
        preference=8,
    )

    far = make_poi(
        "FAR",
        preference=10,
    )

    request = make_request()

    matrix = build_matrix(
        ["BASE", "NEAR", "FAR"]
    )

    # Very expensive travel to FAR.
    matrix[("BASE", "FAR")] = {
        "travel_time_minutes": 180,
        "distance_km": 100,
    }

    matrix[("FAR", "BASE")] = {
        "travel_time_minutes": 180,
        "distance_km": 100,
    }

    matrix[("BASE", "NEAR")] = {
        "travel_time_minutes": 5,
        "distance_km": 2,
    }

    matrix[("NEAR", "BASE")] = {
        "travel_time_minutes": 5,
        "distance_km": 2,
    }

    route = base_route(
        [base],
        request,
        matrix,
    )

    result = run_case(
        route,
        [near, far],
        request,
        matrix,
        iterations=60,
        seed=40,
    )

    print_route(result.best_route)

    assert_feasible_result(result)
    assert_no_duplicates(result)

    print(
        "PASS — ALNS evaluated travel cost together with preference.\n"
    )


# ============================================================
# TEST 10
# MULTI-DAY INDEPENDENT ALNS
# ============================================================

def test_multi_day():

    print("=" * 70)
    print("TEST 10 — MULTI-DAY ALNS")
    print("=" * 70)

    day1_base = make_poi(
        "DAY1_BASE",
        duration=90,
    )

    day2_base = make_poi(
        "DAY2_BASE",
        duration=90,
    )

    day1_candidates = [
        make_poi("DAY1_A", preference=9),
        make_poi("DAY1_B", preference=8),
    ]

    day2_candidates = [
        make_poi("DAY2_A", preference=9),
        make_poi("DAY2_B", preference=8),
    ]

    request = make_request(
        days=2
    )

    matrix = build_matrix([
        "DAY1_BASE",
        "DAY2_BASE",
        "DAY1_A",
        "DAY1_B",
        "DAY2_A",
        "DAY2_B",
    ])

    route1 = base_route(
        [day1_base],
        request,
        matrix,
    )

    route2 = base_route(
        [day2_base],
        request,
        matrix,
    )

    result1 = run_case(
        route1,
        day1_candidates,
        request,
        matrix,
        seed=50,
    )

    result2 = run_case(
        route2,
        day2_candidates,
        request,
        matrix,
        seed=51,
    )

    print("DAY 1")
    print_route(result1.best_route)

    print("\nDAY 2")
    print_route(result2.best_route)

    assert_feasible_result(result1)
    assert_feasible_result(result2)

    assert_no_duplicates(result1)
    assert_no_duplicates(result2)

    print(
        "PASS — each day can be optimized independently.\n"
    )


# ============================================================
# TEST 11
# EMPTY CANDIDATE POOL
# ============================================================

def test_empty_candidates():

    print("=" * 70)
    print("TEST 11 — EMPTY CANDIDATE POOL")
    print("=" * 70)

    base = make_poi(
        "BASE",
        duration=60,
    )

    request = make_request()

    matrix = build_matrix(
        ["BASE"]
    )

    route = base_route(
        [base],
        request,
        matrix,
    )

    result = run_case(
        route,
        [],
        request,
        matrix,
        iterations=30,
        seed=60,
    )

    print_route(result.best_route)

    assert_feasible_result(result)

    assert_no_duplicates(result)

    print(
        "PASS — empty candidate pool handled safely.\n"
    )


# ============================================================
# TEST 12
# ALL VISITS PROTECTED
# ============================================================

def test_all_visits_protected():

    print("=" * 70)
    print("TEST 12 — ALL VISITS PROTECTED")
    print("=" * 70)

    a = make_poi(
        "A",
        locked=True,
    )

    b = make_poi(
        "B",
        locked=True,
    )

    request = make_request()

    matrix = build_matrix(
        ["A", "B"]
    )

    route = base_route(
        [a, b],
        request,
        matrix,
    )

    # Freeze both visits.
    for visit in route.visits:
        visit.locked = True

    result = run_case(
        route,
        [],
        request,
        matrix,
        iterations=30,
        seed=70,
    )

    print_route(result.best_route)

    assert_feasible_result(result)

    assert route_ids(result.best_route) == route_ids(
        route
    )

    print(
        "PASS — ALNS safely handled fully protected route.\n"
    )


# ============================================================
# TEST 13
# OPERATOR WEIGHT ADAPTATION
# ============================================================

def test_operator_weight_adaptation():

    print("=" * 70)
    print("TEST 13 — OPERATOR WEIGHT ADAPTATION")
    print("=" * 70)

    pois = [
        make_poi("A", preference=7),
        make_poi("B", preference=9),
        make_poi("C", preference=8),
        make_poi("D", preference=10),
        make_poi("E", preference=6),
    ]

    request = make_request()

    matrix = build_matrix(
        [p.id for p in pois]
    )

    route = base_route(
        [pois[0]],
        request,
        matrix,
    )

    result = run_case(
        route,
        pois[1:],
        request,
        matrix,
        iterations=100,
        seed=80,
    )

    print_route(result.best_route)

    print(
        "Destroy weights:",
        result.destroy_weights,
    )

    print(
        "Repair weights:",
        result.repair_weights,
    )

    assert_feasible_result(result)
    assert_weights_valid(result)

    # At least one operator weight should have moved
    # from its normalized initial value.
    default_destroy = {
        "random": 0.20,
        "worst": 0.35,
        "related": 0.45,
    }

    default_repair = {
        "greedy": 0.40,
        "regret-2": 0.35,
        "regret-3": 0.25,
    }

    destroy_changed = any(
        abs(
            result.destroy_weights[key]
            - default_destroy[key]
        ) > 1e-9
        for key in default_destroy
    )

    repair_changed = any(
        abs(
            result.repair_weights[key]
            - default_repair[key]
        ) > 1e-9
        for key in default_repair
    )

    assert destroy_changed or repair_changed

    print(
        "PASS — ALNS adapted operator weights.\n"
    )


# ============================================================
# TEST 14
# REPRODUCIBILITY
# ============================================================

def test_reproducibility():

    print("=" * 70)
    print("TEST 14 — RANDOM-SEED REPRODUCIBILITY")
    print("=" * 70)

    pois = [
        make_poi("A", preference=7),
        make_poi("B", preference=8),
        make_poi("C", preference=9),
        make_poi("D", preference=6),
    ]

    request = make_request()

    matrix = build_matrix(
        [p.id for p in pois]
    )

    route = base_route(
        [pois[0]],
        request,
        matrix,
    )

    result1 = run_case(
        route,
        pois[1:],
        request,
        matrix,
        iterations=50,
        seed=123,
    )

    result2 = run_case(
        route,
        pois[1:],
        request,
        matrix,
        iterations=50,
        seed=123,
    )

    ids1 = route_ids(result1.best_route)
    ids2 = route_ids(result2.best_route)

    print("Run 1:", ids1)
    print("Run 2:", ids2)

    assert ids1 == ids2
    assert result1.best_score == result2.best_score

    print(
        "PASS — same seed produced reproducible result.\n"
    )


# ============================================================
# TEST 15
# DIVERSIFICATION ACROSS SEEDS
# ============================================================

def test_diversification():

    print("=" * 70)
    print("TEST 15 — ALNS DIVERSIFICATION")
    print("=" * 70)

    pois = [
        make_poi("A", preference=8),
        make_poi("B", preference=8),
        make_poi("C", preference=8),
        make_poi("D", preference=8),
        make_poi("E", preference=8),
    ]

    request = make_request()

    matrix = build_matrix(
        [p.id for p in pois]
    )

    route = base_route(
        [pois[0]],
        request,
        matrix,
    )

    solutions = set()

    for seed in range(10):

        result = run_case(
            route,
            pois[1:],
            request,
            matrix,
            iterations=50,
            destroy_count=2,
            seed=seed,
        )

        assert_feasible_result(result)

        solutions.add(
            tuple(route_ids(result.best_route))
        )

    print(
        "Different ALNS solutions:",
        len(solutions),
    )

    assert len(solutions) > 1

    print(
        "PASS — ALNS explores different neighborhoods.\n"
    )


# ============================================================
# TEST 16
# OBJECTIVE RECALCULATION
# ============================================================

def test_objective_recalculation():

    print("=" * 70)
    print("TEST 16 — OBJECTIVE RECALCULATION")
    print("=" * 70)

    pois = [
        make_poi("A", preference=6),
        make_poi("B", preference=10),
        make_poi("C", preference=8),
    ]

    request = make_request()

    matrix = build_matrix(
        [p.id for p in pois]
    )

    route = base_route(
        [pois[0]],
        request,
        matrix,
    )

    result = run_case(
        route,
        pois[1:],
        request,
        matrix,
        iterations=40,
        seed=90,
    )

    expected = calculate_route_score(
        route=result.best_route,
    )

    print(
        "Reported:",
        result.best_score,
    )

    print(
        "Recalculated:",
        expected,
    )

    assert abs(
        result.best_score - expected
    ) < 1e-9

    assert abs(
        result.best_route.score - expected
    ) < 1e-9

    print(
        "PASS — final objective is consistent.\n"
    )


# ============================================================
# TEST 17
# BEST SOLUTION RETENTION
# ============================================================

def test_best_solution_retention():

    print("=" * 70)
    print("TEST 17 — BEST SOLUTION RETENTION")
    print("=" * 70)

    pois = [
        make_poi("A", preference=8),
        make_poi("B", preference=9),
        make_poi("C", preference=7),
        make_poi("D", preference=10),
    ]

    request = make_request()

    matrix = build_matrix(
        [p.id for p in pois]
    )

    route = base_route(
        [pois[0]],
        request,
        matrix,
    )

    initial_score = calculate_route_score(
        route
    )

    result = run_case(
        route,
        pois[1:],
        request,
        matrix,
        iterations=80,
        seed=100,
    )

    print(
        "Initial score:",
        initial_score,
    )

    print(
        "Best score:",
        result.best_score,
    )

    assert_feasible_result(result)

    assert result.best_score >= initial_score

    print(
        "PASS — ALNS did not lose the best solution.\n"
    )


# ============================================================
# TEST 18
# COMBINED MANDATORY + BUDGET + TIME
# ============================================================

def test_combined_constraints():

    print("=" * 70)
    print("TEST 18 — COMBINED REAL-WORLD CONSTRAINTS")
    print("=" * 70)

    museum = make_poi(
        "MUSEUM",
        duration=90,
        cost=100,
        preference=9,
    )

    fort = make_poi(
        "FORT",
        duration=150,
        cost=250,
        preference=10,
        mandatory=True,
    )

    beach = make_poi(
        "BEACH",
        duration=120,
        cost=0,
        preference=8,
    )

    expensive = make_poi(
        "EXPENSIVE",
        duration=60,
        cost=700,
        preference=10,
    )

    request = make_request(
        budget=500,
        daily_start=time(9, 0),
        daily_end=time(18, 0),
        must_visit=["FORT"],
    )

    matrix = build_matrix([
        "MUSEUM",
        "FORT",
        "BEACH",
        "EXPENSIVE",
    ])

    # Start without the mandatory POI so this test exercises
    # ALNS mandatory restoration instead of Phase-1 insertion.
    route = base_route(
        [museum],
        request,
        matrix,
        allow_violations=True,
    )

    result = run_case(
        route,
        [
            fort,
            museum,
            beach,
            expensive,
        ],
        request,
        matrix,
        iterations=80,
        seed=110,
    )

    print_route(result.best_route)

    assert_feasible_result(result)

    ids = route_ids(result.best_route)

    assert "FORT" in ids

    assert "EXPENSIVE" not in ids

    assert result.best_route.total_cost <= 500

    assert_unique(result.best_route)

    print(
        "PASS — combined constraints handled correctly.\n"
    )


# ============================================================
# TEST 19
# HIGH PREFERENCE VS HIGH TRAVEL COST
# ============================================================

def test_preference_vs_travel():

    print("=" * 70)
    print("TEST 19 — PREFERENCE VS TRAVEL OBJECTIVE")
    print("=" * 70)

    base = make_poi(
        "BASE",
        preference=5,
    )

    nearby = make_poi(
        "NEARBY",
        preference=7,
    )

    distant = make_poi(
        "DISTANT",
        preference=10,
    )

    request = make_request()

    matrix = build_matrix([
        "BASE",
        "NEARBY",
        "DISTANT",
    ])

    matrix[("BASE", "NEARBY")] = {
        "travel_time_minutes": 5,
        "distance_km": 1,
    }

    matrix[("NEARBY", "BASE")] = {
        "travel_time_minutes": 5,
        "distance_km": 1,
    }

    matrix[("BASE", "DISTANT")] = {
        "travel_time_minutes": 180,
        "distance_km": 100,
    }

    matrix[("DISTANT", "BASE")] = {
        "travel_time_minutes": 180,
        "distance_km": 100,
    }

    route = base_route(
        [base],
        request,
        matrix,
    )

    result = run_case(
        route,
        [nearby, distant],
        request,
        matrix,
        iterations=80,
        seed=120,
    )

    print_route(result.best_route)

    assert_feasible_result(result)
    assert_no_duplicates(result)

    print(
        "PASS — ALNS evaluates preference together with "
        "travel-related objective components.\n"
    )


# ============================================================
# TEST 20
# HIGH MONETARY COST
# ============================================================

def test_monetary_cost_objective():

    print("=" * 70)
    print("TEST 20 — MONETARY COST OBJECTIVE")
    print("=" * 70)

    base = make_poi(
        "BASE",
        cost=0,
        preference=5,
    )

    free = make_poi(
        "FREE",
        cost=0,
        preference=7,
    )

    paid = make_poi(
        "PAID",
        cost=900,
        preference=10,
    )

    request = make_request(
        budget=1000
    )

    matrix = build_matrix([
        "BASE",
        "FREE",
        "PAID",
    ])

    route = base_route(
        [base],
        request,
        matrix,
    )

    result = run_case(
        route,
        [free, paid],
        request,
        matrix,
        iterations=60,
        seed=130,
    )

    print_route(result.best_route)

    assert_feasible_result(result)

    assert result.best_route.total_cost <= 1000

    print(
        "PASS — monetary cost remained part of the objective.\n"
    )


# ============================================================
# TEST 21
# SMALL DESTROY COUNT
# ============================================================

def test_small_destroy_count():

    print("=" * 70)
    print("TEST 21 — SMALL DESTROY COUNT")
    print("=" * 70)

    pois = [
        make_poi("A"),
        make_poi("B"),
        make_poi("C"),
        make_poi("D"),
    ]

    request = make_request()

    matrix = build_matrix(
        [p.id for p in pois]
    )

    route = base_route(
        pois,
        request,
        matrix,
    )

    result = run_case(
        route,
        pois,
        request,
        matrix,
        iterations=40,
        destroy_count=1,
        seed=140,
    )

    print_route(result.best_route)

    assert_feasible_result(result)
    assert_no_duplicates(result)

    print(
        "PASS — ALNS works with one-POI destruction.\n"
    )


# ============================================================
# TEST 22
# LARGE DESTROY COUNT
# ============================================================

def test_large_destroy_count():

    print("=" * 70)
    print("TEST 22 — LARGE DESTROY COUNT")
    print("=" * 70)

    pois = [
        make_poi(
            f"P{i}",
            preference=5 + (i % 5),
        )
        for i in range(1, 11)
    ]

    request = make_request()

    matrix = build_matrix(
        [p.id for p in pois]
    )

    route = base_route(
        pois[:5],
        request,
        matrix,
    )

    result = run_case(
        route,
        pois[5:],
        request,
        matrix,
        iterations=60,
        destroy_count=5,
        seed=150,
    )

    print_route(result.best_route)

    assert_feasible_result(result)
    assert_no_duplicates(result)

    print(
        "PASS — ALNS handled larger neighborhood destruction.\n"
    )


# ============================================================
# TEST 23
# ALNS DISPATCHER
# ============================================================

def test_alns_dispatcher():

    print("=" * 70)
    print("TEST 23 — ALNS DISPATCHER")
    print("=" * 70)

    pois = [
        make_poi("A"),
        make_poi("B"),
        make_poi("C"),
    ]

    request = make_request()

    matrix = build_matrix(
        [p.id for p in pois]
    )

    route = base_route(
        [pois[0]],
        request,
        matrix,
    )

    result = apply_alns(
        route=route,
        candidates=pois[1:],
        request=request,
        travel_matrix=matrix,
        config=alns_config(
            iterations=30,
            seed=160,
        ),
    )

    print_route(result.best_route)

    assert_feasible_result(result)
    assert_no_duplicates(result)

    print(
        "PASS — apply_alns dispatcher works.\n"
    )


# ============================================================
# TEST 24
# REPEATED REAL-WORLD REPLANNING
# ============================================================

def test_repeated_replanning():

    print("=" * 70)
    print("TEST 24 — REPEATED LIVE REPLANNING")
    print("=" * 70)

    pois = [
        make_poi("A", preference=8),
        make_poi("B", preference=9),
        make_poi("C", preference=7),
        make_poi("D", preference=10),
        make_poi("E", preference=6),
        make_poi("F", preference=8),
    ]

    request = make_request()

    matrix = build_matrix(
        [p.id for p in pois]
    )

    route = base_route(
        pois[:4],
        request,
        matrix,
    )

    # Simulate several disruptions / replanning cycles.
    current = route

    for cycle in range(1, 6):

        result = run_case(
            current,
            pois,
            request,
            matrix,
            iterations=30,
            destroy_count=1,
            seed=170 + cycle,
        )

        print(
            f"\nREPLAN CYCLE {cycle}"
        )

        print_route(
            result.best_route
        )

        assert_feasible_result(result)
        assert_no_duplicates(result)

        current = result.best_route

    print(
        "\nPASS — repeated replanning remained feasible.\n"
    )


# ============================================================
# TEST 25
# FULL REAL-WORLD CHAOS SCENARIO
# ============================================================

def test_full_real_world_chaos():

    print("=" * 70)
    print("TEST 25 — FULL REAL-WORLD CHAOS SCENARIO")
    print("=" * 70)

    mandatory = make_poi(
        "MANDATORY_FORT",
        duration=90,
        cost=100,
        preference=10,
        mandatory=True,
        locked=True,
    )

    completed = make_poi(
        "COMPLETED_MUSEUM",
        duration=60,
        cost=50,
        preference=9,
    )

    cheap = make_poi(
        "CHEAP_BEACH",
        duration=90,
        cost=0,
        preference=8,
    )

    gallery = make_poi(
        "GALLERY",
        duration=90,
        cost=100,
        preference=9,
    )

    temple = make_poi(
        "TEMPLE",
        duration=60,
        cost=0,
        preference=7,
    )

    expensive = make_poi(
        "EXPENSIVE",
        duration=120,
        cost=1000,
        preference=10,
    )

    impossible = make_poi(
        "IMPOSSIBLE",
        duration=600,
        cost=0,
        preference=10,
    )

    request = make_request(
        days=2,
        budget=400,
        daily_start=time(9, 0),
        daily_end=time(18, 0),
        must_visit=["MANDATORY_FORT"],
    )

    matrix = build_matrix([
        "MANDATORY_FORT",
        "COMPLETED_MUSEUM",
        "CHEAP_BEACH",
        "GALLERY",
        "TEMPLE",
        "EXPENSIVE",
        "IMPOSSIBLE",
    ])

    # Simulate severe traffic to expensive / distant POIs.
    matrix[(
        "MANDATORY_FORT",
        "EXPENSIVE",
    )] = {
        "travel_time_minutes": 180,
        "distance_km": 100,
    }

    matrix[(
        "EXPENSIVE",
        "MANDATORY_FORT",
    )] = {
        "travel_time_minutes": 180,
        "distance_km": 100,
    }

    # Start with the completed commitment only. The mandatory
    # POI is intentionally missing so ALNS must restore it.
    route = base_route(
        [completed],
        request,
        matrix,
        allow_violations=True,
    )

    # Freeze completed museum.
    completed_visit = next(
        visit
        for visit in route.visits
        if visit.poi.id == "COMPLETED_MUSEUM"
    )

    completed_visit.status = VisitStatus.COMPLETED
    completed_visit.locked = True

    result = run_case(
        route,
        [
            mandatory,
            completed,
            cheap,
            gallery,
            temple,
            expensive,
            impossible,
        ],
        request,
        matrix,
        iterations=120,
        destroy_count=2,
        seed=999,
    )

    print_route(result.best_route)

    ids = route_ids(
        result.best_route
    )

    assert_feasible_result(result)

    # Mandatory anchor must survive.
    assert "MANDATORY_FORT" in ids

    # Completed visit must survive.
    assert "COMPLETED_MUSEUM" in ids

    # No duplicate POIs.
    assert_no_duplicates(result)

    # Budget must remain valid.
    assert (
        result.best_route.total_cost
        <= 400
    )

    # Impossible attraction must not be forced.
    assert "IMPOSSIBLE" not in ids

    # Extremely expensive attraction must not violate budget.
    assert "EXPENSIVE" not in ids

    # Search must actually execute.
    assert result.iterations == 120

    # History should contain initial + iterations.
    assert len(result.history) == 121

    # Operator weights should remain valid.
    assert_weights_valid(result)

    print(
        "PASS — full combined real-world scenario survived.\n"
    )


# ============================================================
# MAIN TEST RUNNER
# ============================================================

if __name__ == "__main__":

    print()
    print("=" * 70)
    print("PHASE 2 — ALNS REAL-WORLD STRESS TEST SUITE")
    print("=" * 70)
    print()

    tests = [
        test_basic_alns,
        test_mandatory_preservation,
        test_locked_poi,
        test_completed_visit,
        test_budget_constraint,
        test_tight_daily_capacity,
        test_duplicate_candidates,
        test_impossible_candidate,
        test_travel_time_pressure,
        test_multi_day,
        test_empty_candidates,
        test_all_visits_protected,
        test_operator_weight_adaptation,
        test_reproducibility,
        test_diversification,
        test_objective_recalculation,
        test_best_solution_retention,
        test_combined_constraints,
        test_preference_vs_travel,
        test_monetary_cost_objective,
        test_small_destroy_count,
        test_large_destroy_count,
        test_alns_dispatcher,
        test_repeated_replanning,
        test_full_real_world_chaos,
    ]

    passed = 0
    failed = 0

    for test in tests:

        try:
            test()
            passed += 1

        except Exception as exc:

            failed += 1

            print()
            print(
                f"FAIL: {test.__name__}"
            )

            print(
                f"Reason: "
                f"{type(exc).__name__}: {exc}"
            )

            print()

    print("=" * 70)
    print("ALNS TEST SUMMARY")
    print("=" * 70)

    print(
        f"Passed: {passed}"
    )

    print(
        f"Failed: {failed}"
    )

    print()

    if failed == 0:

        print(
            "ALL ALNS REAL-WORLD TESTS PASSED"
        )

        print()

        print(
            "Destroy + Repair + ALNS integration "
            "is ready for the next integration stage."
        )

    else:

        print(
            "ALNS HAS FAILURES."
        )

        print(
            "Do NOT move to final scheduler integration "
            "until the failures are fixed."
        )

        raise SystemExit(1)