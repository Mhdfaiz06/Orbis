"""POST /api/reminders/dispatch (monitor token): the reminders due now, each sent once. Push is not wired yet; the
answer lists what would be pushed, so n8n (or a later push service) can deliver it."""

from __future__ import annotations

import logging
import threading
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Header, Request
from pydantic import BaseModel, ConfigDict, Field

from ..api.routes import _error_body
from ..monitor import config as monitor_config
from ..monitor.impact import trip_dates
from ..monitor.routes import token_error
from ..runtime.sim import SimUnavailable
from .engine import checkup, due

logger = logging.getLogger(__name__)

router = APIRouter()


class DispatchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    itinerary_ids: list[str] = Field(default_factory=list)


class ReminderDispatcher:
    """Remembers which reminders went out (itinerary, version, key), so a dispatch never repeats one."""

    def __init__(self, repository) -> None:
        self.repository = repository
        self._sent: set[tuple[str, int, str]] = set()
        self._lock = threading.Lock()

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

    def dispatch(self, now: datetime, ids: Optional[list[str]] = None) -> list[dict]:
        out = []

        with self._lock:
            for itinerary_id in (ids or self.active_ids(now)):
                stored = self.repository.get(itinerary_id)

                for reminder in due(stored.itinerary, now) + checkup(stored.itinerary, now):
                    sent_key = (itinerary_id, stored.version, reminder["key"])

                    if sent_key in self._sent:
                        continue

                    self._sent.add(sent_key)
                    out.append({**reminder, "itinerary_id": itinerary_id, "version": stored.version})

        return out


def get_dispatcher(request: Request) -> ReminderDispatcher:
    dispatcher = getattr(request.app.state, "reminders", None)

    if dispatcher is None:
        dispatcher = request.app.state.reminders = ReminderDispatcher(request.app.state.planner.repository)

    return dispatcher


@router.post("/api/reminders/dispatch")
def dispatch_reminders(body: DispatchIn, request: Request, x_monitor_token: Optional[str] = Header(None)):
    denied = token_error(x_monitor_token, "reminder dispatch")

    if denied is not None:
        return denied

    monitor = request.app.state.monitor
    clock = getattr(monitor, "clock", None)

    try:
        now = (clock() if clock else monitor_config.local_now()).replace(microsecond=0)
        reminders = get_dispatcher(request).dispatch(now, body.itinerary_ids or None)
    except SimUnavailable as e:
        return _error_body(503, "unavailable", str(e))
    except KeyError as e:
        return _error_body(404, "not_found", f"Itinerary {e.args[0]} not found.")

    return {"now": now.isoformat(), "count": len(reminders), "reminders": reminders}

