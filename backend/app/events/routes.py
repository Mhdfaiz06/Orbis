"""POST /api/events: up to 50 trip events per call; invalid items and unknown types are skipped and counted."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from ..api.routes import _error_body
from ..observability import span, trace
from ..runtime.mode import get_runtime
from .intake import MAX_EVENTS, take
from .store import InMemoryEventStore

logger = logging.getLogger(__name__)

router = APIRouter()


class EventsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    events: list[Any]


def get_event_store(request: Request):
    store = getattr(request.app.state, "events", None)

    if store is None:
        store = request.app.state.events = InMemoryEventStore()

    return store


def _sim_mode(request: Request) -> bool:
    runtime = getattr(request.app.state, "runtime", None) or get_runtime()
    return runtime.is_sim


@router.post("/api/events", status_code=202)
def post_events(body: EventsIn, request: Request):
    if len(body.events) > MAX_EVENTS:
        return _error_body(422, "validation", f"At most {MAX_EVENTS} events per call, got {len(body.events)}.",
                           {"max_events": MAX_EVENTS})

    with trace():
        with span("events.ingest", input={"count": len(body.events)}) as s:
            intake = take(body.events, simulated_default=_sim_mode(request))

            if intake.events:
                try:
                    get_event_store(request).add_events(intake.events, intake.legs)
                except Exception as e:
                    logger.exception("Could not store %d events", len(intake.events))
                    return _error_body(503, "unavailable", f"Events could not be stored: {type(e).__name__}.")

            s.output = {"accepted": len(intake.events), "skipped": intake.skipped, "legs": len(intake.legs)}

    if intake.skipped:
        logger.info("POST /api/events skipped %d item(s): %s", len(intake.skipped), intake.skipped[:5])

    return JSONResponse(status_code=202, content={"accepted": len(intake.events), "skipped": len(intake.skipped)})
