"""GET /api/push/key and POST /api/push/subscribe (docs/API_V2.md section 6)."""

from __future__ import annotations

from fastapi import APIRouter, Body, Request

from ..api.routes import _error_body
from .service import NOT_SET_UP

router = APIRouter()


def _service(request: Request):
    return getattr(request.app.state, "push", None)


@router.get("/api/push/key")
def push_key(request: Request):
    service = _service(request)
    if service is None:
        return _error_body(503, "unavailable", getattr(request.app.state, "push_reason", "") or NOT_SET_UP)
    return {"key": service.public_key}


@router.post("/api/push/subscribe")
def push_subscribe(request: Request, subscription: dict = Body(...)):
    endpoint = subscription.get("endpoint") if isinstance(subscription, dict) else None
    if not isinstance(endpoint, str) or not endpoint.startswith("https://"):
        return _error_body(422, "validation", "A push subscription needs an https endpoint.")
    service = _service(request)
    if service is None:
        return _error_body(503, "unavailable", getattr(request.app.state, "push_reason", "") or NOT_SET_UP)
    service.subscribe({"endpoint": endpoint, "keys": subscription.get("keys") or {}})
    return {"ok": True}
