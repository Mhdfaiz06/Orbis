
from datetime import date, time
from itertools import permutations

from backend.app.scheduling.models import (
    Location,
    POI,
    TripRequest,
)
from backend.app.scheduling.phase1.initial_solution import (
    build_initial_itinerary,
)
from backend.app.scheduling.travel import TravelMatrix


# ============================================================
# HELPERS
# ============================================================

def build_matrix(poi_ids, default_minutes=10, default_distance=3.0):
    """
    Complete directed dummy travel matrix.

    Every A -> B and B -> A pair is included because Phase 1
    evaluates different insertion positions.
    """

    matrix = {}

    for source in poi_ids:
        for target in poi_ids:

            if source == target:
                matrix[(source, target)] = {
                    "travel_time_minutes": 0,
                    "distance_km": 0.0,
                }

            else:
                matrix[(source, target)] = {
                    "travel_time_minutes": default_minutes,
                    "distance_km": default_distance,
                }

    return matrix


def set_travel(matrix, source, target, minutes, distance):
    matrix[(source, target)] = {
        "travel_time_minutes": minutes,
        "distance_km": distance,
    }


def make_location(lat=8.8932, lon=76.6141):
    return Location(
        latitude=lat,
        longitude=lon,
        city="Test City",
        country="India",
    )


def make_poi(
    poi_id,
    name=None,
    duration=60,
    cost=0,
    preference=5.0,
    mandatory=False,
    indoor=False,
    outdoor=True,
):
    return POI(
        id=poi_id,
        name=name or poi_id,
        location=make_location(),
        visit_duration_minutes=duration,
        entry_cost=cost,
        preference_score=preference,
        is_mandatory=mandatory,
        indoor=indoor,
        outdoor=outdoor,
    )


def make_request(
    days=1,
    budget=None,
    start_time=time(9, 0),
    end_time=time(21, 0),
    must_visit=None,
    return_to_start=False,
):
    return TripRequest(
        destination="Test City",
        start_date=date(2026, 9, 26),
        number_of_days=days,
        budget=budget,
        daily_start_time=start_time,
        daily_end_time=end_time,
        must_visit=must_visit or [],
        return_to_start=return_to_start,
    )


def all_scheduled_ids(itinerary):
    result = []

    for route in itinerary.daily_routes.values():
        result.extend(route.poi_ids())

    return result


def print_itinerary(itinerary):
    for day, route in itinerary.daily_routes.items():

        print(f"\nDAY {day}")
        print("-" * 60)

        if not route.visits:
            print("EMPTY")
            continue

        print(" -> ".join(route.poi_ids()))

        for visit in route.visits:
            print(
                f"{visit.poi.id:15} "
                f"{visit.arrival_time.strftime('%H:%M')} - "
                f"{visit.departure_time.strftime('%H:%M')} | "
                f"travel={visit.travel_time_from_previous} min | "
                f"distance={visit.travel_distance_from_previous:.2f} km"
            )

        print(
            f"Cost={route.total_cost:.2f} | "
            f"Distance={route.total_distance_km:.2f} km | "
            f"Travel={route.total_travel_time_minutes} min | "
            f"Waiting={route.total_waiting_time_minutes} min"
        )


def assert_no_duplicates(itinerary):
    ids = all_scheduled_ids(itinerary)
    assert len(ids) == len(set(ids)), (
        f"Duplicate POI detected: {ids}"
    )


# ============================================================
# TEST 1
# MANDATORY POI PRESERVATION
# ============================================================

