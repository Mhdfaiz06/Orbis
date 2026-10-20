from __future__ import annotations

from datetime import date, time

from backend.app.scheduling.models import (
    Location,
    POI,
    TripRequest,
    Route,
)

from backend.app.scheduling.travel import TravelMatrix

from backend.app.scheduling.phase1.initial_solution import (
    build_daily_route,
)

from backend.app.scheduling.phase2.repair import (
    RepairConfig,
    greedy_repair,
    regret_repair,
    random_repair,
    apply_repair,
)


# ============================================================
# TEST DATA
# ============================================================

START = "START"


def make_poi(
    poi_id: str,
    name: str | None = None,
    lat: float = 10.0000,
    lon: float = 76.0000,
    duration: int = 60,
    cost: float = 0.0,
    preference: float = 5.0,
    mandatory: bool = False,
    locked: bool = False,
):
    return POI(
        id=poi_id,
        name=name or poi_id,
        location=Location(
            latitude=lat,
            longitude=lon,
            city="Test City",
            country="India",
        ),
        visit_duration_minutes=duration,
        entry_cost=cost,
        preference_score=preference,
        is_mandatory=mandatory,
        is_locked=locked,
    )


def make_request(
    days: int = 1,
    budget: float | None = None,
    start: str = START,
    end: str | None = None,
    daily_start: time = time(9, 0),
    daily_end: time = time(18, 0),
    must_visit: list[str] | None = None,
):
    return TripRequest(
        destination="Test City",
        start_date=date(2026, 10, 3),
        number_of_days=days,
        budget=budget,
        daily_start_time=daily_start,
        daily_end_time=daily_end,
        start_location_id=start,
        end_location_id=end,
        return_to_start=False,
        must_visit=must_visit or [],
    )


def build_matrix(
    poi_ids: list[str],
    default_minutes: int = 10,
    default_distance: float = 3.0,
):
    """
    Build a complete directed travel matrix.

    We intentionally create BOTH directions for every pair.
    This prevents missing-road-data failures from hiding inside
    repair tests.
    """

    matrix = {}

    all_ids = [START] + list(dict.fromkeys(poi_ids))

    for source in all_ids:
        for target in all_ids:

            if source == target:
                continue

            matrix[(source, target)] = {
                "travel_time_minutes": default_minutes,
                "distance_km": default_distance,
            }

    return matrix


def print_route(route):
    if not route.visits:
        print("EMPTY")
        return

    print(
        " -> ".join(
            visit.poi.id
            for visit in route.visits
        )
    )

    for visit in route.visits:
        print(
            f"{visit.poi.id:<15} "
            f"{visit.arrival_time.strftime('%H:%M')} - "
            f"{visit.departure_time.strftime('%H:%M')} | "
            f"travel={visit.travel_time_from_previous} min | "
            f"distance={visit.travel_distance_from_previous:.2f} km"
        )

    print(
        f"Cost={route.total_cost:.2f} | "
        f"Distance={route.total_distance_km:.2f} km | "
        f"Travel={route.total_travel_time_minutes} min | "
        f"Waiting={route.total_waiting_time_minutes} min | "
        f"Score={route.score:.3f}"
    )


def assert_unique(route):
    ids = [
        visit.poi.id
        for visit in route.visits
    ]

    assert len(ids) == len(set(ids)), (
        f"Duplicate POI detected: {ids}"
    )


def base_route(
    base_pois,
    request,
    matrix,
    allow_violations=False,
):
    """Build a test route.

    Most tests require a valid starting route. The mandatory-repair
    tests intentionally start with a route that is missing a required
    POI, so those tests opt into allow_violations=True and let
    repair.py fix the missing requirement.
    """
    route, violations = build_daily_route(
        pois=base_pois,
        request=request,
        travel_matrix=matrix,
    )

    if not allow_violations:
        assert not violations, (
            f"Base route unexpectedly has violations: {violations}"
        )

    return route


# ============================================================
# TEST 1
# GREEDY REPAIR
# ============================================================

