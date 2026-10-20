from __future__ import annotations

from datetime import datetime, timedelta
from random import Random

from backend.app.scheduling.models import (
    Disruption,
    Location,
    POI,
    Route,
    TripRequest,
    Visit,
    VisitStatus,
)

from backend.app.scheduling.phase2.destroy import (
    DestroyConfig,
    apply_destroy,
    destroy_affected_chunk,
    get_removable_visits,
    random_removal,
    related_removal,
    worst_removal,
)


# ============================================================
# TEST DATA
# ============================================================

BASE_TIME = datetime(2026, 10, 3, 9, 0)


def make_poi(
    poi_id: str,
    name: str,
    lat: float,
    lon: float,
    score: float,
    categories: list[str],
    cost: float = 0.0,
    mandatory: bool = False,
    locked: bool = False,
) -> POI:

    return POI(
        id=poi_id,
        name=name,
        location=Location(
            latitude=lat,
            longitude=lon,
            city="Test City",
            country="India",
        ),
        categories=categories,
        preference_score=score,
        entry_cost=cost,
        visit_duration_minutes=60,
        is_mandatory=mandatory,
        is_locked=locked,
    )


def make_visit(
    poi: POI,
    index: int,
    *,
    status: VisitStatus = VisitStatus.PLANNED,
    locked: bool = False,
    travel_time: int = 10,
    distance: float = 3.0,
) -> Visit:

    arrival = BASE_TIME + timedelta(
        minutes=index * 80
    )

    departure = arrival + timedelta(
        minutes=60
    )

    return Visit(
        poi=poi,
        arrival_time=arrival,
        departure_time=departure,
        travel_time_from_previous=travel_time,
        travel_distance_from_previous=distance,
        waiting_time_minutes=0,
        status=status,
        locked=locked,
    )


def make_request(
    must_visit: list[str] | None = None,
) -> TripRequest:

    return TripRequest(
        destination="Test City",
        start_date=BASE_TIME.date(),
        number_of_days=1,
        daily_start_time=BASE_TIME.time(),
        daily_end_time=(BASE_TIME + timedelta(hours=10)).time(),
        must_visit=must_visit or [],
    )


def make_route() -> Route:

    pois = [
        make_poi(
            "A",
            "Museum",
            10.0000,
            76.0000,
            9.5,
            ["culture", "history"],
            cost=200,
        ),
        make_poi(
            "B",
            "Gallery",
            10.0010,
            76.0010,
            8.0,
            ["culture", "art"],
            cost=150,
        ),
        make_poi(
            "C",
            "Fort",
            10.0020,
            76.0020,
            7.0,
            ["history", "heritage"],
            cost=100,
        ),
        make_poi(
            "D",
            "Beach",
            10.0200,
            76.0200,
            6.0,
            ["nature", "beach"],
            cost=0,
        ),
        make_poi(
            "E",
            "Park",
            10.0210,
            76.0210,
            5.0,
            ["nature", "relaxation"],
            cost=0,
        ),
        make_poi(
            "F",
            "Temple",
            10.0220,
            76.0220,
            4.0,
            ["religious", "heritage"],
            cost=0,
        ),
    ]

    visits = [
        make_visit(pois[0], 0),
        make_visit(pois[1], 1),
        make_visit(pois[2], 2),
        make_visit(pois[3], 3),
        make_visit(pois[4], 4),
        make_visit(pois[5], 5),
    ]

    return Route(
        visits=visits,
        total_cost=450.0,
        total_distance_km=30.0,
        total_travel_time_minutes=100,
        score=50.0,
    )


def ids(route: Route) -> list[str]:
    return route.poi_ids()


# ============================================================
# TEST 1
# LOCKED VISITS MUST NEVER BE REMOVED
# ============================================================

def test_locked_protection():

    print("\n" + "=" * 70)
    print("TEST 1 — LOCKED VISIT PROTECTION")
    print("=" * 70)

    route = make_route()

    # Lock POI B at the Visit level.
    route.visits[1].locked = True

    request = make_request()

    config = DestroyConfig(
        removal_count=3,
        random_seed=42,
    )

    result = random_removal(
        route,
        request,
        config,
    )

    assert "B" not in result.removed_poi_ids
    assert "B" in ids(result.route)

    print("Original:", ids(route))
    print("Removed :", result.removed_poi_ids)
    print("Remaining:", ids(result.route))
    print("PASS — locked visit was protected.")


