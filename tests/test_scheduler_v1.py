from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
from datetime import datetime, time, timedelta

from backend.app.scheduling.constraints import check_budget_constraint, check_candidate, validate_route
from backend.app.scheduling.edit_ops import day_request, shift_for_delay
from backend.app.scheduling.models import Disruption, Route, WeatherCondition
from backend.app.scheduling.phase1.insertion import place_visit, rebuild_route
from backend.app.scheduling.scheduler import improve_route_quality, replan_trip, schedule_trip
from backend.app.scheduling.scoring import ScoringConfig, calculate_route_score, travel_share
from backend.app.services.pipeline import to_scheduler_poi
from recommender.models import Recommendation, ScoreBreakdown
from recommender.shortlist import fits_trip_days
from tests.v1_scheduler_fixtures import (
    START_DATE,
    day_route,
    itinerary,
    matrix_for,
    poi,
    request,
    town_pois,
    visit,
)

RAIN = WeatherCondition.RAIN


# costs x group size (KNOWN_ISSUES #17)

def test_party_of_four_multiplies_entry_costs_and_budget_check():
    pricey = poi("x", 10.09, 77.06, cost=100)
    cheap = poi("y", 10.10, 77.07, cost=50)
    matrix = matrix_for([pricey, cheap])
    solo = day_route([pricey, cheap], request(group_size=1), matrix)
    party = day_route([pricey, cheap], request(group_size=4), matrix)

    assert solo.total_cost == 150
    assert party.total_cost == 600

    req = day_request(request(group_size=4, budget=500), 1)
    ok, _ = check_budget_constraint(Route(visits=[party.visits[0]]), cheap, req)
    assert not ok
    feasible, violations = validate_route(party, req)
    assert not feasible and "budget" in violations[0]


# replan must not mutate the request (KNOWN_ISSUES #21)

def test_replan_does_not_mutate_the_request_weather():
    pois = town_pois()
    req = request(number_of_days=1, weather_condition=WeatherCondition.CLEAR)
    matrix = matrix_for(pois.values())
    itin = itinerary({1: ["a", "b", "c"]}, pois, req, matrix)
    snapshot = deepcopy(req)

    result = replan_trip(
        itin, Disruption(reason="rain", affected_poi_ids=["b"], new_weather=RAIN), list(pois.values()),
        travel_matrix=matrix,
    )

    assert itin.trip_request == snapshot
    assert req == snapshot
    assert result.itinerary.trip_request.weather_condition == RAIN


# time-windowed weather

def test_outdoor_visit_is_moved_out_of_a_rain_window():
    outdoor = poi("o", 10.09, 77.06, duration=60)
    indoor = poi("i", 10.09, 77.061, duration=60, indoor=True)
    matrix = matrix_for([outdoor, indoor])
    req = day_request(request(daily_start_time=time(14, 0), lunch_start=None, lunch_minutes=0,
                              weather_windows=[(time(14, 0), time(17, 0), RAIN)]), 1)
    clock = datetime.combine(START_DATE, time(14, 0))

    placed, failure = place_visit(None, clock, outdoor, req, matrix)
    assert failure is None and placed.arrival_time.time() == time(17, 0)

    inside, _ = place_visit(None, clock, indoor, req, matrix)
    assert inside.arrival_time.time() < time(14, 30)


def test_rain_window_that_covers_the_rest_of_the_day_is_a_clear_failure():
    outdoor = poi("o", 10.09, 77.06, duration=60)
    matrix = matrix_for([outdoor])
    req = day_request(request(lunch_start=None, lunch_minutes=0, weather_windows=[(time(9, 0), time(18, 0), RAIN)]), 1)

    placed, failure = place_visit(None, datetime.combine(START_DATE, time(9, 0)), outdoor, req, matrix)

    assert placed is None
    assert failure["code"] == "closes_before_arrival"


def test_whole_day_weather_still_works_without_windows():
    outdoor = poi("o", 10.09, 77.06)
    matrix = matrix_for([outdoor])
    ok, _, violations = check_candidate(Route(), outdoor, day_request(request(weather_condition=RAIN), 1), matrix)

    assert not ok and "weather" in violations[0]


def test_schedule_keeps_outdoor_stops_out_of_the_rain_window():
    pois = town_pois()
    req = request(number_of_days=1, weather_windows=[(time(14, 0), time(17, 0), RAIN)])
    result = schedule_trip(list(pois.values()), req, travel_matrix=matrix_for(pois.values()))

    assert result.feasible
    for v in result.itinerary.daily_routes[1].visits:
        if not v.poi.indoor:
            assert v.departure_time.time() <= time(14, 0) or v.arrival_time.time() >= time(17, 0)


