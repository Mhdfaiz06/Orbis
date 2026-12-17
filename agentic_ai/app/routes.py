"""Agent routes: send an environmental update, get the agent's run back.

POST /api/agent/environmental-update   (also /environmental-update, the prototype's path); X-Monitor-Token required
POST /api/itineraries/{id}/report-closure   the traveller reports one of their own stops closed; no token
GET  /api/agent/graph                  nodes and edges, for the docs and the Pipeline page

Outside reports (n8n, scripts) can change what the monitor believes about any trip (closures, rain, delays), so they
need the monitor token: 503 when MONITOR_TOKEN is not set on the server, 401 when it is missing or wrong. The n8n
webhook bridge (backend/app/monitor/n8n_bridge.py) calls `environmental_update()` in-process and needs no header.
The traveller's own report is narrower: a closure of a stop in that trip only, like "I'm running late".
"""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, Header, Request
from pydantic import BaseModel, Field

from backend.app.api.routes import _error_body
from backend.app.monitor.routes import _error, _now, proposal_out, token_error
from backend.app.monitor.service import MonitorService
from backend.app.observability import span, trace

from .agents import UpdateError, resolve_update, summarise
from .graph import NODES, run_update

router = APIRouter(tags=["agent"])


class EnvironmentalData(BaseModel):
    closures: list[dict[str, Any]] = Field(default_factory=list, description=(
        "[{poi_id | location, status: closed|open, from?, to?, reason?}]; from/to default to the whole trip"))
    weather: dict[str, Any] = Field(default_factory=dict, description=(
        '{"rain": {"YYYY-MM-DD": [["HH:MM", "HH:MM"]]}}; applied only with WEATHER_MODE=mock'))
    delay: Optional[dict[str, Any]] = Field(None, description='{"day": 1, "minutes": 40, "from_time": "HH:MM"}')


class EnvironmentalUpdateIn(BaseModel):
    trip_id: str = Field(..., description="The Orbis itinerary_id")
    environmental_data: EnvironmentalData


def get_monitor(request: Request) -> MonitorService:
    return request.app.state.monitor


PUBLIC = ("trip_id", "impact_detected", "affected_activities", "constraints", "replanning_required",
          "validation_result", "status", "reason", "warnings", "applied", "itinerary", "updated_itinerary")


def environmental_update(body: EnvironmentalUpdateIn, monitor: MonitorService = Depends(get_monitor)):
    data = body.environmental_data.model_dump()

    try:
        with trace() as trace_id:
            with span("agent.update", component="agent", input={"trip_id": body.trip_id, "environmental_data": data}) as s:
                stored = monitor.repository.get(body.trip_id)
                resolved = resolve_update(monitor, stored, data)
                itinerary = summarise(stored)
                state = run_update(monitor, {
                    "trip_id": body.trip_id,
                    "now": _now(monitor),
                    "itinerary": itinerary,
                    "environmental_data": data,
                    "resolved": resolved,
                    "impact_detected": False,
                    "affected_activities": [],
                    "constraints": [],
                    "updated_itinerary": itinerary,
                    "validation_result": {},
                    "replanning_required": False,
                    "proposal": None,
                    "status": "no_impact",
                    "reason": None,
                    "warnings": [],
                })
                s.output = {"status": state["status"], "proposal": (state.get("proposal") or {}).get("id")}

        out = {k: state.get(k) for k in PUBLIC}
        out["environmental_data"] = data
        out["proposal"] = proposal_out(monitor, state["proposal"]).model_dump(mode="json") if state.get("proposal") else None
        out["trace_id"] = trace_id
        return out
    except UpdateError as e:
        return _error_body(422, "validation", str(e))
    except Exception as e:
        return _error(e)


def environmental_update_route(body: EnvironmentalUpdateIn, monitor: MonitorService = Depends(get_monitor),
                               x_monitor_token: Optional[str] = Header(None)):
    """An outside report (n8n, a script): needs X-Monitor-Token. The token is compared, never logged or echoed."""

    denied = token_error(x_monitor_token, "the environmental-update agent")

    if denied is not None:
        return denied

    return environmental_update(body, monitor)


router.add_api_route("/api/agent/environmental-update", environmental_update_route, methods=["POST"],
                     summary="Apply an environmental update and propose a replan (consent-gated; X-Monitor-Token)")
router.add_api_route("/environmental-update", environmental_update_route, methods=["POST"],
                     summary="Prototype path; same as /api/agent/environmental-update (X-Monitor-Token)")


class ClosureReportIn(BaseModel):
    poi_id: str = Field(..., description="A stop of this trip (head version)")
    reason: Optional[str] = Field(None, max_length=200, description="What the traveller saw, e.g. 'Closed for repairs'")


@router.post("/api/itineraries/{itinerary_id}/report-closure")
def report_closure(itinerary_id: str, body: ClosureReportIn, monitor: MonitorService = Depends(get_monitor)):
    """The traveller reports one of their own stops closed: the same agent, limited to that one closure. No token,
    like POST /api/itineraries/{id}/delay; a proposal still changes nothing until the traveller accepts it."""

    try:
        stops = {a["id"] for a in summarise(monitor.repository.get(itinerary_id))["activities"]}
    except Exception as e:
        return _error(e)

    if body.poi_id not in stops:
        return _error_body(422, "validation", f"{body.poi_id} is not a stop of this trip.")

    closure = {"poi_id": body.poi_id, "status": "closed", "reason": (body.reason or "").strip() or "Reported closed"}
    return environmental_update(EnvironmentalUpdateIn(trip_id=itinerary_id,
                                                      environmental_data={"closures": [closure]}), monitor)


@router.get("/api/agent/graph")
def agent_graph():
    return {
        "nodes": [{"id": name, "stage": stage} for name, stage in NODES],
        "edges": [
            {"from": "impact_analyzer", "to": "constraint_generator"},
            {"from": "constraint_generator", "to": "apply_constraints"},
            {"from": "apply_constraints", "to": "replanner", "when": "a stop is affected"},
            {"from": "apply_constraints", "to": "end", "when": "no stop is affected"},
            {"from": "replanner", "to": "validator"},
            {"from": "validator", "to": "notify"},
            {"from": "notify", "to": "end"},
        ],
        "consent": "A proposal changes nothing until it is accepted (POST /api/proposals/{id}/accept).",
    }
