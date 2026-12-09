"""Traffic as a monitor trigger (T8): a simulator traffic window that makes a planned leg arrive after the next stop's
closing time, or pushes the day past its end time, becomes a `delay` impact and goes through the same score.

Kept out of impact.py on purpose: impact.py looks at conditions at a stop; this looks at the legs between stops.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from typing import Optional

from ..scheduling.models import VisitStatus
from ..services.traffic import TrafficLeg, TrafficWindow, legs_in_traffic
from .impact import ConditionSnapshot, Impact

WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


@dataclass
class TrafficImpact(Impact):
    """A delay impact caused by traffic; `legs` are every slowed leg of that day (the proposal re-times with them)."""

    legs: list[TrafficLeg] = field(default_factory=list)


def closing_time(meta: Optional[dict], arrival: datetime) -> Optional[datetime]:
    """When the opening window that holds the planned arrival closes (None: no hours known, or not open then)."""

    if not meta:
        return None

    day = arrival.date()
    windows = meta.get("opening_hours", {}).get(WEEKDAYS[arrival.weekday()], [])

    for opens, closes in windows:
        start = datetime.combine(day, time.fromisoformat(opens))
        end = datetime.combine(day, time.fromisoformat(closes))

        if start <= arrival <= end:
            return end

    return None


def traffic_impacts(stored, snapshot: ConditionSnapshot, windows: list[TrafficWindow], now: datetime,
                    horizon: datetime) -> list[Impact]:
    """One delay impact per slowed leg that breaks the plan, on legs departing between now and the horizon."""

    itinerary = stored.itinerary
    legs = [leg for leg in legs_in_traffic(itinerary, stored.travel_matrix or {}, windows)
            if now <= leg.depart < horizon]
    impacts: list[Impact] = []

    for day in sorted({leg.day for leg in legs}):
        day_legs = [leg for leg in legs if leg.day == day]
        route = itinerary.daily_routes[day]
        visits = {v.poi.id: v for v in route.visits}
        day_date = itinerary.trip_request.start_date + timedelta(days=day - 1)
        day_end = datetime.combine(day_date, itinerary.trip_request.daily_end_time)
        ahead = [v for v in route.visits if v.status not in (VisitStatus.COMPLETED, VisitStatus.SKIPPED)]
        extra = sum(leg.extra_minutes for leg in day_legs)
        last = ahead[-1].departure_time + timedelta(minutes=extra) if ahead else None

        for leg in day_legs:
            visit = visits[leg.to_id]
            arrival = leg.depart + timedelta(minutes=leg.minutes)
            closes = closing_time(snapshot.metas.get(leg.to_id), visit.arrival_time)

            if closes is not None and arrival > closes:
                detail = f"{leg.text()}: arrives {arrival:%H:%M}, after it closes at {closes:%H:%M}"
                severity = "high"
            elif last is not None and last > day_end:
                detail = f"{leg.text()}: the day would end {last:%H:%M}, after {day_end:%H:%M}"
                severity = "medium"
            else:
                continue

            impacts.append(TrafficImpact("delay", leg.to_id, day, severity, detail, (leg.depart, arrival),
                                         leg.to_name, legs=day_legs))
            break  # one impact per day: the first leg that breaks it

    return impacts


LIVE_PROVIDERS = ("google", "tomtom")
LIVE_MIN_FACTOR = 1.05  # under 5% slower is noise, not a reason to re-plan


@dataclass(frozen=True)
class LiveTrafficWindow(TrafficWindow):
    """A per-leg window built from a live provider's answer (the leg's own departure minute)."""

    provider: str = "live"

    def text(self) -> str:
        return f"Live traffic x{self.factor:.1f} ({self.provider.capitalize() if self.provider != 'tomtom' else 'TomTom'})"


def live_windows(stored, provider, now: datetime, horizon: datetime) -> list[TrafficWindow]:
    """Live mode: ask the provider (cached per 15 minutes) about every leg still ahead that departs between now and
    the horizon; legs it reports at least 5% slower become windows, so traffic_impacts() treats them like the
    simulator's. Legs without coordinates or a matrix entry are skipped (nothing is guessed)."""

    itinerary = stored.itinerary
    request = itinerary.trip_request
    matrix = stored.travel_matrix or {}
    start = getattr(stored, "start", None)
    start_id = getattr(request, "start_location_id", None)
    name = getattr(provider, "name", "live")
    out: list[TrafficWindow] = []

    for day, route in sorted(itinerary.daily_routes.items()):
        day_date = request.start_date + timedelta(days=day - 1)
        prev_id, depart = start_id, datetime.combine(day_date, request.daily_start_time)
        prev_xy = (start.lat, start.lon) if start is not None else None
        for visit in route.visits:
            here = (visit.poi.location.latitude, visit.poi.location.longitude)
            info = matrix.get((prev_id, visit.poi.id)) if prev_id is not None else None
            ahead = visit.status not in (VisitStatus.COMPLETED, VisitStatus.SKIPPED)
            if ahead and info is not None and prev_xy is not None and now <= depart < horizon \
                    and info.travel_time_minutes > 0:
                base = float(info.travel_time_minutes)
                factor = provider.minutes(prev_xy, here, depart, base) / base
                if factor >= LIVE_MIN_FACTOR:
                    out.append(LiveTrafficWindow(depart - timedelta(seconds=30), depart + timedelta(seconds=30),
                                                 round(factor, 2), provider=name))
            prev_id, prev_xy, depart = visit.poi.id, here, visit.departure_time
    return out
