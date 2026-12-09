"""POST /api/learning/run (monitor token) and GET /api/learning/summary (Task Guide 2 v3, sections 6.3-6.4)."""

from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Header, Request

from learning.aggregate import run, summary

from ..api.routes import _error_body
from ..monitor.routes import token_error
from ..observability import span, trace
from .routes import get_event_store

logger = logging.getLogger(__name__)

router = APIRouter()


@router.post("/api/learning/run")
def learning_run(request: Request, x_monitor_token: Optional[str] = Header(None)):
    """Recompute place_stats, co_visits, leg_stats and place_peak; returns row counts per table and took_ms."""

    denied = token_error(x_monitor_token, "the learning job")

    if denied is not None:
        return denied

    try:
        with trace():
            with span("learning.run", component="learning") as s:
                result = run(get_event_store(request))
                s.output = result
    except Exception as e:
        logger.exception("Learning job failed")
        return _error_body(503, "unavailable", f"The learning job failed: {type(e).__name__}: {e}")

    return result


@router.get("/api/learning/summary")
def learning_summary(request: Request):
    try:
        return summary(get_event_store(request))
    except Exception as e:
        logger.exception("Learning summary failed")
        return _error_body(503, "unavailable", f"The learning summary is unavailable: {type(e).__name__}.")
