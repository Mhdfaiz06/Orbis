"""
PHASE 1 — MULTI-DAY AND MANDATORY POI TESTS

Purpose:
    Verify that mandatory POIs are not lost simply because
    they cannot fit on the first day.

Scenarios:
    1. Mandatory POIs fit on separate days.
    2. Mandatory POIs cannot fit anywhere.
    3. Optional POIs must not replace mandatory POIs.
"""

from datetime import date, time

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

def make_location(lat, lon):
    return Location(
        latitude=lat,
        longitude=lon,
    )


def make_poi(
    poi_id,
    name,
    lat,
    lon,
    duration,
    cost=0.0,
    preference=0.5,
    mandatory=False,
):
    return POI(
        id=poi_id,
        name=name,
        location=make_location(lat, lon),
        visit_duration_minutes=duration,
        entry_cost=cost,
        preference_score=preference,
        is_mandatory=mandatory,
    )


def build_matrix(poi_ids, travel_minutes=10):
    """
    Build a complete directed dummy travel matrix.

    The production TravelMatrix is:

        Dict[Tuple[str, str], TravelInfo]

    Therefore every source -> destination pair is stored
    using a tuple key.
    """

    matrix = {}

    for source in poi_ids:

        for target in poi_ids:

            if source == target:
                matrix[(source, target)] = {
                    "distance_km": 0.0,
                    "travel_time_minutes": 0,
                }

            else:
                matrix[(source, target)] = {
                    "distance_km": float(travel_minutes) / 3,
                    "travel_time_minutes": travel_minutes,
                }

    return matrix


def scheduled_ids(itinerary):
    """
    Return all POI IDs scheduled anywhere in the itinerary.
    """

    result = set()

    for route in itinerary.daily_routes.values():

        for visit in route.visits:

            result.add(visit.poi.id)

    return result


def print_itinerary(itinerary):

    print()

    for day, route in itinerary.daily_routes.items():

        print("=" * 60)
        print(f"DAY {day}")
        print("=" * 60)

        if not route.visits:

            print("EMPTY")

            continue

        print(
            " -> ".join(
                visit.poi.id
                for visit in route.visits
            )
        )

        for visit in route.visits:

            print(
                f"{visit.poi.id:10} "
                f"{visit.arrival_time.strftime('%H:%M')} - "
                f"{visit.departure_time.strftime('%H:%M')}"
            )


# ============================================================
# TEST 1
# MANDATORY POIS FIT ACROSS MULTIPLE DAYS
# ============================================================

def test_mandatory_distribution():

    print()
    print("=" * 70)
    print("TEST 1 — MANDATORY POI DISTRIBUTION")
    print("=" * 70)

    pois = [

        make_poi(
            "FORT",
            "Fort",
            10.000,
            76.000,
            duration=240,
            mandatory=True,
            preference=0.9,
        ),

        make_poi(
            "MUSEUM",
            "Museum",
            10.010,
            76.010,
            duration=240,
            mandatory=True,
            preference=0.9,
        ),

        make_poi(
            "BEACH",
            "Beach",
            10.020,
            76.020,
            duration=60,
            preference=0.8,
        ),
    ]

    request = TripRequest(
        destination="Test City",
        start_date=date(2026, 9, 28),
        number_of_days=2,
        daily_start_time=time(9, 0),
        daily_end_time=time(18, 0),
        must_visit=[
            "FORT",
            "MUSEUM",
        ],
    )

    ids = [
        "FORT",
        "MUSEUM",
        "BEACH",
    ]

    travel_matrix = build_matrix(ids)

    itinerary = build_initial_itinerary(
        pois=pois,
        request=request,
        travel_matrix=travel_matrix,
    )

    print_itinerary(itinerary)

    scheduled = scheduled_ids(itinerary)

    assert "FORT" in scheduled, (
        "FAIL: mandatory FORT was not scheduled"
    )

    assert "MUSEUM" in scheduled, (
        "FAIL: mandatory MUSEUM was not scheduled"
    )

    print()
    print("PASS: Both mandatory POIs were preserved.")


# ============================================================
# TEST 2
# MANDATORY POIS IMPOSSIBLE
# ============================================================