# delay shifts the day (KNOWN_ISSUES #19)

def test_delay_shifts_later_stops_and_keeps_all_that_fit():
    pois = town_pois()
    req = request(daily_end_time=time(20, 0))
    matrix = matrix_for(pois.values())
    route = day_route([pois[k] for k in "abcd"], req, matrix)
    since = route.visits[1].departure_time

    shifted = shift_for_delay(route, day_request(req, 1), matrix, 40, since)

    assert shifted.feasible and not shifted.warnings
    assert [v.poi.id for v in shifted.route.visits] == ["a", "b", "c", "d"]
    assert shifted.route.visits[0].arrival_time == route.visits[0].arrival_time
    assert shifted.route.visits[2].arrival_time >= route.visits[2].arrival_time + timedelta(minutes=40)
    assert any(c["action"] == "retimed" and c["poi_id"] == "c" for c in shifted.changes)


def test_delay_drops_only_what_cannot_fit_and_says_so():
    pois = town_pois()
    req = request(daily_end_time=time(15, 30), lunch_start=None, lunch_minutes=0)
    matrix = matrix_for(pois.values())
    route = day_route([pois[k] for k in "abcde"], req, matrix)
    since = route.visits[0].departure_time

    shifted = shift_for_delay(route, day_request(req, 1), matrix, 60, since)

    kept = [v.poi.id for v in shifted.route.visits]
    assert shifted.feasible
    assert len(kept) == 4
    assert len(shifted.warnings) == 1 and "dropped" in shifted.warnings[0]
    assert [c["action"] for c in shifted.changes].count("removed") == 1


def test_replan_with_delay_minutes_uses_the_shift():
    pois = town_pois()
    req = request(number_of_days=1, daily_end_time=time(20, 0))
    matrix = matrix_for(pois.values())
    itin = itinerary({1: ["a", "b", "c"]}, pois, req, matrix)
    since = itin.daily_routes[1].visits[0].departure_time

    result = replan_trip(itin, Disruption(reason="delay", current_time=since, delay_minutes=40),
                         list(pois.values()), travel_matrix=matrix)

    after = result.itinerary.daily_routes[1].visits
    assert [v.poi.id for v in after] == ["a", "b", "c"]
    assert after[1].arrival_time >= itin.daily_routes[1].visits[1].arrival_time + timedelta(minutes=40)


# closed dates and the time multiplier hook

def test_closed_date_is_honoured_per_day():
    closed = replace(poi("z", 10.09, 77.06), closed_dates={START_DATE})
    matrix = matrix_for([closed])
    clock = datetime.combine(START_DATE, time(9, 0))

    placed, failure = place_visit(None, clock, closed, day_request(request(), 1), matrix)
    assert placed is None and failure["code"] == "seasonal_closure"

    next_day, failure = place_visit(None, clock + timedelta(days=1), closed, day_request(request(), 2), matrix)
    assert failure is None and next_day is not None


def test_time_multiplier_default_is_no_change_and_hook_changes_the_score():
    pois = town_pois()
    matrix = matrix_for(pois.values())
    route = day_route([pois["a"], pois["b"]], request(), matrix)

    assert calculate_route_score(route) == calculate_route_score(route, config=ScoringConfig())
    assert calculate_route_score(route, config=ScoringConfig(time_multiplier=lambda p, at: 1.0)) == calculate_route_score(route)

    busy = ScoringConfig(time_multiplier=lambda p, at: 0.75 if p.id == "a" else 1.0)
    assert calculate_route_score(route, config=busy) < calculate_route_score(route)


# route quality: long legs and driving share

def test_long_leg_is_swapped_for_a_closer_place_when_one_fits():
    near = [poi(k, 10.09 + i * 0.004, 77.06, duration=60) for i, k in enumerate("rst")]
    far = poi("far", 10.40, 77.30, duration=60)
    close = poi("close", 10.10, 77.065, duration=60)
    matrix = matrix_for(near + [far, close])
    req = day_request(request(), 1)
    route = rebuild_route([visit(p) for p in near + [far]], req, matrix)

    improved, warnings = improve_route_quality(route, req, matrix, [close])

    ids = [v.poi.id for v in improved.visits]
    assert "far" not in ids and "close" in ids
    assert max(v.travel_time_from_previous for v in improved.visits) <= 45
    assert not warnings


