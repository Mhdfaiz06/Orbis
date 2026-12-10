"""Hard rule 0 (docs/webapp/5_MAPS_UX_PROMPT.md): one clock, nothing scheduled before it. The planner reads
`planner.clock` (RuntimeState.now in the app); these tests set it by hand."""

from datetime import date, datetime, time

import pytest

from backend.app.services.clock_rule import DayOverError, PastDateError, check_start_date, floor_for, next_slot

from .conftest import make_preferences, plan

TODAY = "2026-12-10"


def at(hhmm: str, day: str = TODAY) -> datetime:
    return datetime.fromisoformat(f"{day}T{hhmm}")


def set_clock(client, when: datetime) -> None:
    client.app.state.planner.clock = lambda: when


def arrivals(itinerary: dict, day: int = 1) -> list[str]:
    return [v["arrival"] for v in next(d for d in itinerary["days"] if d["day"] == day)["visits"]]


# the rule itself

@pytest.mark.parametrize("now, slot", [
    ("19:11:00", "19:15"), ("19:15:00", "19:15"), ("19:15:20", "19:20"), ("19:59:30", "20:00"), ("23:58:00", "00:00"),
])
def test_next_slot_rounds_up_to_five_minutes(now, slot):
    assert next_slot(at(now)).strftime("%H:%M") == slot


def test_past_start_dates_are_rejected():
    with pytest.raises(PastDateError, match="is in the past"):
        check_start_date(date(2026, 12, 9), at("08:00"))
    check_start_date(date(2026, 12, 10), at("23:00"))  # today is fine


def test_floor_only_for_a_trip_running_today():
    end = time(21, 0)
    assert floor_for(date(2026, 12, 11), 2, end, at("19:11")) is None  # starts tomorrow
    assert floor_for(date(2026, 12, 10), 1, end, at("19:11")) == at("19:15")
    assert floor_for(date(2026, 12, 9), 3, end, at("19:11")) == at("19:15")  # day 2 of a running trip
    with pytest.raises(DayOverError):
        floor_for(date(2026, 12, 10), 1, end, at("21:02"))
    assert floor_for(date(2026, 12, 10), 1, end, at("21:02"), strict=False) == at("21:05")


# plan

def test_plan_at_19_11_schedules_nothing_before_19_15(client):
    """U1. The fixture places close by early evening (category default hours), so the day may be empty: what matters
    is that nothing starts before 19:15."""
    set_clock(client, at("19:11"))
    body = plan(client, start_date=TODAY, number_of_days=1, daily_start_time="09:00", daily_end_time="23:00",
                must_visit=[])
    assert all(v["departure"] >= v["arrival"] >= "19:15" for d in body["itinerary"]["days"] for v in d["visits"])


def test_plan_at_15_11_starts_at_15_15_or_later(client):
    set_clock(client, at("15:11"))
    body = plan(client, start_date=TODAY, number_of_days=1, daily_start_time="09:00", daily_end_time="23:00",
                must_visit=[])
    times = arrivals(body["itinerary"])
    assert times and min(times) >= "15:15"


def test_plan_in_the_morning_keeps_the_requested_start(client):
    set_clock(client, at("07:02"))
    body = plan(client, start_date=TODAY, number_of_days=1, must_visit=[])
    assert min(arrivals(body["itinerary"])) >= "09:00"


def test_plan_today_mid_morning_moves_the_first_departure(client):
    set_clock(client, at("10:41"))
    body = plan(client, start_date=TODAY, number_of_days=2, must_visit=[])
    assert min(arrivals(body["itinerary"], 1)) >= "10:45"
    assert min(arrivals(body["itinerary"], 2)) < "10:45"  # tomorrow starts at the normal time


def test_plan_with_a_past_date_is_422(client):
    set_clock(client, at("08:00"))
    response = client.post("/api/plan", json={"preferences": make_preferences(start_date="2026-12-09"), "region": "munnar"})
    assert response.status_code == 422
    assert "in the past" in response.json()["detail"]


