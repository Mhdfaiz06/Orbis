"""Impact analyzer and constraint generator, on the real Orbis itinerary.

Ported from the prototype by Lakshmi Krishna V R (origin/lakshmi-new, agentic_ai/app/agents.py). Hers matched
`closures[].location` against a sample itinerary by exact name. Here:

- a closure names a verified place by `poi_id` or by `location` (its name, case-insensitive). A place that is not in
  the region's verified list is refused, not guessed (CLAUDE.md: never invent places).
- closures, rain and a delay are all accepted; `status: "open"` lifts the agent's own closures for that place.
- the analyzer reports every stop of the head version that the update touches; the constraints it hands on are
  applied through the monitor (closures registered, rain set on the mock forecast, delay passed to the check).
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Any, Optional

from backend.app.conditions.weather import weather_mode
from backend.app.monitor.service import MonitorService

from .state import AgentState

CLOSURE_SOURCE = "agent"


class UpdateError(ValueError):
    """The environmental update cannot be applied as given (unknown place, bad time, wrong day)."""


# itinerary summary

def summarise(stored) -> dict:
    """The head version as the prototype's itinerary shape: activities in visit order, ids are poi_ids."""

    first = stored.itinerary.trip_request.start_date
    activities = []

    for day, route in sorted(stored.itinerary.daily_routes.items()):
        for visit in route.visits:
            activities.append({
                "id": visit.poi.id,
                "name": visit.poi.name,
                "location": visit.poi.name,
                "day": day,
                "date": (first + timedelta(days=day - 1)).isoformat(),
                "start_time": visit.arrival_time.strftime("%H:%M"),
                "end_time": visit.departure_time.strftime("%H:%M"),
                "duration_minutes": visit.visit_duration(),
                "type": "outdoor" if visit.poi.outdoor and not visit.poi.indoor else "indoor",
                "added_by": getattr(visit.added_by, "value", visit.added_by),
            })

    return {
        "trip_id": stored.itinerary_id,
        "version": stored.version,
        "region": stored.region,
        "start_date": first.isoformat(),
        "days": len(stored.itinerary.daily_routes),
        "activities": activities,
    }


def trip_span(stored) -> tuple[datetime, datetime]:
    first = stored.itinerary.trip_request.start_date
    last = first + timedelta(days=max(stored.itinerary.daily_routes or {1: None}) - 1)
    return datetime.combine(first, time(0, 0)), datetime.combine(last, time(23, 59))


# resolving the update

def _place(entry: dict, places: dict[str, dict], by_name: dict[str, list[str]]) -> str:
    poi_id = (entry.get("poi_id") or "").strip()

    if poi_id:
        if poi_id not in places:
            raise UpdateError(f"{poi_id} is not a verified place in this region.")
        return poi_id

    name = (entry.get("location") or entry.get("name") or "").strip()

    if not name:
        raise UpdateError("A closure needs a poi_id or a location.")

    matches = by_name.get(name.casefold(), [])

    if not matches:
        raise UpdateError(f"'{name}' is not a verified place in this region.")

    if len(matches) > 1:
        raise UpdateError(f"'{name}' matches {len(matches)} places ({', '.join(matches)}); send the poi_id.")

    return matches[0]


def _when(value: Optional[str], default: datetime, field: str) -> datetime:
    if not value:
        return default

    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as e:
        raise UpdateError(f"{field} must be an ISO date-time, got '{value}'.") from e

    return parsed.replace(tzinfo=None)


