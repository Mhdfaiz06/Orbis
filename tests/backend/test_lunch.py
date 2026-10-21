from dataclasses import replace
from datetime import date, datetime, time, timedelta

from backend.app.scheduling.constraints import after_lunch
from backend.app.scheduling.models import TripRequest
from backend.app.services.planner import check_itinerary

from .conftest import POI_FIXTURE, make_preferences

LUNCH = (13 * 60, 14 * 60)


def _min(hhmm):
    t = datetime.strptime(hhmm, "%H:%M")
    return t.hour * 60 + t.minute


def _plan(client, include_lunch=True, **prefs):
    response = client.post(
        "/api/plan",
        json={"preferences": make_preferences(**prefs), "region": "munnar", "include_lunch": include_lunch},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _overlaps(start, end, window=LUNCH):
    return start < window[1] and end > window[0]


def test_after_lunch_rules():
    request = TripRequest(destination="x", start_date=date(2026, 11, 3), lunch_start=time(13), lunch_minutes=60)
    at = lambda h, m=0: datetime(2026, 11, 3, h, m)

    assert after_lunch(at(11), 30, 60, request) == at(11, 30)  # all before lunch
    assert after_lunch(at(12, 50), 20, 45, request) == at(14, 20)  # drive would cross lunch: leave at 14:00
    assert after_lunch(at(12, 30), 10, 45, request) == at(14)  # arrive 12:40, lunch, then visit
    assert after_lunch(at(13, 30), 0, 30, request) == at(14)  # inside lunch
    assert after_lunch(at(14, 10), 15, 60, request) == at(14, 25)  # after lunch
    assert after_lunch(at(12, 50), 20, 45, replace(request, lunch_start=None)) == at(13, 10)


def test_no_visit_or_travel_overlaps_lunch(client):
    body = _plan(client)

    for day in body["itinerary"]["days"]:
        assert day["breaks"] == [{"type": "lunch", "start": "13:00", "end": "14:00"}]

        previous_end = 9 * 60  # day start

        for visit in day["visits"]:
            arrive, leave = _min(visit["arrival"]), _min(visit["departure"])
            assert not _overlaps(arrive, leave), visit
            # The leg is driven either right after the previous stop, or right after lunch.
            leg = visit["travel_minutes"]
            drives_early = not _overlaps(previous_end, previous_end + leg) and previous_end + leg <= arrive
            drives_after_lunch = arrive - visit["waiting_minutes"] - leg >= LUNCH[1]
            assert drives_early or drives_after_lunch, visit
            previous_end = leave

    assert body["itinerary"]["feasible"], body["itinerary"]["violations"]


def test_day_that_ends_inside_lunch_still_validates(client):
    body = _plan(client, number_of_days=1, daily_end_time="13:30")
    day = body["itinerary"]["days"][0]

    # The break is clipped at the day end; everything happens before 13:00.
    assert day["breaks"] == [{"type": "lunch", "start": "13:00", "end": "13:30"}]
    assert day["visits"] and all(_min(v["departure"]) <= 13 * 60 for v in day["visits"])
    assert body["itinerary"]["feasible"], body["itinerary"]["violations"]


def test_include_lunch_false_behaves_as_before(client, monkeypatch):
    without = _plan(client, include_lunch=False)

    monkeypatch.setenv("LUNCH_MINUTES", "0")
    from fastapi.testclient import TestClient
    from backend.app.main import create_app

    with TestClient(create_app()) as disabled:
        baseline = disabled.post(
            "/api/plan", json={"preferences": make_preferences(), "region": "munnar"}
        ).json()

    strip = lambda b: [[(v["poi_id"], v["arrival"], v["departure"]) for v in d["visits"]] for d in b["itinerary"]["days"]]
    assert all(d["breaks"] == [] for d in without["itinerary"]["days"])
    assert strip(without) == strip(baseline)


def test_check_itinerary_reports_a_visit_inside_lunch(client):
    body = _plan(client, include_lunch=False, number_of_days=1, must_visit=[])
    planner = client.app.state.planner
    stored = planner.repository.get(body["itinerary"]["itinerary_id"])
    itinerary = stored.itinerary
    visit = itinerary.daily_routes[1].visits[0]
    # Move the first visit into the lunch hour and turn the break on.
    shift = datetime.combine(visit.arrival_time.date(), time(13, 15)) - visit.arrival_time
    visit.arrival_time += shift
    visit.departure_time += shift
    itinerary.trip_request = replace(itinerary.trip_request, lunch_start=time(13), lunch_minutes=60)

    import json
    poi_data = json.loads(POI_FIXTURE.read_text(encoding="utf-8"))
    violations = check_itinerary(itinerary, poi_data, 5000, set())

    assert any("overlaps the lunch break 13:00-14:00" in v for v in violations)
