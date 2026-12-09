"""GET /api/mode and POST /api/mode {"mode": "live" | "sim"} (docs/API_V2.md section 3).

The answer is the runtime's own report (mode, modes, sim_url, sim_reachable) plus the contract's fields: clock (the
simulator's virtual time in sim mode, real local time in live; null when the simulator cannot be reached), weather,
traffic, ai, ai_wanted, gps, and sim_public_url (SIM_PUBLIC_URL, default sim_url): the simulator address a browser
should call, because SIM_URL may be an internal address.
"""

from __future__ import annotations

import logging
import os
from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict

from ..api.routes import _error_body
from ..config import get_settings
from .mode import RuntimeState, get_runtime
from .sim import SimUnavailable

logger = logging.getLogger(__name__)
router = APIRouter()


class ModeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Literal["live", "sim"]


def runtime_of(request: Request) -> RuntimeState:
    return getattr(request.app.state, "runtime", None) or get_runtime()


def mode_report(request: Request, runtime: RuntimeState) -> dict:
    out = runtime.to_dict()
    sim = runtime.is_sim
    settings = get_settings()

    try:  # when to_dict() already found the simulator down, do not wait for a second timeout
        out["clock"] = None if out.get("sim_reachable") is False else runtime.now().replace(microsecond=0).isoformat()
    except SimUnavailable as e:
        logger.warning("Mode report has no clock: %s", e)
        out["clock"] = None

    planner = getattr(request.app.state, "planner", None)
    provider = getattr(getattr(planner, "traffic_provider", None), "name", "osrm")
    wanted = "gemini" if settings.recommender_mode == "live" else "offline"
    has_key = bool((os.getenv("GEMINI_API_KEY") or "").strip())

    out.update({
        "weather": "mock" if sim else ("live" if settings.weather_mode == "live" else "mock"),
        "traffic": "sim" if sim else provider,
        "ai": "gemini" if wanted == "gemini" and has_key else "offline",
        "ai_wanted": wanted,
        "gps": "simulator" if sim else "device",
        "sim_public_url": (os.getenv("SIM_PUBLIC_URL") or "").strip().rstrip("/") or runtime.sim_url,
        # the live traffic provider hit its daily cap (or has no key): ETAs use planned times until tomorrow
        "traffic_provider_degraded": bool(getattr(getattr(planner, "traffic_provider", None), "degraded", False)),
    })
    return out


@router.get("/api/mode")
def get_mode(request: Request):
    return mode_report(request, runtime_of(request))


@router.post("/api/mode")
def set_mode(body: ModeIn, request: Request):
    runtime = runtime_of(request)
    runtime.set_mode(body.mode)
    out = mode_report(request, runtime)

    if runtime.is_sim and not out["sim_reachable"]:
        # The switch happened; say clearly that checks will be skipped until the simulator is up.
        out["warning"] = f"The simulator is not reachable at {runtime.sim_url}; checks are skipped until it is."

    return out
