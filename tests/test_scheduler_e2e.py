import pytest
from datetime import date, time

from backend.app.scheduling.models import (
    Location,
    POI,
    TripRequest,
    WeatherCondition,
    Disruption,
    TravelMode,
)
from backend.app.scheduling.scheduler import schedule_trip, replan_trip


def test_schedule_trip_and_replan_end_to_end():
    pois = [
        POI(
            id=f"poi_{i}",
            name=f"Attraction {i}",
            location=Location(latitude=9.93 + i * 0.02, longitude=76.26 + i * 0.02),
            visit_duration_minutes=45,
            preference_score=float(i + 1),
            entry_cost=50.0 * i,
            suitable_weather={WeatherCondition.CLEAR, WeatherCondition.CLOUDY} if i % 2 == 0 else {WeatherCondition.CLEAR, WeatherCondition.RAIN, WeatherCondition.CLOUDY},
        )
        for i in range(5)
    ]

    request = TripRequest(
        destination="Kochi",
        start_date=date(2026, 10, 15),
        number_of_days=1,
        daily_start_time=time(9, 0),
        daily_end_time=time(18, 0),
        travel_mode=TravelMode.DRIVING,
        weather_condition=WeatherCondition.CLEAR,
        must_visit=["poi_0"],
    )

    result = schedule_trip(pois, request)
    assert result.feasible
    assert result.itinerary is not None
    day_1 = result.itinerary.get_route(1)
    assert len(day_1.visits) >= 1
    assert "poi_0" in day_1.poi_ids()

    # Test dynamic replanning on sudden rain
    rain_disruption = Disruption(
        reason="Heavy rain in the afternoon",
        affected_poi_ids=["poi_2"],
        new_weather=WeatherCondition.RAIN,
    )

    replan_result = replan_trip(
        current_itinerary=result.itinerary,
        disruption=rain_disruption,
        pois=pois,
        day_number=1,
    )
    assert replan_result.replanned
    assert replan_result.feasible