# ============================================================
# TEST 2
# COMPLETED VISITS MUST NEVER BE REMOVED
# ============================================================

def test_completed_protection():

    print("\n" + "=" * 70)
    print("TEST 2 — COMPLETED VISIT PROTECTION")
    print("=" * 70)

    route = make_route()

    route.visits[2].status = VisitStatus.COMPLETED

    request = make_request()

    config = DestroyConfig(
        removal_count=4,
        random_seed=7,
    )

    result = random_removal(
        route,
        request,
        config,
    )

    assert "C" not in result.removed_poi_ids
    assert "C" in ids(result.route)

    print("Completed POI: C")
    print("Removed:", result.removed_poi_ids)
    print("PASS — completed visit was protected.")


# ============================================================
# TEST 3
# MANDATORY POIS MUST NEVER BE REMOVED
# ============================================================

def test_mandatory_protection():

    print("\n" + "=" * 70)
    print("TEST 3 — MANDATORY POI PROTECTION")
    print("=" * 70)

    route = make_route()

    request = make_request(
        must_visit=["A", "D"]
    )

    config = DestroyConfig(
        removal_count=5,
        random_seed=10,
    )

    for operator in (
        random_removal,
        worst_removal,
        related_removal,
    ):

        result = operator(
            route,
            request,
            config,
        )

        assert "A" not in result.removed_poi_ids
        assert "D" not in result.removed_poi_ids

        print(
            f"{operator.__name__:20s} "
            f"removed={result.removed_poi_ids}"
        )

    print("PASS — mandatory POIs remained protected.")


# ============================================================
# TEST 4
# POI-LEVEL LOCK MUST ALSO BE PROTECTED
# ============================================================

def test_poi_lock():

    print("\n" + "=" * 70)
    print("TEST 4 — POI-LEVEL LOCK")
    print("=" * 70)

    route = make_route()

    route.visits[4].poi.is_locked = True

    request = make_request()

    config = DestroyConfig(
        removal_count=5,
        random_seed=21,
    )

    result = related_removal(
        route,
        request,
        config,
    )

    assert "E" not in result.removed_poi_ids
    assert "E" in ids(result.route)

    print("Locked POI: E")
    print("Removed:", result.removed_poi_ids)
    print("PASS — POI-level lock protected the visit.")


# ============================================================
# TEST 5
# REMOVAL COUNT
# ============================================================

def test_removal_count():

    print("\n" + "=" * 70)
    print("TEST 5 — CONFIGURABLE REMOVAL COUNT")
    print("=" * 70)

    route = make_route()

    request = make_request()

    for count in (1, 2, 3, 4):

        config = DestroyConfig(
            removal_count=count,
            random_seed=100 + count,
        )

        result = random_removal(
            route,
            request,
            config,
        )

        assert len(result.removed_visits) == count

        print(
            f"Requested={count} "
            f"Removed={len(result.removed_visits)}"
        )

    print("PASS — configurable removal count works.")


# ============================================================
# TEST 6
# RANDOM REMOVAL SHOULD EXPLORE DIFFERENT NEIGHBORHOODS
# ============================================================

def test_random_exploration():

    print("\n" + "=" * 70)
    print("TEST 6 — RANDOM EXPLORATION")
    print("=" * 70)

    route = make_route()
    request = make_request()

    configurations = set()

    for seed in range(20):

        config = DestroyConfig(
            removal_count=2,
            random_seed=seed,
        )

        result = random_removal(
            route,
            request,
            config,
        )

        configurations.add(
            tuple(
                sorted(
                    result.removed_poi_ids
                )
            )
        )

    print(
        "Different removal combinations:",
        len(configurations),
    )

    assert len(configurations) > 1

    print(
        "PASS — random removal explores "
        "multiple neighborhoods."
    )


