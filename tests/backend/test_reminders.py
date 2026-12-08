"""Reminders (Task Guide 2 v3, section 6.6): leave-now 15 min before the needed departure, one check-up after each
day's 3rd stop, and POST /api/reminders/dispatch sending each reminder once."""

from datetime import date, datetime, time, timedelta
from types import SimpleNamespace

from backend.app.reminders.engine import checkup, due
from backend.app.scheduling.models import VisitStatus
from tests.monitor.conftest import TOKEN, client, monitor, trip  # noqa: F401 (fixtures)

DAY = date(2026, 11, 3)


def _at(hhmm):
    return datetime.combine(DAY, time.fromisoformat(hhmm))


def _visit(poi, arrive, leave, drive, status=VisitStatus.PLANNED):
    return SimpleNamespace(poi=SimpleNamespace(id=poi, name=poi.title()), arrival_time=_at(arrive),
                           departure_time=_at(leave), travel_time_from_previous=drive, status=status)


def _itinerary(*visits):
    request = SimpleNamespace(start_date=DAY, daily_end_time=time(18, 0))
    return SimpleNamespace(trip_request=request, daily_routes={1: SimpleNamespace(visits=list(visits))})


PLAN = _itinerary(_visit("fort", "09:30", "10:30", 20), _visit("lake", "11:00", "11:45", 30),
                  _visit("market", "12:00", "13:00", 15), _visit("garden", "14:00", "15:00", 25))


def test_leave_now_starts_15_minutes_before_the_needed_departure():
    assert due(PLAN, _at("08:54")) == []                 # leave by 09:10, reminder from 08:55
    (r,) = due(PLAN, _at("08:55"))
    assert (r["kind"], r["poi_id"], r["key"]) == ("leave_now", "fort", "leave_now:1:fort")
    assert r["leave_by"] == "2026-11-03T09:10:00" and r["at"] == "2026-11-03T08:55:00"
    (r,) = due(PLAN, _at("09:05"))
    assert r["message"] == "Leave in 5 min (by 09:10) to reach Fort at 09:30 (20 min drive)."
    assert due(PLAN, _at("09:10"))[0]["message"].startswith("Leave now (by 09:10)")
    assert due(PLAN, _at("09:11")) == []                 # past the departure: no leave-now any more
    assert [r["poi_id"] for r in due(PLAN, _at("10:20"))] == ["lake"]  # next stop: leave by 10:30


def test_done_stops_are_not_reminded():
    plan = _itinerary(_visit("fort", "09:30", "10:30", 20, VisitStatus.SKIPPED), _visit("lake", "09:40", "11:45", 10))
    assert [r["poi_id"] for r in due(plan, _at("09:20"))] == ["lake"]
    assert due(_itinerary(), _at("09:00")) == []


def test_checkup_once_after_the_third_stop():
    assert checkup(PLAN, _at("12:59")) == []
    (c,) = checkup(PLAN, _at("13:00"))
    assert (c["kind"], c["key"], c["poi_id"]) == ("checkup", "checkup:1", "market")
    assert c["message"].startswith("How is day 1 going? 3 stops done, 1 to go.")
    assert checkup(PLAN, _at("18:00")) == []             # the day is over
    short = _itinerary(_visit("fort", "09:30", "10:30", 20), _visit("lake", "11:00", "11:45", 30))
    assert checkup(short, _at("17:00")) == []


# -- POST /api/reminders/dispatch -------------------------------------------------------------


def _dispatch(client, **body):  # noqa: F811
    return client.post("/api/reminders/dispatch", json=body, headers={"X-Monitor-Token": TOKEN})


def test_dispatch_needs_the_monitor_token(client):  # noqa: F811
    assert client.post("/api/reminders/dispatch", json={}).status_code == 401


def test_dispatch_sends_each_reminder_once(client, monitor, trip):  # noqa: F811
    stored = monitor.repository.get(trip["itinerary_id"])
    visits = stored.itinerary.daily_routes[1].visits
    first = visits[0]
    leave_by = first.arrival_time - timedelta(minutes=first.travel_time_from_previous)
    monitor.clock = lambda: leave_by - timedelta(minutes=10)

    r = _dispatch(client)
    assert r.status_code == 200, r.text
    (reminder,) = r.json()["reminders"]
    assert reminder["kind"] == "leave_now" and reminder["poi_id"] == first.poi.id
    assert reminder["itinerary_id"] == trip["itinerary_id"] and reminder["version"] == 1
    assert _dispatch(client).json() == {"now": r.json()["now"], "count": 0, "reminders": []}  # sent once

    third = visits[2]
    monitor.clock = lambda: third.departure_time + timedelta(minutes=1)
    kinds = [x["kind"] for x in _dispatch(client, itinerary_ids=[trip["itinerary_id"]]).json()["reminders"]]
    assert "checkup" in kinds and kinds.count("checkup") == 1
    assert "checkup" not in [x["kind"] for x in _dispatch(client).json()["reminders"]]


def test_dispatch_outside_trip_days_and_unknown_trip(client, monitor, trip):  # noqa: F811
    monitor.clock = lambda: datetime(2026, 12, 25, 9, 0)
    assert _dispatch(client).json()["count"] == 0
    assert _dispatch(client, itinerary_ids=["nope"]).status_code == 404
