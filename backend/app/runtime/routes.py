"""GET /api/mode and POST /api/mode {"mode": "live" | "sim"}."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict

from ..api.routes import _error_body
from .mode import RuntimeState, get_runtime

router = APIRouter()


class ModeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Literal["live", "sim"]


def runtime_of(request: Request) -> RuntimeState:
    return getattr(request.app.state, "runtime", None) or get_runtime()


@router.get("/api/mode")
def get_mode(request: Request):
    return runtime_of(request).to_dict()


@router.post("/api/mode")
def set_mode(body: ModeIn, request: Request):
    runtime = runtime_of(request)
    runtime.set_mode(body.mode)
    out = runtime.to_dict()

    if runtime.is_sim and not out["sim_reachable"]:
        # The switch happened; say clearly that checks will be skipped until the simulator is up.
        out["warning"] = f"The simulator is not reachable at {runtime.sim_url}; checks are skipped until it is."

    return out