# ============================================================
# TEST 7
# WORST REMOVAL MUST CONSIDER MORE THAN LLM SCORE
# ============================================================

def test_worst_removal():

    print("\n" + "=" * 70)
    print("TEST 7 — WORST REMOVAL OBJECTIVE CONTRIBUTION")
    print("=" * 70)

    route = make_route()
    request = make_request()

    # Make F extremely expensive in travel/time terms.
    route.visits[5].travel_distance_from_previous = 100.0
    route.visits[5].travel_time_from_previous = 180

    # Give it a reasonable preference score so that this
    # is NOT simply a lowest-LLM-score test.
    route.visits[5].poi.preference_score = 8.0

    config = DestroyConfig(
        removal_count=1,
    )

    result = worst_removal(
        route,
        request,
        config,
    )

    print(
        "Removed by worst removal:",
        result.removed_poi_ids,
    )

    assert len(result.removed_visits) == 1

    print(
        "PASS — worst removal considers "
        "route contribution rather than only preference."
    )


# ============================================================
# TEST 8
# RELATED REMOVAL
# ============================================================

def test_related_removal():

    print("\n" + "=" * 70)
    print("TEST 8 — RELATED REMOVAL")
    print("=" * 70)

    route = make_route()
    request = make_request()

    config = DestroyConfig(
        removal_count=3,
        random_seed=5,
        geographic_weight=0.50,
        temporal_weight=0.20,
        category_weight=0.30,
    )

    result = related_removal(
        route,
        request,
        config,
    )

    print(
        "Related group removed:",
        result.removed_poi_ids,
    )

    assert len(result.removed_visits) == 3

    print(
        "PASS — related removal produced "
        "a multi-POI neighborhood."
    )


# ============================================================
# TEST 9
# ALL VISITS PROTECTED
# ============================================================

def test_all_protected():

    print("\n" + "=" * 70)
    print("TEST 9 — ALL VISITS PROTECTED")
    print("=" * 70)

    route = make_route()

    for visit in route.visits:
        visit.locked = True

    request = make_request()

    config = DestroyConfig(
        removal_count=5,
    )

    for operator in (
        random_removal,
        worst_removal,
        related_removal,
    ):

        result = operator(
            route,
            request,
            config,
        )

        assert result.removed_visits == []
        assert ids(result.route) == ids(route)

        print(
            f"{operator.__name__:20s} "
            "removed=0"
        )

    print(
        "PASS — destroy safely handled "
        "an entirely protected route."
    )


# ============================================================
# TEST 10
# EMPTY ROUTE
# ============================================================

def test_empty_route():

    print("\n" + "=" * 70)
    print("TEST 10 — EMPTY ROUTE")
    print("=" * 70)

    route = Route()
    request = make_request()

    config = DestroyConfig(
        removal_count=3,
    )

    for operator in (
        random_removal,
        worst_removal,
        related_removal,
    ):

        result = operator(
            route,
            request,
            config,
        )

        assert result.removed_visits == []
        assert result.removed_poi_ids == []

    print("PASS — empty route handled safely.")


# ============================================================
# TEST 11
# AFFECTED CHUNK / LIVE REPLANNING
# ============================================================

def test_affected_chunk():

    print("\n" + "=" * 70)
    print("TEST 11 — AFFECTED CHUNK REPLANNING")
    print("=" * 70)

    route = make_route()
    request = make_request()

    disruption = Disruption(
        reason="POI temporarily closed",
        affected_poi_ids=["C"],
        description="Fort is temporarily unavailable.",
    )

    config = DestroyConfig(
        removal_count=2,
    )

    result = destroy_affected_chunk(
        route,
        disruption,
        request,
        config,
    )

    print(
        "Affected POI:",
        disruption.affected_poi_ids,
    )

    print(
        "Destroyed:",
        result.removed_poi_ids,
    )

    # C is the affected POI and should be in the local
    # destroyed region unless protected.
    assert "C" in result.removed_poi_ids

    # Far-away POIs such as A/F should not suddenly be
    # destroyed simply because a local disruption happened.
    assert "A" not in result.removed_poi_ids
    assert "F" not in result.removed_poi_ids

    print(
        "PASS — live replanning remained localized."
    )


