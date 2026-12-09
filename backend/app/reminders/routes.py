"""Reminders, notifications and the trip check-up (docs/API_V2.md section 6).

POST /api/reminders/dispatch (monitor token): the reminders due now, each sent once. Every reminder sent becomes a
notification (numbered, in memory) that GET /api/notifications lists, and is pushed to subscribed phones when push is set
up. The monitor loop dispatches after every check, so notifications appear without n8n; n8n may still call dispatch.
GET /api/itineraries/{id}/checkup: plain checks on the current plan (closed or closing-soon stops, the day check-up)."""

from __future__ import annotations

import logging
import threading
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Header, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from ..api.routes import _error_body
from ..conditions.schemas import ConditionsOut
from ..monitor import config as monitor_config
from ..monitor.impact import trip_dates
from ..monitor.routes import compute_conditions, token_error
from ..observability import trace
from ..runtime.sim import SimUnavailable
from .engine import checkup, due

logger = logging.getLogger(__name__)

router = APIRouter()


class DispatchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    itinerary_ids: list[str] = Field(default_factory=list)


NOTIFICATION_PAGE = 50


def notification_for(reminder: dict, itinerary_id: str, sim: bool) -> dict:
    """The contract's notification fields for one reminder (id and at are set by the store)."""

    if reminder["kind"] == "leave_now":
        title = f"Time to leave for {reminder['name']}"
    elif reminder["kind"] == "checkup":
        title = f"How is day {reminder['day']} going?"
    else:
        title = reminder.get("name") or reminder["kind"].replace("_", " ").capitalize()
    return {"itinerary_id": itinerary_id, "kind": reminder["kind"], "title": title, "body": reminder["message"],
            "severity": "info", "poi_id": reminder.get("poi_id"), "sim": 1 if sim else 0}


class ReminderDispatcher:
    """Remembers which reminders went out (itinerary, version, key), so a dispatch never repeats one."""

    def __init__(self, repository) -> None:
        self.repository = repository
        self._sent: set[tuple[str, int, str]] = set()
        self._notifications: list[dict] = []
        self._lock = threading.Lock()
        self.push = None  # PushService when web push is set up (main.py); None sends nothing

    def notifications(self, itinerary_id: str, since: int = 0) -> list[dict]:
        """Notifications of one itinerary with id > since, oldest first, at most NOTIFICATION_PAGE."""

        with self._lock:
            rows = [n for n in self._notifications if n["itinerary_id"] == itinerary_id and n["id"] > since]
        return [{k: v for k, v in n.items() if k != "itinerary_id"} for n in rows[:NOTIFICATION_PAGE]]

    def active_ids(self, now: datetime) -> list[str]:
        """Itineraries with a trip day today (reminders are about today)."""

        out = []

        for itinerary_id in self.repository.ids():
            try:
                if now.date() in trip_dates(self.repository.get(itinerary_id).itinerary):
                    out.append(itinerary_id)
            except Exception:
                logger.exception("Reminders could not read %s", itinerary_id)

        return out

    def dispatch(self, now: datetime, ids: Optional[list[str]] = None, sim: bool = False) -> list[dict]:
        out, fresh = [], []

        with self._lock:
            for itinerary_id in (ids or self.active_ids(now)):
                stored = self.repository.get(itinerary_id)

                for reminder in due(stored.itinerary, now) + checkup(stored.itinerary, now):
                    sent_key = (itinerary_id, stored.version, reminder["key"])

                    if sent_key in self._sent:
                        continue

                    self._sent.add(sent_key)
                    out.append({**reminder, "itinerary_id": itinerary_id, "version": stored.version})
                    note = {"id": len(self._notifications) + 1, "at": now.isoformat(timespec="minutes"),
                            **notification_for(reminder, itinerary_id, sim)}
                    self._notifications.append(note)
                    fresh.append(note)

        if self.push is not None:
            for note in fresh:
                self.push.send({"title": note["title"], "body": note["body"], "tag": note["kind"]})

        return out


