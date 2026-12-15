"""GET /api/capabilities: which v2 features this server has (docs/API_V2.md section 2).

A feature is on when its route path is registered on the app, so merging a module's endpoints turns it on with no
flag to flip. Paths must match the contract strings exactly, including `{itinerary_id}`.

FastAPI 0.141 keeps included routers as nested objects in `app.routes` (no `path` attribute), so the flat
`getattr(r, "path")` check from the contract sketch only sees routes added directly on the app. The OpenAPI path list
(public API, built once and cached by FastAPI) covers every included router, so both are used.
"""

import logging
import os
import threading
import time
from typing import Callable, Optional

import requests

from fastapi import APIRouter, FastAPI, Request

logger = logging.getLogger(__name__)
router = APIRouter()

FEATURE_PATHS = {
    "mode": "/api/mode",
    "live": "/api/itineraries/{itinerary_id}/position",
    "reminders": "/api/reminders/dispatch",
    "push": "/api/push/subscribe",
    "checkup": "/api/itineraries/{itinerary_id}/checkup",
    "nl_parse": "/api/nl/parse",
    "results": "/api/results",
    "split": "/api/itineraries/{itinerary_id}/split",
    "groups": "/api/trips",
    "agent": "/api/agent/graph",
    "events": "/api/events",
    "learning": "/api/learning/summary",
    "discover": "/api/discover",  # proposed for Meenakshi's v3 work; off until that route exists
    "place_search": "/api/places/search",  # M4.1: Google Places / local trigram search
    "places": "/api/places/{poi_id}",
    "navigation": "/api/reroute",  # spec 5: Start, turn-by-turn and in-place reroutes
    "alerts": "/api/alerts",  # spec 9: conditions touching the trip (Simulation's located events; Live: none yet)
}

# `sim` is not a backend route any more (decision C1: the simulator is a separate service). It is on when the backend
# has the mode switch AND the simulator at SIM_URL answers GET /health, checked with a short timeout and cached.
SIM_CHECK_TIMEOUT_S = 1.0
SIM_CHECK_TTL_S = 15.0
_sim_cache: dict[str, tuple[float, bool]] = {}
_sim_lock = threading.Lock()


def _http_ok(url: str) -> bool:
    try:
        return requests.get(url, timeout=SIM_CHECK_TIMEOUT_S).ok
    except requests.RequestException:
        return False


def simulator_answers(sim_url: Optional[str], probe: Optional[Callable[[str], bool]] = None,
                      clock: Callable[[], float] = time.monotonic) -> bool:
    probe = probe or _http_ok  # looked up at call time, so tests can replace _http_ok
    if not sim_url:
        return False
    with _sim_lock:
        hit = _sim_cache.get(sim_url)
        if hit and clock() - hit[0] < SIM_CHECK_TTL_S:
            return hit[1]
    ok = probe(sim_url.rstrip("/") + "/health")
    with _sim_lock:
        _sim_cache[sim_url] = (clock(), ok)
    return ok


def registered_paths(app: FastAPI) -> set:
    have = {getattr(r, "path", None) for r in app.routes}

    try:
        have |= set((app.openapi() or {}).get("paths", {}))
    except Exception as e:  # a broken schema must not take capabilities down; flat paths still count
        logger.warning("capabilities: OpenAPI path list unavailable (%s); using top-level routes only", e)

    return have


def detect_features(have: set, sim_url: Optional[str] = None, push_ready: bool = True) -> dict[str, bool]:
    features = {name: path in have for name, path in FEATURE_PATHS.items()}
    features["sim"] = features["mode"] and simulator_answers(sim_url)
    # push: the route alone is not enough; without VAPID keys (or pywebpush) the key call can only answer 503.
    features["push"] = features["push"] and push_ready
    features["traffic_google"] = (os.getenv("TRAFFIC_PROVIDER") or "").strip().lower() == "google" and bool(
        (os.getenv("GOOGLE_MAPS_API_KEY") or "").strip()
    )
    return features


@router.get("/api/capabilities")
def capabilities(request: Request):
    runtime = getattr(request.app.state, "runtime", None)
    push_ready = getattr(request.app.state, "push", None) is not None
    return {"version": 2, "features": detect_features(registered_paths(request.app), getattr(runtime, "sim_url", None), push_ready)}