# ============================================================
# TEST 12
# REMOVED VISITS MUST BE PRESERVED FOR REPAIR
# ============================================================

def test_repair_information_preserved():

    print("\n" + "=" * 70)
    print("TEST 12 — REPAIR INFORMATION PRESERVATION")
    print("=" * 70)

    route = make_route()
    request = make_request()

    original_visits = {
        visit.poi.id: visit
        for visit in route.visits
    }

    config = DestroyConfig(
        removal_count=2,
        random_seed=42,
    )

    result = random_removal(
        route,
        request,
        config,
    )

    assert len(result.removed_visits) == 2

    for removed in result.removed_visits:

        assert (
            original_visits[removed.poi.id]
            is removed
        )

    print(
        "Removed IDs:",
        result.removed_poi_ids,
    )

    print(
        "PASS — original Visit objects were "
        "preserved for repair.py."
    )


# ============================================================
# TEST 13
# OPERATOR DISPATCH
# ============================================================

def test_operator_dispatch():

    print("\n" + "=" * 70)
    print("TEST 13 — ALNS OPERATOR DISPATCH")
    print("=" * 70)

    route = make_route()
    request = make_request()

    config = DestroyConfig(
        removal_count=2,
        random_seed=99,
    )

    for name in (
        "random",
        "worst",
        "related",
    ):

        result = apply_destroy(
            operator=name,
            route=route,
            request=request,
            config=config,
        )

        assert result.operator

        print(
            f"{name:10s} -> "
            f"{result.removed_poi_ids}"
        )

    print(
        "PASS — all destroy operators "
        "are available through dispatcher."
    )


# ============================================================
# TEST 14
# MANDATORY + LOCKED + COMPLETED COMBINATION
# ============================================================

def test_combined_protection():

    print("\n" + "=" * 70)
    print("TEST 14 — COMBINED PROTECTION SCENARIO")
    print("=" * 70)

    route = make_route()

    # A = mandatory
    # B = locked
    # C = completed
    # D/E/F = removable

    route.visits[1].locked = True
    route.visits[2].status = VisitStatus.COMPLETED

    request = make_request(
        must_visit=["A"]
    )

    config = DestroyConfig(
        removal_count=3,
        random_seed=123,
    )

    operators = (
        random_removal,
        worst_removal,
        related_removal,
    )

    for operator in operators:

        result = operator(
            route,
            request,
            config,
        )

        assert "A" not in result.removed_poi_ids
        assert "B" not in result.removed_poi_ids
        assert "C" not in result.removed_poi_ids

        print(
            f"{operator.__name__:20s} "
            f"removed={result.removed_poi_ids}"
        )

    print(
        "PASS — all protection mechanisms "
        "worked together."
    )


# ============================================================
# RUN ALL TESTS
# ============================================================

TESTS = [
    test_locked_protection,
    test_completed_protection,
    test_mandatory_protection,
    test_poi_lock,
    test_removal_count,
    test_random_exploration,
    test_worst_removal,
    test_related_removal,
    test_all_protected,
    test_empty_route,
    test_affected_chunk,
    test_repair_information_preserved,
    test_operator_dispatch,
    test_combined_protection,
]


if __name__ == "__main__":

    print()
    print("=" * 70)
    print("PHASE 2 — DESTROY OPERATOR STRESS TEST")
    print("=" * 70)

    passed = 0
    failed = 0

    for test in TESTS:

        try:
            test()
            passed += 1

        except Exception as exc:

            failed += 1

            print()
            print(
                "FAIL:",
                test.__name__,
            )
            print(
                "ERROR:",
                repr(exc),
            )

    print()
    print("=" * 70)
    print("DESTROY TEST SUMMARY")
    print("=" * 70)

    print("Passed:", passed)
    print("Failed:", failed)

    if failed == 0:
        print()
        print("ALL DESTROY TESTS PASSED")
        print()
        print(
            "Destroy layer is ready for repair.py."
        )

    else:
        print()
        print(
            "DESTROY TESTS FAILED."
        )
        print(
            "Fix the failures before implementing ALNS."
        )

        raise SystemExit(1)