def get_dispatcher(request: Request) -> ReminderDispatcher:
    dispatcher = getattr(request.app.state, "reminders", None)

    if dispatcher is None:
        dispatcher = request.app.state.reminders = ReminderDispatcher(request.app.state.planner.repository)

    return dispatcher


@router.post("/api/reminders/dispatch")
def dispatch_reminders(request: Request, body: Optional[DispatchIn] = None, x_monitor_token: Optional[str] = Header(None)):
    denied = token_error(x_monitor_token, "reminder dispatch")

    if denied is not None:
        return denied

    monitor = request.app.state.monitor
    clock = getattr(monitor, "clock", None)

    try:
        now = (clock() if clock else monitor_config.local_now()).replace(microsecond=0)
        runtime = getattr(request.app.state, "runtime", None)
        reminders = get_dispatcher(request).dispatch(now, (body.itinerary_ids if body else None) or None,
                                                     sim=bool(runtime and runtime.is_sim))
    except SimUnavailable as e:
        return _error_body(503, "unavailable", str(e))
    except KeyError as e:
        return _error_body(404, "not_found", f"Itinerary {e.args[0]} not found.")

    return {"now": now.isoformat(), "count": len(reminders), "reminders": reminders}



@router.get("/api/notifications")
def list_notifications(request: Request, itinerary_id: str = Query(..., min_length=1), since: int = Query(0, ge=0)):
    """Notifications with id > since for one itinerary, oldest first, at most 50 (the app polls this every 5 s)."""

    return get_dispatcher(request).notifications(itinerary_id, since)


@router.get("/api/itineraries/{itinerary_id}/checkup")
def itinerary_checkup(itinerary_id: str, request: Request):
    """Plain checks on the head version: [{id, severity, text, day}], empty when all is well. Never an error for a
    known itinerary: if the conditions cannot be read (weather or simulator down) that is one info line."""

    monitor = request.app.state.monitor

    try:
        stored = monitor.repository.get(itinerary_id)
    except KeyError:
        return _error_body(404, "not_found", f"Itinerary {itinerary_id} not found.")

    names = {v.poi.id: (v.poi.name or v.poi.id) for route in stored.itinerary.daily_routes.values() for v in route.visits}
    checks: list[dict] = []

    try:
        with trace():  # the conditions code records spans, as in GET .../conditions
            report = ConditionsOut.model_validate(compute_conditions(monitor, stored))
        for stop in report.stops:
            name = names.get(stop.poi_id, stop.poi_id)
            if stop.status in ("closed", "seasonal_closure"):
                text = f"{name} is closed on day {stop.day}." if stop.status == "closed" else \
                    f"{name} is closed for the season on day {stop.day}."
                checks.append({"id": f"closed_day{stop.day}_{stop.poi_id}", "severity": "warn", "text": text,
                               "day": stop.day})
            elif stop.status == "closes_soon":
                when = f" at {stop.closes}" if stop.closes else " soon"
                checks.append({"id": f"closes_soon_day{stop.day}_{stop.poi_id}", "severity": "info",
                               "text": f"{name} closes{when} on day {stop.day}; the plan arrives close to that.",
                               "day": stop.day})
    except Exception as e:  # weather or simulator unreachable: say so instead of failing the whole check-up
        logger.warning("Check-up could not read conditions for %s: %s", itinerary_id, e)
        checks.append({"id": "conditions_unavailable", "severity": "info",
                       "text": "Opening hours and weather could not be checked just now.", "day": None})

    try:
        clock = getattr(monitor, "clock", None)
        now = (clock() if clock else monitor_config.local_now()).replace(microsecond=0)
        for reminder in checkup(stored.itinerary, now):
            checks.append({"id": reminder["key"].replace(":", "_"), "severity": "info", "text": reminder["message"],
                           "day": reminder["day"]})
    except SimUnavailable as e:
        logger.warning("Check-up has no clock for %s: %s", itinerary_id, e)

    return checks
