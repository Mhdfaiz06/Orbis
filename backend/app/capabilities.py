"""GET /api/capabilities: which v2 features this server has (docs/API_V2.md section 2).

A feature is on when its route path is registered on the app, so merging a module's endpoints turns it on with no
flag to flip. Paths must match the contract strings exactly, including `{itinerary_id}`.

FastAPI 0.141 keeps included routers as nested objects in `app.routes` (no `path` attribute), so the flat
`getattr(r, "path")` check from the contract sketch only sees routes added directly on the app. The OpenAPI path list
(public API, built once and cached by FastAPI) covers every included router, so both are used.
"""

import logging
import os

from fastapi import APIRouter, FastAPI, Request

logger = logging.getLogger(__name__)
router = APIRouter()

FEATURE_PATHS = {
    "mode": "/api/mode",
    "sim": "/api/sim/events",
    "live": "/api/itineraries/{itinerary_id}/position",
    "reminders": "/api/reminders/dispatch",
    "push": "/api/push/subscribe",
    "checkup": "/api/itineraries/{itinerary_id}/checkup",
    "nl_parse": "/api/nl/parse",
    "results": "/api/results",
    "split": "/api/itineraries/{itinerary_id}/split",
    "groups": "/api/trips",
    "agent": "/api/agent/graph",
}


def registered_paths(app: FastAPI) -> set:
    have = {getattr(r, "path", None) for r in app.routes}

    try:
        have |= set((app.openapi() or {}).get("paths", {}))
    except Exception as e:  # a broken schema must not take capabilities down; flat paths still count
        logger.warning("capabilities: OpenAPI path list unavailable (%s); using top-level routes only", e)

    return have


def detect_features(have: set) -> dict[str, bool]:
    features = {name: path in have for name, path in FEATURE_PATHS.items()}
    features["traffic_google"] = (os.getenv("TRAFFIC_PROVIDER") or "").strip().lower() == "google" and bool(
        (os.getenv("GOOGLE_MAPS_API_KEY") or "").strip()
    )
    return features


@router.get("/api/capabilities")
def capabilities(request: Request):
    return {"version": 2, "features": detect_features(registered_paths(request.app))}