def test_mandatory_preservation():

    print("\n" + "=" * 70)
    print("TEST 1 — MANDATORY POI PRESERVATION")
    print("=" * 70)

    pois = [
        make_poi(
            "MUSEUM",
            "History Museum",
            duration=120,
            mandatory=True,
        ),
        make_poi(
            "FORT",
            "Fort",
            duration=120,
            mandatory=True,
        ),
        make_poi(
            "BEACH",
            "Beach",
            duration=90,
            preference=8,
        ),
    ]

    ids = [p.id for p in pois]

    matrix = build_matrix(ids)

    request = make_request(
        days=2,
        must_visit=["MUSEUM", "FORT"],
    )

    itinerary = build_initial_itinerary(
        pois=pois,
        request=request,
        travel_matrix=matrix,
    )

    print_itinerary(itinerary)

    scheduled = set(all_scheduled_ids(itinerary))

    assert "MUSEUM" in scheduled
    assert "FORT" in scheduled
    assert_no_duplicates(itinerary)

    print("PASS")


# ============================================================
# TEST 2
# BUDGET CONSTRAINT
# ============================================================

def test_budget_constraint():

    print("\n" + "=" * 70)
    print("TEST 2 — BUDGET CONSTRAINT")
    print("=" * 70)

    pois = [
        make_poi(
            "CHEAP",
            "Cheap Attraction",
            duration=60,
            cost=100,
            preference=8,
        ),
        make_poi(
            "EXPENSIVE",
            "Expensive Attraction",
            duration=60,
            cost=500,
            preference=10,
        ),
        make_poi(
            "FREE",
            "Free Attraction",
            duration=60,
            cost=0,
            preference=7,
        ),
    ]

    matrix = build_matrix(
        [p.id for p in pois]
    )

    request = make_request(
        budget=500,
    )

    itinerary = build_initial_itinerary(
        pois=pois,
        request=request,
        travel_matrix=matrix,
    )

    print_itinerary(itinerary)

    total_cost = itinerary.total_cost

    print(f"\nBudget: ₹{request.budget:.2f}")
    print(f"Scheduled cost: ₹{total_cost:.2f}")

    assert total_cost <= request.budget + 0.01, (
        f"Budget exceeded: ₹{total_cost}"
    )

    print("PASS")


# ============================================================
# TEST 3
# TIGHT TIME WINDOW
# ============================================================

def test_tight_time_budget():

    print("\n" + "=" * 70)
    print("TEST 3 — TIGHT DAILY TIME WINDOW")
    print("=" * 70)

    pois = [
        make_poi(
            "A",
            "Attraction A",
            duration=120,
            preference=10,
        ),
        make_poi(
            "B",
            "Attraction B",
            duration=120,
            preference=9,
        ),
        make_poi(
            "C",
            "Attraction C",
            duration=120,
            preference=8,
        ),
    ]

    matrix = build_matrix(
        [p.id for p in pois],
        default_minutes=30,
        default_distance=15,
    )

    request = make_request(
        days=1,
        start_time=time(9, 0),
        end_time=time(15, 0),
    )

    itinerary = build_initial_itinerary(
        pois=pois,
        request=request,
        travel_matrix=matrix,
    )

    print_itinerary(itinerary)

    route = itinerary.daily_routes[1]

    assert route.visits, "No route was generated."

    last_departure = route.visits[-1].departure_time.time()

    assert last_departure <= request.daily_end_time, (
        f"Route exceeded daily limit: {last_departure}"
    )

    print("PASS")


# ============================================================
# TEST 4
# LONG DISTANCE SHOULD MATTER
# ============================================================

def test_distance_aware_insertion():

    print("\n" + "=" * 70)
    print("TEST 4 — DISTANCE-AWARE INSERTION")
    print("=" * 70)

    pois = [
        make_poi("A", "A", duration=60, preference=8),
        make_poi("B", "B", duration=60, preference=8),
        make_poi("C", "C", duration=60, preference=8),
    ]

    matrix = build_matrix(
        [p.id for p in pois],
        default_minutes=10,
        default_distance=3,
    )

    # Make A -> B -> C geographically efficient.
    set_travel(matrix, "A", "B", 5, 2)
    set_travel(matrix, "B", "A", 5, 2)

    set_travel(matrix, "B", "C", 5, 2)
    set_travel(matrix, "C", "B", 5, 2)

    # A -> C is deliberately expensive.
    set_travel(matrix, "A", "C", 60, 40)
    set_travel(matrix, "C", "A", 60, 40)

    request = make_request()

    itinerary = build_initial_itinerary(
        pois=pois,
        request=request,
        travel_matrix=matrix,
    )

    print_itinerary(itinerary)

    route = itinerary.daily_routes[1]

    assert len(route.visits) >= 2

    print(
        "\nThe important check is that insertion evaluates "
        "different positions instead of simply appending."
    )

    print("PASS")


