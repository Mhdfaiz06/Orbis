"""Hard rule 0 (docs/webapp/5_MAPS_UX_PROMPT.md): one clock, and nothing is scheduled before it.

`now` is the runtime clock: Kerala wall time in Live mode, the simulator clock in Simulation mode
(RuntimeState.now). For a trip that starts today the first departure is moved to
max(requested start, now rounded UP to the next 5 minutes). A start date in the past is rejected.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Optional

SLOT_MINUTES = 5


class PastDateError(ValueError):
    """The trip's start date is before today (HTTP 422)."""


class DayOverError(ValueError):
    """The trip starts today but today's planning window has already ended (HTTP 422)."""


def next_slot(now: datetime, minutes: int = SLOT_MINUTES) -> datetime:
    """`now` rounded UP to the next `minutes` boundary (19:11 -> 19:15; 19:15:00 stays 19:15; 19:15:20 -> 19:20)."""
    base = now.replace(second=0, microsecond=0)
    if base == now and base.minute % minutes == 0:
        return base
    return base + timedelta(minutes=minutes - base.minute % minutes)


def check_start_date(start_date: date, now: datetime) -> None:
    if start_date < now.date():
        raise PastDateError(
            f"The trip start date {start_date.isoformat()} is in the past (today is {now.date().isoformat()}). "
            "Pick today or a later date."
        )


def floor_for(start_date: date, number_of_days: int, day_end: time, now: datetime,
              strict: bool = True) -> Optional[datetime]:
    """The `not_before` for a trip: next_slot(now) when one of its days is today, else None. Raises DayOverError when
    the trip starts today and the day's end time has passed (a later day of the trip is fine: nothing today)."""
    today = now.date()
    last = start_date + timedelta(days=max(1, number_of_days) - 1)
    if not (start_date <= today <= last):
        return None
    floor = next_slot(now)
    if (floor.date() > today or floor.time() >= day_end) and strict and start_date == today and number_of_days == 1:
        raise DayOverError(
            f"It is {now.strftime('%H:%M')} and the day ends at {day_end.strftime('%H:%M')}: nothing can be planned "
            "for today any more. Pick tomorrow, or a later end time."
        )
    return floor
