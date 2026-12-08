"""What to remind the traveller of, at a given time. Pure functions over a scheduling Itinerary; no state, no I/O.

  due(itinerary, now)      leave-now: from LEAVE_NOW_MINUTES before the departure the next stop needs (its planned
                           arrival minus the drive to it) until that departure
  checkup(itinerary, now)  one "how is it going" check per day, from the end of the day's 3rd stop until the day ends

Reminders are dicts: {kind, key, day, poi_id, name, at, message, ...}; `key` identifies the reminder, so a dispatcher
can send each one once.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Optional

from ..scheduling.models import Itinerary, Visit, VisitStatus

LEAVE_NOW_MINUTES = 15
CHECKUP_AFTER_STOP = 3


def _open(visit: Visit) -> bool:
    return visit.status == VisitStatus.PLANNED


def _hhmm(value: datetime) -> str:
    return f"{value:%H:%M}"


def next_stop(itinerary: Itinerary, now: datetime) -> Optional[tuple[int, Visit]]:
    """The first planned stop that has not been reached yet (arrival after now)."""

    for day, route in sorted(itinerary.daily_routes.items()):
        for visit in route.visits:
            if _open(visit) and visit.arrival_time > now:
                return day, visit

    return None


def due(itinerary: Itinerary, now: datetime) -> list[dict]:
    """The leave-now reminder for the next stop, when now is within LEAVE_NOW_MINUTES of the needed departure."""

    found = next_stop(itinerary, now)

    if found is None:
        return []

    day, visit = found
    drive = int(visit.travel_time_from_previous or 0)
    leave_by = visit.arrival_time - timedelta(minutes=drive)
    remind_at = leave_by - timedelta(minutes=LEAVE_NOW_MINUTES)

    if not remind_at <= now <= leave_by:
        return []

    name = visit.poi.name or visit.poi.id
    left = int((leave_by - now).total_seconds() // 60)
    when = "now" if left <= 0 else f"in {left} min"
    message = (f"Leave {when} (by {_hhmm(leave_by)}) to reach {name} at {_hhmm(visit.arrival_time)}"
               + (f" ({drive} min drive)." if drive else "."))
    return [{"kind": "leave_now", "key": f"leave_now:{day}:{visit.poi.id}", "day": day, "poi_id": visit.poi.id,
             "name": name, "at": remind_at.isoformat(), "leave_by": leave_by.isoformat(),
             "arrive_at": visit.arrival_time.isoformat(), "message": message}]


def checkup(itinerary: Itinerary, now: datetime) -> list[dict]:
    """A check-up for each day whose 3rd stop has ended and which is not over yet (at most one per day)."""

    out = []
    request = itinerary.trip_request

    for day, route in sorted(itinerary.daily_routes.items()):
        if len(route.visits) < CHECKUP_AFTER_STOP:
            continue

        third = route.visits[CHECKUP_AFTER_STOP - 1]
        day_end = datetime.combine(request.start_date + timedelta(days=day - 1), request.daily_end_time)

        if not third.departure_time <= now < day_end:
            continue

        done = max(CHECKUP_AFTER_STOP, sum(1 for v in route.visits if v.status == VisitStatus.COMPLETED))
        left = len(route.visits) - done
        message = (f"How is day {day} going? {done} stop{'s' if done != 1 else ''} done"
                   + (f", {left} to go." if left else ", that was the last one.")
                   + " Running late or want a change? Open Orbis.")
        out.append({"kind": "checkup", "key": f"checkup:{day}", "day": day, "poi_id": third.poi.id,
                    "name": third.poi.name or third.poi.id, "at": third.departure_time.isoformat(),
                    "message": message})

    return out