def test_plan_today_after_the_day_ended_is_422(client):
    set_clock(client, at("18:30"))
    response = client.post("/api/plan", json={
        "preferences": make_preferences(start_date=TODAY, number_of_days=1), "region": "munnar"})
    assert response.status_code == 422 and "Pick tomorrow" in response.json()["detail"]


def test_shift_dates_into_the_past_is_rejected(client):
    set_clock(client, at("08:00"))
    trip = plan(client, start_date="2026-12-12", number_of_days=1)["itinerary"]
    response = client.post(f"/api/itineraries/{trip['itinerary_id']}/edit",
                           json={"base_version": trip["version"], "op": "shift_dates", "start_date": "2026-12-01"})
    assert response.status_code == 422 and "in the past" in response.json()["error"]["message"]


# replan after a clock jump (Simulation mode moves the clock forward)

def test_clock_jump_then_replan_keeps_the_invariant(client):
    set_clock(client, at("07:00"))
    trip = plan(client, start_date=TODAY, number_of_days=1, must_visit=[])["itinerary"]
    set_clock(client, at("13:02"))
    result = client.post("/api/simulate/rain", json={
        "itinerary_id": trip["itinerary_id"], "day": 1, "start": "11:00", "end": "18:00", "severity": "high",
        "consent": True}).json()
    if result["status"] == "unchanged":
        pytest.skip("no outdoor stop after 11:00 in the fixture plan")
    before = {v["poi_id"]: v for v in trip["days"][0]["visits"]}
    for v in result["itinerary"]["days"][0]["visits"]:
        frozen = v["poi_id"] in before and before[v["poi_id"]]["departure"] <= "11:00" and before[v["poi_id"]]["arrival"] == v["arrival"]
        assert frozen or v["arrival"] >= "13:05", v


# replan from here

def test_replan_from_here_rebuilds_the_rest_of_today_from_now(client):
    set_clock(client, at("07:00"))
    trip = plan(client, start_date=TODAY, number_of_days=1, must_visit=[])["itinerary"]
    first = trip["days"][0]["visits"][0]
    done = client.post(f"/api/itineraries/{trip['itinerary_id']}/edit", json={
        "base_version": trip["version"], "op": "mark_status", "day": 1, "poi_id": first["poi_id"], "status": "completed"}).json()
    version = done["itinerary"]["version"]

    set_clock(client, at("13:02"))
    here = {"lat": first["lat"] + 0.01, "lon": first["lon"]}
    body = client.post(f"/api/itineraries/{trip['itinerary_id']}/edit", json={
        "base_version": version, "op": "replan_from_here", "start": here}).json()

    assert body["status"] == "applied", body
    visits = body["itinerary"]["days"][0]["visits"]
    assert visits[0]["poi_id"] == first["poi_id"] and visits[0]["status"] == "completed"
    assert visits[0]["arrival"] == first["arrival"]  # done stays as it was
    upcoming = [v for v in visits[1:]]
    assert all(v["arrival"] >= "13:05" for v in upcoming), upcoming
    assert body["warnings"][0].startswith("Rebuilt the rest of day 1 from 13:05")
    dropped = [w for w in body["warnings"] if "no longer fits" in w]
    assert len(upcoming) + len(dropped) == len(trip["days"][0]["visits"]) - 1

    undone = client.post(f"/api/itineraries/{trip['itinerary_id']}/undo",
                         json={"base_version": body["itinerary"]["version"]})
    assert undone.status_code == 200  # an ordinary version: undo works


def test_replan_from_here_only_for_today(client):
    set_clock(client, at("07:00"))
    trip = plan(client, start_date="2026-12-12", number_of_days=1)["itinerary"]
    response = client.post(f"/api/itineraries/{trip['itinerary_id']}/edit", json={
        "base_version": trip["version"], "op": "replan_from_here", "day": 1})
    assert response.status_code == 422 and "today" in response.json()["error"]["message"]
