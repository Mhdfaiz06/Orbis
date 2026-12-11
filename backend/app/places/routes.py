"""/api/places: curated place details (docs/API_V2.md section 7b).

  GET  /api/places/review                    places that need a human check, with their raw sources side by side
  GET  /api/places/usage                     this month's Google Places use (console; old shape kept)
  GET  /api/places/budget                    per-tier used/cap this month, days left, paused (spec 11)
  GET  /api/places/{poi_id}                  the curated record, provenance, stale, enrichment, cache
  GET  /api/places/{poi_id}/facts            merged facts with per-field source and age (never a paid call unless
                                             ?fetch=missing and the policy allows)
  POST /api/places/{poi_id}/refresh          "Refresh details": the new record, or {"refused": rate_limited |
                                             budget_paused | daily_cap | budget_tight | no_key | no_match}
  POST /api/places/{poi_id}/review           {"action": "approve" | "edit", "fields": {...}, "note": ""} (X-Monitor-Token)

Rate limited per client (PLACES_RATE_PER_MIN, default 60): every miss can cost a Google request.
"""

from __future__ import annotations

import os
import threading
import time
from collections import defaultdict, deque
from typing import Literal, Optional

from fastapi import APIRouter, Header, Request
from pydantic import BaseModel, ConfigDict, Field

from ..api.routes import _error_body
from ..monitor.routes import token_error

router = APIRouter()


class _RateLimit:
    def __init__(self) -> None:
        self._hits: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str, per_minute: int) -> bool:
        now = time.monotonic()
        with self._lock:
            q = self._hits[key]
            while q and now - q[0] > 60:
                q.popleft()
            if len(q) >= per_minute:
                return False
            q.append(now)
            return True


_limit = _RateLimit()


def _limited(request: Request):
    try:
        per_minute = int(os.getenv("PLACES_RATE_PER_MIN") or 60)
    except ValueError:
        per_minute = 60
    client = request.client.host if request.client else "unknown"
    if not _limit.allow(client, per_minute):
        return _error_body(429, "rate_limited", "Too many place requests; try again in a minute.")
    return None


def _service(request: Request):
    return request.app.state.places


class ReviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["approve", "edit"]
    fields: dict = Field(default_factory=dict)
    note: str = Field(default="", max_length=500)


@router.get("/api/places/review")
def places_review(request: Request, limit: int = 100):
    return _service(request).review_queue(max(1, min(limit, 500)))


@router.get("/api/places/usage")
def places_usage(request: Request):
    return _service(request).usage()


@router.get("/api/places/budget")
def places_budget(request: Request):
    return _service(request).budget.status()


@router.get("/api/places/{poi_id}")
def place_details(poi_id: str, request: Request):
    limited = _limited(request)
    if limited is not None:
        return limited
    svc = _service(request)
    try:
        answer = svc.get(poi_id)
    except KeyError:
        return _error_body(404, "not_found", f"Place {poi_id} not found.")
    # spec 11: the sheet's Refresh button state, the month's budget, and Google's attribution when Google data shows
    google_shown = any(p.get("source") == "google" for p in (answer["place"].get("provenance") or {}).values())
    return {**answer, "refresh": svc.refresh_state(poi_id), "budget": svc.budget.status(),
            "attribution": "Google Maps" if google_shown else None}


@router.get("/api/places/{poi_id}/facts")
def place_facts(poi_id: str, request: Request, fetch: Optional[Literal["missing"]] = None):
    svc = _service(request)
    try:
        if fetch == "missing":
            limited = _limited(request)
            if limited is not None:
                return limited
            svc.get(poi_id)  # sheet-open policy: only missing groups, only within the budget
        facts = svc.facts(poi_id).to_dict()
    except KeyError:
        return _error_body(404, "not_found", f"Place {poi_id} not found.")
    return {**facts, "refresh": svc.refresh_state(poi_id), "budget": svc.budget.status()}


@router.post("/api/places/{poi_id}/refresh")
def place_refresh(poi_id: str, request: Request):
    """The traveller's "Refresh details" (no token: once per place per hour, within the monthly budget)."""
    limited = _limited(request)
    if limited is not None:
        return limited
    try:
        return _service(request).refresh(poi_id)
    except KeyError:
        return _error_body(404, "not_found", f"Place {poi_id} not found.")


@router.post("/api/places/{poi_id}/review")
def place_review(poi_id: str, body: ReviewIn, request: Request, x_monitor_token: Optional[str] = Header(None)):
    denied = token_error(x_monitor_token, "place review")
    if denied is not None:
        return denied
    try:
        return _service(request).review(poi_id, body.action, body.fields, body.note)
    except KeyError:
        return _error_body(404, "not_found", f"Place {poi_id} has no curated record yet.")
    except ValueError as e:
        return _error_body(422, "validation", str(e))