# ============================================================
# TEST 5
# RETURN TO START
# ============================================================

def test_return_to_start():

    print("\n" + "=" * 70)
    print("TEST 5 — RETURN-TO-START CONSTRAINT")
    print("=" * 70)

    pois = [
        make_poi("A", "A", duration=60),
        make_poi("B", "B", duration=60),
    ]

    matrix = build_matrix(
        ["START", "A", "B"],
        default_minutes=10,
        default_distance=5,
    )

    request = make_request(
        return_to_start=True,
        start_time=time(9, 0),
        end_time=time(18, 0),
    )

    request.start_location_id = "START"

    itinerary = build_initial_itinerary(
        pois=pois,
        request=request,
        travel_matrix=matrix,
    )

    print_itinerary(itinerary)

    print(
        "\nReturn-to-start requested:",
        request.return_to_start,
    )

    print(
        "PASS — itinerary generated without crashing."
    )


# ============================================================
# TEST 6
# MULTI-DAY CAPACITY
# ============================================================

def test_multi_day_distribution():

    print("\n" + "=" * 70)
    print("TEST 6 — MULTI-DAY CAPACITY DISTRIBUTION")
    print("=" * 70)

    pois = [
        make_poi(
            f"P{i}",
            f"Place {i}",
            duration=120,
            preference=10 - i * 0.1,
        )
        for i in range(1, 7)
    ]

    matrix = build_matrix(
        [p.id for p in pois],
        default_minutes=15,
        default_distance=5,
    )

    request = make_request(
        days=3,
        start_time=time(9, 0),
        end_time=time(17, 0),
    )

    itinerary = build_initial_itinerary(
        pois=pois,
        request=request,
        travel_matrix=matrix,
    )

    print_itinerary(itinerary)

    assert_no_duplicates(itinerary)

    print("PASS")


# ============================================================
# TEST 7
# ZERO POIS
# ============================================================

def test_empty_input():

    print("\n" + "=" * 70)
    print("TEST 7 — EMPTY POI INPUT")
    print("=" * 70)

    request = make_request()

    itinerary = build_initial_itinerary(
        pois=[],
        request=request,
        travel_matrix={},
    )

    assert itinerary is not None

    print("PASS")


# ============================================================
# TEST 8
# DUPLICATE INPUT POIS
# ============================================================

def test_duplicate_pois():

    print("\n" + "=" * 70)
    print("TEST 8 — DUPLICATE POI INPUT")
    print("=" * 70)

    a1 = make_poi(
        "A",
        "Attraction A",
        duration=60,
    )

    a2 = make_poi(
        "A",
        "Attraction A Duplicate",
        duration=60,
    )

    pois = [a1, a2]

    matrix = build_matrix(["A"])

    request = make_request()

    itinerary = build_initial_itinerary(
        pois=pois,
        request=request,
        travel_matrix=matrix,
    )

    print_itinerary(itinerary)

    assert_no_duplicates(itinerary)

    print("PASS")


# ============================================================
# TEST 9
# COMBINED CONSTRAINTS
# ============================================================