def test_unavoidable_long_leg_gives_a_warning_not_a_failure():
    far = poi("far", 10.40, 77.30, duration=60)
    matrix = matrix_for([far])
    req = day_request(request(), 1)
    route = rebuild_route([replace(visit(far), locked=True)], req, matrix)

    improved, warnings = improve_route_quality(route, req, matrix, [])

    assert [v.poi.id for v in improved.visits] == ["far"]
    assert any("over 45" in w for w in warnings)


def test_travel_share_counts_driving_against_visit_time():
    pois = town_pois()
    matrix = matrix_for(pois.values())
    route = day_route([pois["a"], pois["b"]], request(), matrix)
    travel = sum(v.travel_time_from_previous for v in route.visits)

    assert travel_share(route) == travel / (travel + 120)


# V4 regression tests: part-trip seasonal closure and must-visit closure checks

def test_part_trip_seasonal_closure_allows_open_days_and_blocks_closed_days():
    from datetime import date

    prefs = {
        "start_date": "2026-12-10",
        "number_of_days": 9,
        "daily_start_time": "09:00",
        "daily_end_time": "18:00",
    }
    seasonal_poi_dict = {
        "poi_id": "p_season",
        "name": "Seasonal Park",
        "category": "nature",
        "description": "Seasonal mountain park",
        "latitude": 10.09,
        "longitude": 77.06,
        "visit_duration_minutes": 60,
        "entry_cost": 0.0,
        "indoor": False,
        "outdoor": True,
        "seasonal_closures": [{"from": "2026-12-15", "to": "2026-12-31", "reason": "winter closure"}],
    }

    assert fits_trip_days(seasonal_poi_dict, prefs)

    rec = Recommendation(
        poi_id="p_season",
        name="Seasonal Park",
        score_breakdown=ScoreBreakdown(
            interest_match=3, category_match=2, must_visit=0,
            poi_relevance=1, budget_match=1, weather_suitability=1,
        ),
        recommendation_score=8.0,
        reason="test",
        mandatory=False,
    )
    sched_poi = to_scheduler_poi(
        seasonal_poi_dict,
        rec,
        start_date=date(2026, 12, 10),
        number_of_days=9,
    )
    assert sched_poi.closed_dates == {date(2026, 12, d) for d in range(15, 19)}

    others = [poi(k, 10.09 + i * 0.005, 77.06, duration=60, preference=5.0) for i, k in enumerate("abcd")]
    # Trip Dec 14-15 (open Dec 14, closed Dec 15): can appear on Dec 14, cannot appear on Dec 15
    req = request(start_date=date(2026, 12, 14), number_of_days=2)
    result = schedule_trip([sched_poi] + others, req)
    day1_ids = [v.poi.id for v in result.itinerary.daily_routes[1].visits]
    day2_ids = [v.poi.id for v in result.itinerary.daily_routes[2].visits]
    assert "p_season" in day1_ids
    assert "p_season" not in day2_ids


def test_must_visit_closed_all_days_is_not_scheduled_and_reported_unmet():
    closed_every_day = replace(
        poi("m_closed", 10.09, 77.06, duration=60, preference=9.0),
        is_mandatory=True,
        closed_dates={START_DATE, START_DATE + timedelta(days=1)},
    )
    others = [poi(k, 10.09 + i * 0.005, 77.06, duration=60, preference=5.0) for i, k in enumerate("abc")]
    req = request(number_of_days=2, must_visit=["m_closed"])

    result = schedule_trip([closed_every_day] + others, req)

    all_ids = [v.poi.id for r in result.itinerary.daily_routes.values() for v in r.visits]
    assert "m_closed" not in all_ids
    assert result.unmet_must_visit == [
        {"poi_id": "m_closed", "reason": "closed on all days of the trip"}
    ]


def test_must_visit_closed_day_one_only_is_scheduled_on_day_two():
    closed_day1 = replace(
        poi("m_day2", 10.09, 77.06, duration=60, preference=9.0),
        is_mandatory=True,
        closed_dates={START_DATE},
    )
    others = [poi(k, 10.09 + i * 0.005, 77.06, duration=60, preference=5.0) for i, k in enumerate("abc")]
    req = request(number_of_days=2, must_visit=["m_day2"])

    result = schedule_trip([closed_day1] + others, req)

    day1_ids = [v.poi.id for v in result.itinerary.daily_routes[1].visits]
    day2_ids = [v.poi.id for v in result.itinerary.daily_routes[2].visits]
    assert "m_day2" not in day1_ids
    assert "m_day2" in day2_ids
    assert result.feasible, result.violations
    assert result.unmet_must_visit == []