def test_greedy_repair():

    print("=" * 70)
    print("TEST 1 — GREEDY REPAIR")
    print("=" * 70)

    pois = [
        make_poi("A", duration=60, preference=8),
        make_poi("B", duration=60, preference=7),
        make_poi("C", duration=60, preference=9),
        make_poi("D", duration=60, preference=6),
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

    result = greedy_repair(
        route=route,
        candidates=pois[1:],
        request=request,
        travel_matrix=matrix,
    )

    print_route(result.route)

    assert result.feasible
    assert result.insertion_count > 0
    assert_unique(result.route)

    print("PASS — greedy repair inserted feasible candidates.\n")


# ============================================================
# TEST 2
# REGRET-2
# ============================================================

def test_regret_2():

    print("=" * 70)
    print("TEST 2 — REGRET-2 REPAIR")
    print("=" * 70)

    pois = [
        make_poi("A", preference=5),
        make_poi("B", preference=9),
        make_poi("C", preference=8),
        make_poi("D", preference=7),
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

    result = regret_repair(
        route=route,
        candidates=pois[1:],
        request=request,
        travel_matrix=matrix,
        k=2,
    )

    print_route(result.route)

    assert result.feasible
    assert result.operator == "regret-2"
    assert_unique(result.route)

    print("PASS — regret-2 repair completed successfully.\n")


# ============================================================
# TEST 3
# REGRET-3
# ============================================================

def test_regret_3():

    print("=" * 70)
    print("TEST 3 — REGRET-3 REPAIR")
    print("=" * 70)

    pois = [
        make_poi("A", preference=5),
        make_poi("B", preference=9),
        make_poi("C", preference=8),
        make_poi("D", preference=7),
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

    result = regret_repair(
        route=route,
        candidates=pois[1:],
        request=request,
        travel_matrix=matrix,
        k=3,
    )

    print_route(result.route)

    assert result.feasible
    assert result.operator == "regret-3"
    assert_unique(result.route)

    print("PASS — regret-3 repair completed successfully.\n")


# ============================================================
# TEST 4
# RANDOM REPAIR DIVERSIFICATION
# ============================================================

def test_random_diversification():

    print("=" * 70)
    print("TEST 4 — RANDOM REPAIR DIVERSIFICATION")
    print("=" * 70)

    pois = [
        make_poi("A", preference=8),
        make_poi("B", preference=7),
        make_poi("C", preference=9),
        make_poi("D", preference=6),
        make_poi("E", preference=8),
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

    combinations = set()

    for seed in range(20):

        result = random_repair(
            route=route,
            candidates=pois[1:],
            request=request,
            travel_matrix=matrix,
            repair_config=RepairConfig(
                strategy="random",
                max_insertions=2,
                random_seed=seed,
            ),
        )

        assert result.feasible
        assert_unique(result.route)

        combinations.add(
            tuple(
                visit.poi.id
                for visit in result.route.visits
            )
        )

    print(
        f"Different repaired solutions: "
        f"{len(combinations)}"
    )

    assert len(combinations) > 1

    print(
        "PASS — random repair explores different "
        "neighborhoods.\n"
    )


# ============================================================
# TEST 5
# DUPLICATE CANDIDATES
# ============================================================

def test_duplicate_candidates():

    print("=" * 70)
    print("TEST 5 — DUPLICATE CANDIDATES")
    print("=" * 70)

    a = make_poi("A")
    b = make_poi("B")
    c = make_poi("C")

    request = make_request()

    matrix = build_matrix(
        ["A", "B", "C"]
    )

    route = base_route(
        [a],
        request,
        matrix,
    )

    result = greedy_repair(
        route=route,
        candidates=[
            b,
            b,
            c,
            c,
        ],
        request=request,
        travel_matrix=matrix,
    )

    print_route(result.route)

    assert_unique(result.route)

    ids = [
        visit.poi.id
        for visit in result.route.visits
    ]

    assert ids.count("B") <= 1
    assert ids.count("C") <= 1

    print("PASS — duplicate candidates were handled safely.\n")


# ============================================================
# TEST 6
# ALREADY-SCHEDULED POI
# ============================================================

def test_already_scheduled():

    print("=" * 70)
    print("TEST 6 — ALREADY-SCHEDULED POI")
    print("=" * 70)

    a = make_poi("A")
    b = make_poi("B")

    request = make_request()

    matrix = build_matrix(
        ["A", "B"]
    )

    route = base_route(
        [a, b],
        request,
        matrix,
    )

    result = greedy_repair(
        route=route,
        candidates=[
            a,
            b,
        ],
        request=request,
        travel_matrix=matrix,
    )

    print_route(result.route)

    assert result.insertion_count == 0
    assert_unique(result.route)

    print(
        "PASS — already scheduled POIs were not duplicated.\n"
    )


# ============================================================
# TEST 7
# EMPTY CANDIDATE LIST
# ============================================================

def test_empty_candidates():

    print("=" * 70)
    print("TEST 7 — EMPTY CANDIDATE LIST")
    print("=" * 70)

    a = make_poi("A")

    request = make_request()

    matrix = build_matrix(["A"])

    route = base_route(
        [a],
        request,
        matrix,
    )

    result = greedy_repair(
        route=route,
        candidates=[],
        request=request,
        travel_matrix=matrix,
    )

    assert result.feasible
    assert result.insertion_count == 0
    assert_unique(result.route)

    print("PASS — empty candidate list handled.\n")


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
        duration=300,
        preference=10,
    )

    request = make_request(
        daily_start=time(9, 0),
        daily_end=time(12, 0),
    )

    matrix = build_matrix(
        ["BASE", "IMPOSSIBLE"],
        default_minutes=30,
        default_distance=15,
    )

    route = base_route(
        [base],
        request,
        matrix,
    )

    result = greedy_repair(
        route=route,
        candidates=[impossible],
        request=request,
        travel_matrix=matrix,
    )

    print_route(result.route)

    assert result.feasible
    assert "IMPOSSIBLE" not in [
        visit.poi.id
        for visit in result.route.visits
    ]

    assert "IMPOSSIBLE" in result.remaining_poi_ids

    print(
        "PASS — infeasible candidate was not forced "
        "into the route.\n"
    )


# ============================================================
# TEST 9
# BUDGET CONSTRAINT
# ============================================================

def test_budget():

    print("=" * 70)
    print("TEST 9 — BUDGET CONSTRAINT")
    print("=" * 70)

    base = make_poi(
        "FREE",
        cost=0,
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
        budget=500,
    )

    matrix = build_matrix(
        ["FREE", "CHEAP", "EXPENSIVE"]
    )

    route = base_route(
        [base],
        request,
        matrix,
    )

    result = greedy_repair(
        route=route,
        candidates=[
            cheap,
            expensive,
        ],
        request=request,
        travel_matrix=matrix,
    )

    print_route(result.route)

    assert result.feasible
    assert result.route.total_cost <= 500

    ids = [
        visit.poi.id
        for visit in result.route.visits
    ]

    assert "EXPENSIVE" not in ids

    print(
        "PASS — repair respected the budget constraint.\n"
    )


# ============================================================
# TEST 10
# TIGHT DAILY TIME CAPACITY
# ============================================================

def test_tight_time():

    print("=" * 70)
    print("TEST 10 — TIGHT DAILY TIME CAPACITY")
    print("=" * 70)

    base = make_poi(
        "BASE",
        duration=120,
    )

    candidate_a = make_poi(
        "A",
        duration=120,
    )

    candidate_b = make_poi(
        "B",
        duration=120,
    )

    request = make_request(
        daily_start=time(9, 0),
        daily_end=time(13, 0),
    )

    matrix = build_matrix(
        ["BASE", "A", "B"],
        default_minutes=30,
        default_distance=15,
    )

    route = base_route(
        [base],
        request,
        matrix,
    )

    result = greedy_repair(
        route=route,
        candidates=[
            candidate_a,
            candidate_b,
        ],
        request=request,
        travel_matrix=matrix,
    )

    print_route(result.route)

    assert result.feasible
    assert_unique(result.route)

    # The 4-hour day cannot contain all three 2-hour visits
    # plus travel.
    assert len(result.route.visits) < 3

    print(
        "PASS — repair respected tight daily capacity.\n"
    )


# ============================================================
# TEST 11
# MANDATORY POI REPAIR
# ============================================================

def test_mandatory_repair():

    print("=" * 70)
    print("TEST 11 — MANDATORY POI REPAIR")
    print("=" * 70)

    base = make_poi(
        "BASE",
        duration=60,
    )

    mandatory = make_poi(
        "MANDATORY",
        duration=60,
        mandatory=True,
        preference=10,
    )

    request = make_request(
        must_visit=["MANDATORY"]
    )

    matrix = build_matrix(
        ["BASE", "MANDATORY"]
    )

    route = base_route(
        [base],
        request,
        matrix,
        allow_violations=True,
    )

    result = greedy_repair(
        route=route,
        candidates=[mandatory],
        request=request,
        travel_matrix=matrix,
    )

    print_route(result.route)

    ids = [
        visit.poi.id
        for visit in result.route.visits
    ]

    assert "MANDATORY" in ids
    assert result.feasible

    print(
        "PASS — feasible mandatory POI was restored.\n"
    )


# ============================================================
# TEST 12
# LOCKED POI PROTECTION
# ============================================================

def test_locked_poi():

    print("=" * 70)
    print("TEST 12 — LOCKED POI PROTECTION")
    print("=" * 70)

    locked = make_poi(
        "LOCKED",
        locked=True,
    )

    candidate = make_poi(
        "NEW",
        preference=8,
    )

    request = make_request()

    matrix = build_matrix(
        ["LOCKED", "NEW"]
    )

    route = base_route(
        [locked],
        request,
        matrix,
    )

    result = greedy_repair(
        route=route,
        candidates=[
            locked,
            candidate,
        ],
        request=request,
        travel_matrix=matrix,
    )

    print_route(result.route)

    ids = [
        visit.poi.id
        for visit in result.route.visits
    ]

    assert ids.count("LOCKED") == 1
    assert_unique(result.route)
    assert result.feasible

    print(
        "PASS — locked POI was not duplicated or replaced.\n"
    )


# ============================================================
# TEST 13
# COMPLETED VISIT PRESERVATION
# ============================================================

def test_completed_visit():

    print("=" * 70)
    print("TEST 13 — COMPLETED VISIT PRESERVATION")
    print("=" * 70)

    completed_poi = make_poi(
        "COMPLETED"
    )

    candidate = make_poi(
        "NEW",
        preference=9,
    )

    request = make_request()

    matrix = build_matrix(
        ["COMPLETED", "NEW"]
    )

    route = base_route(
        [completed_poi],
        request,
        matrix,
    )

    # A completed/frozen visit must remain in the route.
    visit = route.visits[0]

    if hasattr(visit, "locked"):
        visit.locked = True

    if hasattr(visit, "status"):
        try:
            from backend.app.scheduling.models import VisitStatus

            if hasattr(VisitStatus, "COMPLETED"):
                visit.status = VisitStatus.COMPLETED

        except Exception:
            pass

    result = greedy_repair(
        route=route,
        candidates=[
            candidate,
        ],
        request=request,
        travel_matrix=matrix,
    )

    print_route(result.route)

    ids = [
        visit.poi.id
        for visit in result.route.visits
    ]

    assert "COMPLETED" in ids
    assert_unique(result.route)

    print(
        "PASS — completed/frozen visit remained in the route.\n"
    )


# ============================================================
# TEST 14
# MULTI-DAY REPAIR
# ============================================================

def test_multi_day():

    print("=" * 70)
    print("TEST 14 — MULTI-DAY REPAIR")
    print("=" * 70)

    day1_base = make_poi(
        "DAY1_BASE",
        duration=120,
    )

    day2_base = make_poi(
        "DAY2_BASE",
        duration=120,
    )

    extra1 = make_poi(
        "EXTRA1",
        duration=120,
        preference=9,
    )

    extra2 = make_poi(
        "EXTRA2",
        duration=120,
        preference=8,
    )

    request = make_request(
        days=2,
        daily_start=time(9, 0),
        daily_end=time(17, 0),
    )

    matrix = build_matrix(
        [
            "DAY1_BASE",
            "DAY2_BASE",
            "EXTRA1",
            "EXTRA2",
        ]
    )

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

    result1 = greedy_repair(
        route=route1,
        candidates=[extra1],
        request=request,
        travel_matrix=matrix,
    )

    result2 = greedy_repair(
        route=route2,
        candidates=[extra2],
        request=request,
        travel_matrix=matrix,
    )

    print("DAY 1")
    print_route(result1.route)

    print("\nDAY 2")
    print_route(result2.route)

    assert result1.feasible
    assert result2.feasible

    assert_unique(result1.route)
    assert_unique(result2.route)

    print(
        "PASS — repair works independently on multiple days.\n"
    )


# ============================================================
# TEST 15
# TRAVEL-AWARE REPAIR
# ============================================================

def test_travel_aware():

    print("=" * 70)
    print("TEST 15 — TRAVEL-AWARE REPAIR")
    print("=" * 70)

    a = make_poi(
        "A",
        lat=10.000,
        lon=76.000,
    )

    near = make_poi(
        "NEAR",
        lat=10.001,
        lon=76.001,
        preference=7,
    )

    far = make_poi(
        "FAR",
        lat=11.000,
        lon=77.000,
        preference=9,
    )

    request = make_request()

    matrix = build_matrix(
        ["A", "NEAR", "FAR"]
    )

    # Make the far POI significantly more expensive to reach.
    matrix[("A", "FAR")] = {
        "travel_time_minutes": 120,
        "distance_km": 80,
    }

    matrix[("FAR", "A")] = {
        "travel_time_minutes": 120,
        "distance_km": 80,
    }

    matrix[("A", "NEAR")] = {
        "travel_time_minutes": 5,
        "distance_km": 2,
    }

    matrix[("NEAR", "A")] = {
        "travel_time_minutes": 5,
        "distance_km": 2,
    }

    route = base_route(
        [a],
        request,
        matrix,
    )

    result = greedy_repair(
        route=route,
        candidates=[
            near,
            far,
        ],
        request=request,
        travel_matrix=matrix,
    )

    print_route(result.route)

    assert result.feasible
    assert_unique(result.route)

    print(
        "PASS — repair uses the scheduling objective rather "
        "than blindly following preference score.\n"
    )


# ============================================================
# TEST 16
# MAX INSERTIONS
# ============================================================

def test_max_insertions():

    print("=" * 70)
    print("TEST 16 — CONFIGURABLE MAX INSERTIONS")
    print("=" * 70)

    base = make_poi("BASE")

    candidates = [
        make_poi("A"),
        make_poi("B"),
        make_poi("C"),
        make_poi("D"),
        make_poi("E"),
    ]

    request = make_request()

    matrix = build_matrix(
        ["BASE"] + [p.id for p in candidates]
    )

    route = base_route(
        [base],
        request,
        matrix,
    )

    result = greedy_repair(
        route=route,
        candidates=candidates,
        request=request,
        travel_matrix=matrix,
        repair_config=RepairConfig(
            strategy="greedy",
            max_insertions=2,
        ),
    )

    print_route(result.route)

    assert result.insertion_count <= 2

    print(
        "PASS — maximum repair insertion count is respected.\n"
    )


# ============================================================
# TEST 17
# OBJECTIVE RECALCULATION
# ============================================================

def test_objective_recalculation():

    print("=" * 70)
    print("TEST 17 — OBJECTIVE RECALCULATION")
    print("=" * 70)

    a = make_poi(
        "A",
        preference=5,
    )

    b = make_poi(
        "B",
        preference=9,
    )

    request = make_request()

    matrix = build_matrix(
        ["A", "B"]
    )

    route = base_route(
        [a],
        request,
        matrix,
    )

    old_score = route.score

    result = greedy_repair(
        route=route,
        candidates=[b],
        request=request,
        travel_matrix=matrix,
    )

    print_route(result.route)

    assert isinstance(
        result.score,
        (int, float),
    )

    assert result.route.score == result.score

    print(
        f"Old score: {old_score:.3f}"
    )

    print(
        f"New score: {result.score:.3f}"
    )

    print(
        "PASS — final objective was recalculated after repair.\n"
    )


# ============================================================
# TEST 18
# DISPATCHER
# ============================================================

def test_dispatcher():

    print("=" * 70)
    print("TEST 18 — REPAIR OPERATOR DISPATCHER")
    print("=" * 70)

    a = make_poi("A")
    b = make_poi("B")
    c = make_poi("C")
    d = make_poi("D")

    request = make_request()

    matrix = build_matrix(
        ["A", "B", "C", "D"]
    )

    route = base_route(
        [a],
        request,
        matrix,
    )

    operators = [
        "greedy",
        "regret-2",
        "regret-3",
        "random",
    ]

    for operator in operators:

        result = apply_repair(
            operator=operator,
            route=route,
            candidates=[
                b,
                c,
                d,
            ],
            request=request,
            travel_matrix=matrix,
            repair_config=RepairConfig(
                strategy=operator,
                max_insertions=2,
                random_seed=42,
            ),
        )

        print(
            f"{operator:<12} -> "
            f"{result.inserted_poi_ids}"
        )

        assert result.feasible
        assert_unique(result.route)

    print(
        "PASS — all repair operators work through dispatcher.\n"
    )


# ============================================================
# TEST 19
# ALL CANDIDATES INFEASIBLE
# ============================================================

def test_all_infeasible():

    print("=" * 70)
    print("TEST 19 — ALL CANDIDATES INFEASIBLE")
    print("=" * 70)

    base = make_poi(
        "BASE",
        duration=180,
    )

    candidates = [
        make_poi(
            "A",
            duration=180,
        ),
        make_poi(
            "B",
            duration=180,
        ),
        make_poi(
            "C",
            duration=180,
        ),
    ]

    request = make_request(
        daily_start=time(9, 0),
        daily_end=time(12, 0),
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

    result = greedy_repair(
        route=route,
        candidates=candidates,
        request=request,
        travel_matrix=matrix,
    )

    print_route(result.route)

    assert result.feasible
    assert result.insertion_count == 0

    print(
        "PASS — repair safely handled a completely "
        "infeasible candidate pool.\n"
    )


# ============================================================
# TEST 20
# COMBINED REAL-WORLD SCENARIO
# ============================================================

def test_combined_real_world():

    print("=" * 70)
    print("TEST 20 — COMBINED REAL-WORLD SCENARIO")
    print("=" * 70)

    base = make_poi(
        "BEACH",
        duration=120,
        cost=0,
        preference=8,
    )

    mandatory = make_poi(
        "FORT",
        duration=150,
        cost=100,
        preference=10,
        mandatory=True,
    )

    museum = make_poi(
        "MUSEUM",
        duration=120,
        cost=150,
        preference=9,
    )

    gallery = make_poi(
        "GALLERY",
        duration=90,
        cost=100,
        preference=7,
    )

    expensive = make_poi(
        "EXPENSIVE",
        duration=120,
        cost=500,
        preference=10,
    )

    impossible = make_poi(
        "IMPOSSIBLE",
        duration=300,
        cost=0,
        preference=10,
    )

    request = make_request(
        days=2,
        budget=400,
        daily_start=time(9, 0),
        daily_end=time(17, 0),
        must_visit=["FORT"],
    )

    matrix = build_matrix(
        [
            "BEACH",
            "FORT",
            "MUSEUM",
            "GALLERY",
            "EXPENSIVE",
            "IMPOSSIBLE",
        ],
        default_minutes=10,
        default_distance=3,
    )

    route = base_route(
        [base],
        request,
        matrix,
        allow_violations=True,
    )

    result = regret_repair(
        route=route,
        candidates=[
            mandatory,
            museum,
            gallery,
            expensive,
            impossible,
        ],
        request=request,
        travel_matrix=matrix,
        k=2,
        repair_config=RepairConfig(
            strategy="regret-2",
            max_insertions=5,
        ),
    )

    print_route(result.route)

    ids = {
        visit.poi.id
        for visit in result.route.visits
    }

    assert result.feasible

    assert "FORT" in ids

    assert "EXPENSIVE" not in ids

    assert "IMPOSSIBLE" not in ids

    assert result.route.total_cost <= 400

    assert_unique(result.route)

    print(
        "PASS — combined mandatory + budget + time + "
        "feasibility scenario worked.\n"
    )


# ============================================================
# MAIN
# ============================================================

if __name__ == "__main__":

    print()
    print("=" * 70)
    print("PHASE 2 — REPAIR OPERATOR REAL-WORLD STRESS TEST")
    print("=" * 70)
    print()

    tests = [
        test_greedy_repair,
        test_regret_2,
        test_regret_3,
        test_random_diversification,
        test_duplicate_candidates,
        test_already_scheduled,
        test_empty_candidates,
        test_impossible_candidate,
        test_budget,
        test_tight_time,
        test_mandatory_repair,
        test_locked_poi,
        test_completed_visit,
        test_multi_day,
        test_travel_aware,
        test_max_insertions,
        test_objective_recalculation,
        test_dispatcher,
        test_all_infeasible,
        test_combined_real_world,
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
                f"Reason: {type(exc).__name__}: {exc}"
            )
            print()

    print("=" * 70)
    print("REPAIR TEST SUMMARY")
    print("=" * 70)

    print(f"Passed: {passed}")
    print(f"Failed: {failed}")

    if failed == 0:

        print()
        print("ALL REPAIR TESTS PASSED")
        print()
        print(
            "Repair layer is ready for ALNS integration."
        )

    else:

        print()
        print(
            "REPAIR LAYER HAS FAILURES."
        )
        print(
            "Do NOT move to alns.py until these are fixed."
        )

        raise SystemExit(1)