def resolve_update(monitor: MonitorService, stored, data: dict) -> dict:
    """{closures: [...], reopen: [poi_id], rain: {date: [(t, t)]}, delay: {...} | None}, all checked.

    Raises UpdateError for anything that does not resolve to a verified place, a trip day or a valid time.
    """

    rows = monitor.planner._load_pois(stored.region)
    places = {row["poi_id"]: row for row in rows}
    by_name: dict[str, list[str]] = {}

    for row in rows:
        by_name.setdefault((row.get("name") or "").casefold(), []).append(row["poi_id"])

    start, end = trip_span(stored)
    closures, reopen = [], []

    for entry in data.get("closures") or []:
        if not isinstance(entry, dict):
            raise UpdateError("Each closure must be an object.")

        poi_id = _place(entry, places, by_name)
        status = (entry.get("status") or "closed").strip().lower()

        if status == "open":
            reopen.append(poi_id)
            continue

        if status != "closed":
            raise UpdateError(f"Closure status must be 'closed' or 'open', got '{status}'.")

        lo, hi = _when(entry.get("from"), start, "from"), _when(entry.get("to"), end, "to")

        if lo >= hi:
            raise UpdateError(f"The closure of {places[poi_id]['name']} must end after it starts.")

        closures.append({"poi_id": poi_id, "name": places[poi_id].get("name"), "from": lo, "to": hi,
                         "reason": entry.get("reason") or "Closed"})

    rain: dict[date, list[tuple[time, time]]] = {}
    weather = data.get("weather") or {}

    for day, windows in (weather.get("rain") or {}).items():
        try:
            parsed_day = date.fromisoformat(day)
            rain[parsed_day] = [(time.fromisoformat(a), time.fromisoformat(b)) for a, b in windows]
        except (TypeError, ValueError) as e:
            raise UpdateError(f"Rain must be {{\"YYYY-MM-DD\": [[\"HH:MM\", \"HH:MM\"], ...]}}, got {day}: {windows}.") from e

        if not start.date() <= parsed_day <= end.date():
            raise UpdateError(f"{day} is not a day of this trip ({start.date()} to {end.date()}).")

    # a dry report ({"YYYY-MM-DD": []}, what a stateless n8n sends for a clear day) is accepted in live mode too
    if any(rain.values()) and weather_mode() != "mock":
        raise UpdateError("Reported rain can only be applied with WEATHER_MODE=mock; in live mode the forecast is used.")

    delay = None
    raw_delay = data.get("delay")

    if raw_delay:
        try:
            delay = {"day": int(raw_delay["day"]), "minutes": int(raw_delay["minutes"]),
                     "from_time": raw_delay.get("from_time")}
        except (KeyError, TypeError, ValueError) as e:
            raise UpdateError("A delay needs an integer day and minutes.") from e

        if delay["day"] not in stored.itinerary.daily_routes:
            raise UpdateError(f"Day {delay['day']} is not part of this trip.")

        if not 1 <= delay["minutes"] <= 600:
            raise UpdateError("A delay must be between 1 and 600 minutes.")

    return {"closures": closures, "reopen": reopen, "rain": rain, "delay": delay}


# graph nodes

def impact_analyzer(state: AgentState) -> AgentState:
    """Which stops of the head version the update touches (by poi_id and time)."""

    itinerary = state["itinerary"]
    resolved = state["resolved"]
    affected: list[str] = []

    for activity in itinerary["activities"]:
        start = datetime.fromisoformat(f"{activity['date']}T{activity['start_time']}")
        end = datetime.fromisoformat(f"{activity['date']}T{activity['end_time']}")

        closed = any(c["poi_id"] == activity["id"] and c["from"] < end and start < c["to"]
                     for c in resolved["closures"])
        wet = activity["type"] == "outdoor" and any(
            datetime.combine(d, a) < end and start < datetime.combine(d, b)
            for d, windows in resolved["rain"].items() for a, b in windows)
        late = bool(resolved["delay"]) and activity["day"] == resolved["delay"]["day"]

        if (closed or wet or late) and activity["id"] not in affected:
            affected.append(activity["id"])

    return {
        "impact_detected": bool(affected),
        "affected_activities": affected,
        "replanning_required": bool(affected),
    }


def constraint_generator(state: AgentState) -> AgentState:
    """One constraint per change the replanner must respect; nothing is applied here."""

    resolved = state["resolved"]
    affected = set(state["affected_activities"])
    constraints: list[dict[str, Any]] = []

    for c in resolved["closures"]:
        kind = "remove_activity" if c["poi_id"] in affected else "avoid_place"
        constraints.append({"type": kind, "activity_id": c["poi_id"], "name": c["name"],
                            "from": c["from"].isoformat(timespec="minutes"), "to": c["to"].isoformat(timespec="minutes"),
                            "reason": c["reason"]})

    for poi_id in resolved["reopen"]:
        constraints.append({"type": "reopen_place", "activity_id": poi_id, "reason": "Reported open again"})

    for day, windows in sorted(resolved["rain"].items()):
        constraints.append({"type": "avoid_rain", "date": day.isoformat(),
                            "windows": [[a.strftime("%H:%M"), b.strftime("%H:%M")] for a, b in windows],
                            "activity_ids": [a["id"] for a in state["itinerary"]["activities"]
                                             if a["date"] == day.isoformat() and a["id"] in affected]})

    if resolved["delay"]:
        constraints.append({"type": "shift_for_delay", **resolved["delay"]})

    return {"constraints": constraints}
