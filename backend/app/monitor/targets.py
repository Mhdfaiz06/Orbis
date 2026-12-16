"""Which trips and places an outside weather fetcher (the n8n flow) should watch.

GET /api/monitor/targets answers this: for each active trip, its remaining dates and the places still ahead (the
start point plus every stop not completed or skipped). `flatten()` turns that into one row per place, ready to be
used as Open-Meteo query parameters; n8n then sends what it finds to POST /api/agent/environmental-update.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Iterable

from ..conditions.models import point_key
from ..conditions.weather import HOURLY_FIELDS, TIMEZONE
from ..scheduling.models import VisitStatus

_DONE = (VisitStatus.COMPLETED, VisitStatus.SKIPPED)


def _point(lat: float, lon: float, role: str, name: str) -> dict:
    return {"lat": round(float(lat), 5), "lon": round(float(lon), 5), "role": role, "name": name}


def trip_target(stored, now: datetime) -> dict | None:
    """The target of one stored itinerary, or None when it has no remaining dates or no places."""

    itinerary = stored.itinerary
    first = itinerary.trip_request.start_date
    today = now.date()
    days = {first + timedelta(days=d - 1): d for d in sorted(itinerary.daily_routes)}
    remaining = [d for d in sorted(days) if d >= today]

    if not remaining:
        return None

    points, seen = [], set()

    def add(lat, lon, role, name):
        key = point_key(lat, lon)
        if key not in seen:
            seen.add(key)
            points.append(_point(lat, lon, role, name))

    if stored.start is not None:
        add(stored.start.lat, stored.start.lon, "start", getattr(stored.start, "name", None) or "Start")

    for day_date in remaining:
        for visit in itinerary.daily_routes[days[day_date]].visits:
            if visit.status in _DONE:
                continue
            add(visit.poi.location.latitude, visit.poi.location.longitude, "stop", visit.poi.name)

    if not points:
        return None

    if stored.start is None:
        points[0]["role"] = "start"

    dates = [d.isoformat() for d in remaining]
    return {"itinerary_id": stored.itinerary_id, "version": stored.version, "dates": dates,
            "start_date": dates[0], "end_date": dates[-1], "points": points}


def fetch_targets(repository, itinerary_ids: Iterable[str], now: datetime) -> list[dict]:
    """Targets for the given itineraries; a missing id raises (the route turns it into 404)."""

    out = []

    for itinerary_id in itinerary_ids:
        target = trip_target(repository.get(itinerary_id), now)
        if target is not None:
            out.append(target)

    return out


def flatten(targets: list[dict]) -> list[dict]:
    """One row per place, carrying its trip's dates and the Open-Meteo hourly fields and timezone."""

    return [
        {"itinerary_id": t["itinerary_id"], "version": t["version"], "dates": t["dates"],
         "start_date": t["start_date"], "end_date": t["end_date"],
         "lat": p["lat"], "lon": p["lon"], "role": p["role"], "name": p["name"],
         "hourly": HOURLY_FIELDS, "timezone": TIMEZONE}
        for t in targets
        for p in t["points"]
    ]
