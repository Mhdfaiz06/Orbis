from datetime import date, time

from backend.app.scheduling.models import (
    Location,
    POI,
    POIType,
    TripRequest,
)

from backend.app.scheduling.phase1.initial_solution import (
    build_initial_itinerary,
)

from backend.app.scheduling.travel import TravelMatrix


# ============================================================
# LOCATIONS
# ============================================================

locations = {
    "START": Location(
        latitude=8.5241,
        longitude=76.9366,
        address="Hotel",
        city="Thiruvananthapuram",
        country="India",
    ),

    "A": Location(
        latitude=8.5250,
        longitude=76.9380,
        address="History Museum",
        city="Thiruvananthapuram",
        country="India",
    ),

    "B": Location(
        latitude=8.5300,
        longitude=76.9400,
        address="Beach",
        city="Thiruvananthapuram",
        country="India",
    ),

    "C": Location(
        latitude=8.5280,
        longitude=76.9350,
        address="Fort",
        city="Thiruvananthapuram",
        country="India",
    ),

    "D": Location(
        latitude=8.5200,
        longitude=76.9450,
        address="Market",
        city="Thiruvananthapuram",
        country="India",
    ),

    "E": Location(
        latitude=8.5220,
        longitude=76.9300,
        address="Art Gallery",
        city="Thiruvananthapuram",
        country="India",
    ),

    "F": Location(
        latitude=8.5320,
        longitude=76.9320,
        address="City Park",
        city="Thiruvananthapuram",
        country="India",
    ),

    "G": Location(
        latitude=8.5180,
        longitude=76.9380,
        address="Temple",
        city="Thiruvananthapuram",
        country="India",
    ),
}


# ============================================================
# DUMMY POIS
# ============================================================

pois = [

    POI(
        id="A",
        name="History Museum",
        location=locations["A"],
        poi_type=POIType.OTHER,
        categories=["heritage", "museum"],
        visit_duration_minutes=90,
        entry_cost=200,
        preference_score=0.95,
        is_mandatory=False,
    ),

    POI(
        id="B",
        name="Beach",
        location=locations["B"],
        poi_type=POIType.OTHER,
        categories=["nature", "beach"],
        visit_duration_minutes=120,
        entry_cost=0,
        preference_score=0.80,
    ),

    POI(
        id="C",
        name="Fort",
        location=locations["C"],
        poi_type=POIType.OTHER,
        categories=["heritage"],
        visit_duration_minutes=60,
        entry_cost=100,
        preference_score=0.90,
        is_mandatory=True,
    ),

    POI(
        id="D",
        name="Market",
        location=locations["D"],
        poi_type=POIType.OTHER,
        categories=["shopping"],
        visit_duration_minutes=60,
        entry_cost=150,
        preference_score=0.60,
    ),

    POI(
        id="E",
        name="Art Gallery",
        location=locations["E"],
        poi_type=POIType.OTHER,
        categories=["art", "culture"],
        visit_duration_minutes=75,
        entry_cost=250,
        preference_score=0.85,
    ),

    POI(
        id="F",
        name="City Park",
        location=locations["F"],
        poi_type=POIType.OTHER,
        categories=["nature", "park"],
        visit_duration_minutes=60,
        entry_cost=50,
        preference_score=0.70,
    ),

    POI(
        id="G",
        name="Temple",
        location=locations["G"],
        poi_type=POIType.OTHER,
        categories=["religious", "heritage"],
        visit_duration_minutes=60,
        entry_cost=0,
        preference_score=0.65,
    ),
]


# ============================================================
# TRAVEL MATRIX
#
# Values are deliberately controlled so that we can observe
# whether Phase 1 chooses a sensible route instead of simply
# following POI preference order.
# ============================================================