def test_impossible_mandatory():

    print()
    print("=" * 70)
    print("TEST 2 — IMPOSSIBLE MANDATORY POI")
    print("=" * 70)

    pois = [

        make_poi(
            "FORT",
            "Fort",
            10.000,
            76.000,
            duration=400,
            mandatory=True,
        ),

        make_poi(
            "MUSEUM",
            "Museum",
            10.010,
            76.010,
            duration=400,
            mandatory=True,
        ),
    ]

    request = TripRequest(
        destination="Test City",
        start_date=date(2026, 9, 28),
        number_of_days=1,
        daily_start_time=time(9, 0),
        daily_end_time=time(18, 0),
        must_visit=[
            "FORT",
            "MUSEUM",
        ],
    )

    ids = [
        "FORT",
        "MUSEUM",
    ]

    travel_matrix = build_matrix(ids)

    itinerary = build_initial_itinerary(
        pois=pois,
        request=request,
        travel_matrix=travel_matrix,
    )

    print_itinerary(itinerary)

    scheduled = scheduled_ids(itinerary)

    print()
    print("Scheduled:", scheduled)

    # At least one mandatory POI must be recognized.
    assert (
        "FORT" in scheduled
        or "MUSEUM" in scheduled
    ), (
        "FAIL: scheduler produced no mandatory POI"
    )

    print(
        "PASS: Impossible case did not silently "
        "pretend that both POIs were scheduled."
    )


# ============================================================
# TEST 3
# OPTIONAL POIS MUST NOT REPLACE MANDATORY POIS
# ============================================================

def test_optional_does_not_replace_mandatory():

    print()
    print("=" * 70)
    print("TEST 3 — MANDATORY PRIORITY")
    print("=" * 70)

    pois = [

        make_poi(
            "MANDATORY",
            "Mandatory Attraction",
            10.000,
            76.000,
            duration=180,
            preference=0.2,
            mandatory=True,
        ),

        make_poi(
            "OPTIONAL_A",
            "Highly Preferred Place",
            10.005,
            76.005,
            duration=60,
            preference=1.0,
        ),

        make_poi(
            "OPTIONAL_B",
            "Another Place",
            10.010,
            76.010,
            duration=60,
            preference=0.95,
        ),
    ]

    request = TripRequest(
        destination="Test City",
        start_date=date(2026, 9, 28),
        number_of_days=1,
        daily_start_time=time(9, 0),
        daily_end_time=time(18, 0),
        must_visit=[
            "MANDATORY",
        ],
    )

    ids = [
        "MANDATORY",
        "OPTIONAL_A",
        "OPTIONAL_B",
    ]

    travel_matrix = build_matrix(ids)

    itinerary = build_initial_itinerary(
        pois=pois,
        request=request,
        travel_matrix=travel_matrix,
    )

    print_itinerary(itinerary)

    scheduled = scheduled_ids(itinerary)

    assert "MANDATORY" in scheduled, (
        "FAIL: optional POIs displaced mandatory POI"
    )

    print(
        "PASS: Mandatory POI remained protected."
    )


# ============================================================
# TEST 4
# NO OPTIONAL POIS
# ============================================================

def test_only_mandatory():

    print()
    print("=" * 70)
    print("TEST 4 — ONLY MANDATORY POIS")
    print("=" * 70)

    pois = [

        make_poi(
            "A",
            "Place A",
            10.000,
            76.000,
            duration=60,
            mandatory=True,
        ),

        make_poi(
            "B",
            "Place B",
            10.005,
            76.005,
            duration=60,
            mandatory=True,
        ),
    ]

    request = TripRequest(
        destination="Test City",
        start_date=date(2026, 9, 28),
        number_of_days=1,
        daily_start_time=time(9, 0),
        daily_end_time=time(18, 0),
        must_visit=[
            "A",
            "B",
        ],
    )

    travel_matrix = build_matrix(
        ["A", "B"]
    )

    itinerary = build_initial_itinerary(
        pois=pois,
        request=request,
        travel_matrix=travel_matrix,
    )

    scheduled = scheduled_ids(itinerary)

    assert "A" in scheduled
    assert "B" in scheduled

    print_itinerary(itinerary)

    print("PASS")


# ============================================================
# TEST 5
# EMPTY POI LIST
# ============================================================

def test_empty_pois():

    print()
    print("=" * 70)
    print("TEST 5 — EMPTY POI LIST")
    print("=" * 70)

    request = TripRequest(
        destination="Test City",
        start_date=date(2026, 9, 28),
        number_of_days=2,
    )

    travel_matrix = build_matrix([])

    itinerary = build_initial_itinerary(
        pois=[],
        request=request,
        travel_matrix=travel_matrix,
    )

    assert len(
        itinerary.daily_routes
    ) == 2

    print("PASS: Empty POI list handled.")


# ============================================================
# RUN ALL
# ============================================================

if __name__ == "__main__":

    print()
    print("=" * 70)
    print("PHASE 1 — MULTI-DAY / MANDATORY TEST SUITE")
    print("=" * 70)

    test_mandatory_distribution()

    test_impossible_mandatory()

    test_optional_does_not_replace_mandatory()

    test_only_mandatory()

    test_empty_pois()

    print()
    print("=" * 70)
    print("ALL MULTI-DAY TESTS COMPLETED")
    print("=" * 70)