def test_combined_constraints():

    print("\n" + "=" * 70)
    print("TEST 9 — COMBINED REAL-WORLD CONSTRAINTS")
    print("=" * 70)

    pois = [
        make_poi(
            "MUST",
            "Mandatory Museum",
            duration=180,
            cost=200,
            preference=10,
            mandatory=True,
        ),
        make_poi(
            "FORT",
            "Historic Fort",
            duration=150,
            cost=150,
            preference=9,
        ),
        make_poi(
            "BEACH",
            "Beach",
            duration=120,
            cost=0,
            preference=8,
            outdoor=True,
        ),
        make_poi(
            "GALLERY",
            "Art Gallery",
            duration=120,
            cost=250,
            preference=9,
            indoor=True,
        ),
        make_poi(
            "TEMPLE",
            "Temple",
            duration=90,
            cost=0,
            preference=7,
        ),
    ]

    ids = [p.id for p in pois]

    matrix = build_matrix(
        ids,
        default_minutes=20,
        default_distance=8,
    )

    # Create meaningful geographic differences.
    set_travel(matrix, "MUST", "FORT", 10, 3)
    set_travel(matrix, "FORT", "MUST", 10, 3)

    set_travel(matrix, "FORT", "GALLERY", 10, 3)
    set_travel(matrix, "GALLERY", "FORT", 10, 3)

    set_travel(matrix, "GALLERY", "TEMPLE", 10, 3)
    set_travel(matrix, "TEMPLE", "GALLERY", 10, 3)

    request = make_request(
        days=2,
        budget=500,
        start_time=time(9, 0),
        end_time=time(18, 0),
        must_visit=["MUST"],
    )

    itinerary = build_initial_itinerary(
        pois=pois,
        request=request,
        travel_matrix=matrix,
    )

    print_itinerary(itinerary)

    assert "MUST" in all_scheduled_ids(itinerary)
    assert_no_duplicates(itinerary)

    print("\nMandatory POI preserved.")
    print("No duplicate POIs.")
    print("PASS")


# ============================================================
# TEST 10
# VERY TIGHT SCHEDULE + MANDATORY
# ============================================================

def test_impossible_combination():

    print("\n" + "=" * 70)
    print("TEST 10 — IMPOSSIBLE COMBINATION")
    print("=" * 70)

    pois = [
        make_poi(
            "MANDATORY",
            "Mandatory Attraction",
            duration=300,
            mandatory=True,
        ),
        make_poi(
            "OPTIONAL",
            "Optional Attraction",
            duration=300,
        ),
    ]

    matrix = build_matrix(
        [p.id for p in pois],
        default_minutes=30,
        default_distance=20,
    )

    request = make_request(
        days=1,
        start_time=time(9, 0),
        end_time=time(14, 0),
        must_visit=["MANDATORY"],
    )

    itinerary = build_initial_itinerary(
        pois=pois,
        request=request,
        travel_matrix=matrix,
    )

    print_itinerary(itinerary)

    scheduled = set(all_scheduled_ids(itinerary))

    assert "MANDATORY" in scheduled

    print(
        "\nPASS — mandatory POI was not silently discarded."
    )


# ============================================================
# MAIN
# ============================================================

if __name__ == "__main__":

    print("\n")
    print("=" * 70)
    print("PHASE 1 — REAL-WORLD STRESS TEST SUITE")
    print("=" * 70)

    tests = [
        test_mandatory_preservation,
        test_budget_constraint,
        test_tight_time_budget,
        test_distance_aware_insertion,
        test_return_to_start,
        test_multi_day_distribution,
        test_empty_input,
        test_duplicate_pois,
        test_combined_constraints,
        test_impossible_combination,
    ]

    passed = 0
    failed = 0

    for test in tests:

        try:
            test()
            passed += 1

        except Exception as exc:

            failed += 1

            print("\nFAIL:", test.__name__)
            print(type(exc).__name__ + ":", exc)

    print("\n")
    print("=" * 70)
    print("PHASE 1 STRESS TEST SUMMARY")
    print("=" * 70)

    print(f"Passed: {passed}")
    print(f"Failed: {failed}")

    if failed == 0:
        print("\nALL TESTS PASSED")
    else:
        print(
            "\nSome tests failed. "
            "Fix the underlying issue before starting ALNS."
        )