travel_times = {

    ("START", "A"): 10,
    ("START", "B"): 30,
    ("START", "C"): 15,
    ("START", "D"): 25,
    ("START", "E"): 12,
    ("START", "F"): 20,
    ("START", "G"): 18,

    ("A", "B"): 20,
    ("A", "C"): 5,
    ("A", "D"): 25,
    ("A", "E"): 8,
    ("A", "F"): 18,
    ("A", "G"): 15,

    ("B", "C"): 25,
    ("B", "D"): 10,
    ("B", "E"): 28,
    ("B", "F"): 22,
    ("B", "G"): 20,

    ("C", "D"): 20,
    ("C", "E"): 10,
    ("C", "F"): 12,
    ("C", "G"): 8,

    ("D", "E"): 20,
    ("D", "F"): 30,
    ("D", "G"): 12,

    ("E", "F"): 15,
    ("E", "G"): 10,

    ("F", "G"): 20,
}


# ============================================================
# CREATE BIDIRECTIONAL MATRIX
# ============================================================

matrix_data = {}

for (source, destination), minutes in travel_times.items():

    distance = minutes / 3.0

    matrix_data[
        (source, destination)
    ] = {
        "travel_time_minutes": minutes,
        "distance_km": distance,
    }

    matrix_data[
        (destination, source)
    ] = {
        "travel_time_minutes": minutes,
        "distance_km": distance,
    }


# START → START
matrix_data[
    ("START", "START")
] = {
    "travel_time_minutes": 0,
    "distance_km": 0,
}


# ============================================================
# TRAVEL MATRIX
# ============================================================

travel_matrix = matrix_data


# ============================================================
# TRIP REQUEST
# ============================================================

request = TripRequest(
    destination="Thiruvananthapuram",

    start_date=date.today(),

    number_of_days=1,

    budget=700,

    currency="INR",

    daily_start_time=time(9, 0),

    daily_end_time=time(18, 0),

    must_visit=["C"],

    start_location_id="START",

    end_location_id="START",

    return_to_start=True,

    group_size=1,
)


# ============================================================
# RUN PHASE 1
# ============================================================

print()
print("=" * 70)
print("PHASE 1 — INITIAL SOLUTION TEST")
print("=" * 70)
print()

itinerary = build_initial_itinerary(
    pois=pois,
    request=request,
    travel_matrix=travel_matrix,
)


# ============================================================
# PRINT RESULTS
# ============================================================

for day, route in itinerary.daily_routes.items():

    print(f"DAY {day}")
    print("-" * 70)

    if not route.visits:

        print("No POIs scheduled.")

        continue

    print(
        "Route:",
        " -> ".join(route.poi_ids())
    )

    print()

    for index, visit in enumerate(
        route.visits,
        start=1,
    ):

        print(
            f"{index}. {visit.poi.id} "
            f"- {visit.poi.name}"
        )

        print(
            f"   Arrival:   "
            f"{visit.arrival_time.strftime('%H:%M')}"
        )

        print(
            f"   Departure: "
            f"{visit.departure_time.strftime('%H:%M')}"
        )

        print(
            f"   Travel:    "
            f"{visit.travel_time_from_previous} min"
        )

        print(
            f"   Distance:  "
            f"{visit.travel_distance_from_previous:.2f} km"
        )

        print(
            f"   Waiting:   "
            f"{visit.waiting_time_minutes} min"
        )

        print(
            f"   Cost:      "
            f"₹{visit.poi.entry_cost:.2f}"
        )

        print()

    print(
        f"Total cost:       ₹{route.total_cost:.2f}"
    )

    print(
        f"Total distance:   "
        f"{route.total_distance_km:.2f} km"
    )

    print(
        f"Travel time:      "
        f"{route.total_travel_time_minutes} min"
    )

    print(
        f"Waiting time:     "
        f"{route.total_waiting_time_minutes} min"
    )

    print(
        f"Route score:      "
        f"{route.score:.3f}"
    )

    print()


# ============================================================
# ITINERARY TOTALS
# ============================================================

print("=" * 70)
print("ITINERARY TOTALS")
print("=" * 70)

print(
    f"Total cost:       "
    f"₹{itinerary.total_cost:.2f}"
)

print(
    f"Total distance:   "
    f"{itinerary.total_distance_km:.2f} km"
)

print(
    f"Total travel time: "
    f"{itinerary.total_travel_time_minutes} min"
)

print(
    f"Total score:      "
    f"{itinerary.score:.3f}"
)

print()
print("=" * 70)
print("PHASE 1 TEST COMPLETE")
print("=" * 70)