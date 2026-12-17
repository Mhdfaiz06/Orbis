"""Monitor, proposals, closures, delay and conditions routes (V1_API_AND_DATA.md sections 2.5 and 3)."""

from __future__ import annotations

import hmac
import logging
from datetime import date, datetime, time, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, Header, Query, Request
from pydantic import BaseModel, Field

from ..api.routes import _error_body, _v1_error, itinerary_out
from ..conditions.itinerary import build_itinerary_conditions
from ..conditions.schemas import ConditionsOut
from ..conditions.weather import WeatherFetchError, weather_mode
from ..observability import span, trace
from ..runtime.sim import SimUnavailable
from ..schemas import ItineraryOut
from . import config
from .graph import run_check
from .loop import MonitorLoop
from .schemas import (
    AcceptIn,
    CheckOut,
    ClosureIn,
    ClosureOut,
    DeclineIn,
    DelayIn,
    DelayOut,
    MockWeatherIn,
    ProposalOut,
    ThresholdResetIn,
    TickIn,
    TickOut,
)
from .service import ForecastUnavailable, MonitorService, ProposalStateError, conditions_hook
from .store import ClosureNotFound, ProposalNotFound
from .targets import fetch_targets, flatten

logger = logging.getLogger(__name__)

router = APIRouter()


def get_monitor(request: Request) -> MonitorService:
    return request.app.state.monitor


def _now(monitor: MonitorService) -> datetime:
    clock = getattr(monitor, "clock", None)
    return clock() if clock else config.local_now()


def _error(e: Exception):
    if isinstance(e, ProposalNotFound):
        return _error_body(404, "not_found", f"Proposal {e.args[0]} not found.")

    if isinstance(e, ClosureNotFound):
        return _error_body(404, "not_found", f"Closure {e.args[0]} not found.")

    if isinstance(e, ProposalStateError):
        return _error_body(409, "conflict", str(e), {"proposal_status": e.status})

    if isinstance(e, WeatherFetchError):
        return _error_body(502, "unavailable", str(e))

    if isinstance(e, (SimUnavailable, ForecastUnavailable)):
        return _error_body(503, "unavailable", str(e))

    return _v1_error(e)


def proposal_out(monitor: MonitorService, proposal: dict) -> ProposalOut:
    preview = monitor.preview_of(proposal)
    public = {k: v for k, v in proposal.items() if k not in ("preview", "note", "explanation_rejected")}
    public["preview_itinerary"] = itinerary_out(preview, not preview.violations, preview.violations, preview.warnings)
    return ProposalOut.model_validate(public)


# monitor

def get_loop(request: Request) -> MonitorLoop:
    loop = getattr(request.app.state, "monitor_loop", None)

    if loop is None:
        loop = request.app.state.monitor_loop = MonitorLoop(request.app.state.monitor,
                                                            getattr(request.app.state, "runtime", None))

    return loop


def token_error(x_monitor_token: Optional[str], what: str = "the tick endpoint"):
    """None when X-Monitor-Token matches MONITOR_TOKEN; otherwise the 503 / 401 error response."""

    expected = config.monitor_token()

    if not expected:
        return _error_body(503, "unavailable", f"MONITOR_TOKEN is not set on the server; {what} is disabled.")

    if not x_monitor_token or not hmac.compare_digest(x_monitor_token, expected):
        return _error_body(401, "unauthorized", "Missing or wrong X-Monitor-Token.")

    return None


@router.post("/api/monitor/tick", response_model=TickOut)
def monitor_tick(body: TickIn, request: Request, x_monitor_token: Optional[str] = Header(None)):
    denied = token_error(x_monitor_token)

    if denied is not None:
        return denied

    # The same step the background loop runs; an explicit tick checks every itinerary (or the ones named).
    result = get_loop(request).step(ids=body.itinerary_ids, trigger="api")

    if result["now"] is None:
        return _error_body(503, "unavailable", result["error"], {"skipped": result["skipped"]})

    return TickOut(checked=result["checked"], proposals_created=result["proposals_created"],
                   skipped=result["skipped"], warnings=result["warnings"], trace_id=result["trace_id"])


@router.get("/api/monitor/status")
def monitor_status(request: Request):
    """Is the loop running, when did it last check, what did it find (the panel shows "last ran 20 s ago")."""

    return get_loop(request).status()


@router.post("/api/monitor/thresholds/reset")
def reset_thresholds(body: ThresholdResetIn, request: Request, x_monitor_token: Optional[str] = Header(None)):
    """Decisions made before now stop counting towards the learned threshold of one kind ({"kind": "rain"}) or all ({})."""

    denied = token_error(x_monitor_token, "the threshold reset")

    if denied is not None:
        return denied

    if body.kind is not None and body.kind not in config.KIND_WEIGHTS:
        return _error_body(422, "validation", f"kind must be one of {', '.join(config.KIND_WEIGHTS)}, got '{body.kind}'.")

    monitor = get_monitor(request)

    try:
        now = _now(monitor)
        kinds = monitor.reset_thresholds(body.kind, now)
        return {"reset": kinds, "at": now.replace(microsecond=0).isoformat(), **monitor.learning_status()}
    except Exception as e:
        return _error(e)


@router.get("/api/monitor/targets")
def monitor_targets(request: Request, itinerary_id: Optional[str] = Query(None, min_length=1, max_length=64),
                    x_monitor_token: Optional[str] = Header(None)):
    """The trips and places an outside weather fetcher (n8n) should watch: remaining dates and stops still ahead.

    `fetches` has one row per place with Open-Meteo-ready parameters; what n8n finds goes to
    POST /api/agent/environmental-update."""

    denied = token_error(x_monitor_token, "the targets endpoint")

    if denied is not None:
        return denied

    monitor = get_monitor(request)

    try:
        now = _now(monitor)
        ids = [itinerary_id] if itinerary_id else get_loop(request).active_ids(now)
        targets = fetch_targets(monitor.repository, ids, now)
    except Exception as e:
        return _error(e)

    return {"now": now.replace(microsecond=0).isoformat(), "targets": targets, "fetches": flatten(targets)}


def get_n8n_sync(request: Request):
    from .n8n_bridge import N8nSync

    syncer = getattr(request.app.state, "n8n_sync", None)

    if syncer is None:
        monitor = get_monitor(request)
        syncer = request.app.state.n8n_sync = N8nSync(monitor, get_loop(request), lambda: _now(monitor))

    return syncer


@router.post("/api/monitor/n8n-sync")
def n8n_sync_now(request: Request, x_monitor_token: Optional[str] = Header(None)):
    """Send the watched places to the n8n Cloud webhook now and hand its rain windows to the agent.

    Returns {sent, results, agent: [{trip_id, status}], error} (or {sent: 0, results: 0, skipped} with no trips)."""

    denied = token_error(x_monitor_token, "the n8n sync")

    if denied is not None:
        return denied

    return get_n8n_sync(request).run()


@router.get("/api/monitor/n8n-sync/last")
def n8n_sync_last(request: Request, x_monitor_token: Optional[str] = Header(None)):
    """The last n8n sync result and when it ran (wall time)."""

    denied = token_error(x_monitor_token, "the n8n sync")

    if denied is not None:
        return denied

    return get_n8n_sync(request).last()


@router.post("/api/itineraries/{itinerary_id}/check", response_model=CheckOut)
def check_itinerary_now(itinerary_id: str, monitor: MonitorService = Depends(get_monitor)):
    try:
        with trace() as trace_id:
            with span("monitor.tick", component="monitor", input={"itinerary_ids": [itinerary_id], "trigger": "check"}):
                state = run_check(monitor, itinerary_id, _now(monitor))

        proposal = proposal_out(monitor, state["proposal"]) if state.get("proposal") else None
    except Exception as e:
        return _error(e)

    return CheckOut(proposal=proposal, skipped=state.get("skip_reason") if proposal is None else None,
                    warnings=state.get("warnings", []), trace_id=trace_id)


# proposals

@router.get("/api/proposals", response_model=list[ProposalOut])
def list_proposals(itinerary_id: Optional[str] = Query(None),
                   status: Optional[str] = Query(None, pattern=r"^(pending|accepted|declined|expired|superseded)$"),
                   monitor: MonitorService = Depends(get_monitor)):
    try:
        return [proposal_out(monitor, p) for p in monitor.proposals(itinerary_id, status, _now(monitor))]
    except Exception as e:
        return _error(e)


@router.post("/api/proposals/{proposal_id}/accept", response_model=ItineraryOut)
def accept_proposal(proposal_id: str, body: AcceptIn, monitor: MonitorService = Depends(get_monitor)):
    try:
        with trace():
            with span("monitor.accept", component="monitor", input={"proposal_id": proposal_id,
                                                                    "base_version": body.base_version}) as s:
                stored = monitor.accept(proposal_id, body.base_version, _now(monitor))
                s.output = {"version": stored.version}
    except Exception as e:
        return _error(e)

    return itinerary_out(stored, not stored.violations, stored.violations, stored.warnings, stored.version)


@router.post("/api/proposals/{proposal_id}/decline", response_model=ProposalOut)
def decline_proposal(proposal_id: str, body: DeclineIn, monitor: MonitorService = Depends(get_monitor)):
    try:
        with trace():
            with span("monitor.decline", component="monitor", input={"proposal_id": proposal_id}):
                proposal = monitor.decline(proposal_id, body.note, _now(monitor))

        return proposal_out(monitor, proposal)
    except Exception as e:
        return _error(e)


# closures

@router.post("/api/conditions/closures", response_model=ClosureOut)
def add_closure(body: ClosureIn, monitor: MonitorService = Depends(get_monitor)):
    try:
        return monitor.add_closure(body.region, body.poi_id, datetime.fromisoformat(body.from_),
                                   datetime.fromisoformat(body.to), body.reason, body.source)
    except Exception as e:
        return _error(e)


@router.get("/api/conditions/closures", response_model=list[ClosureOut])
def list_closures(region: Optional[str] = Query(None, pattern=r"^[a-z0-9_]+$"),
                  monitor: MonitorService = Depends(get_monitor)):
    return monitor.store.list_closures(region)


@router.delete("/api/conditions/closures/{closure_id}", status_code=204)
def delete_closure(closure_id: str, monitor: MonitorService = Depends(get_monitor)):
    try:
        monitor.store.delete_closure(closure_id)
    except Exception as e:
        return _error(e)

    return None


# delay

@router.post("/api/itineraries/{itinerary_id}/delay", response_model=DelayOut)
def report_delay(itinerary_id: str, body: DelayIn, monitor: MonitorService = Depends(get_monitor)):
    delay = {"day": body.day, "minutes": body.minutes, "from_time": body.from_time}

    try:
        stored = monitor.repository.get(itinerary_id)

        if body.day not in stored.itinerary.daily_routes:
            raise ValueError(f"Day {body.day} is not part of this trip.")

        with trace() as trace_id:
            with span("monitor.tick", component="monitor", input={"itinerary_ids": [itinerary_id], "trigger": "delay"}):
                state = run_check(monitor, itinerary_id, _now(monitor), delay=delay, dry_run=body.commit)

        proposal = state.get("proposal")
        warnings = state.get("warnings", [])

        if proposal is None:
            return DelayOut(status="unchanged", warnings=warnings, trace_id=trace_id)

        if not body.commit:
            return DelayOut(status="proposal", proposal=proposal_out(monitor, proposal), warnings=warnings, trace_id=trace_id)

        applied = monitor.preview_of(proposal)
        applied.version = stored.version
        monitor.repository.save(applied, source="user_edit", summary=f"Running {body.minutes} min late on day {body.day}")
    except Exception as e:
        return _error(e)

    return DelayOut(status="applied", version=applied.version, trace_id=trace_id, warnings=warnings,
                    itinerary=itinerary_out(applied, not applied.violations, applied.violations, applied.warnings,
                                            applied.version))


# conditions

@router.get("/api/itineraries/{itinerary_id}/conditions", response_model=ConditionsOut)
def itinerary_conditions(itinerary_id: str, refresh: bool = Query(False), monitor: MonitorService = Depends(get_monitor)):
    """Conditions for every stop of the head version. Manual closures count as closures here too.

    `refresh` is accepted for the contract; nothing is cached yet, so every call fetches the forecast.
    """

    try:
        with trace():
            return compute_conditions(monitor, monitor.repository.get(itinerary_id))
    except Exception as e:
        return _error(e)


def compute_conditions(monitor: MonitorService, stored) -> dict:
    """Conditions for every stop of a stored itinerary, in the ConditionsOut shape (also used by GET .../checkup)."""

    now = _now(monitor)
    defaults, calendar, metas, closures = monitor.condition_inputs(stored)

    for closure in closures:
        if closure["poi_id"] in metas:
            metas[closure["poi_id"]]["closures"].append(closure)

    first = stored.itinerary.trip_request.start_date
    dates = [first + timedelta(days=d - 1) for d in sorted(stored.itinerary.daily_routes)]
    forecast = monitor.forecast(stored, dates, now.date())
    return build_itinerary_conditions(stored, forecast, calendar, defaults=defaults, metas=metas, now=now,
                                      stage_hook=conditions_hook)


# dev: mocked weather for the demo

@router.post("/api/monitor/mock-weather")
def set_mock_weather(body: MockWeatherIn, monitor: MonitorService = Depends(get_monitor)):
    if weather_mode() != "mock":
        return _error_body(409, "conflict", "Mock weather can only be set when WEATHER_MODE=mock.")

    try:
        monitor.mock_rain = {
            date.fromisoformat(day): [(time.fromisoformat(a), time.fromisoformat(b)) for a, b in windows]
            for day, windows in body.rain.items()
        }
    except ValueError as e:
        return _error_body(422, "validation", str(e))

    return {"rain": {d.isoformat(): [[a.strftime("%H:%M"), b.strftime("%H:%M")] for a, b in w]
                     for d, w in monitor.mock_rain.items()}}


# alerts and the navigated trip (spec 9)

class WatchIn(BaseModel):
    itinerary_id: str = Field(min_length=1, max_length=64)


@router.post("/api/monitor/watch")
def watch_trip(body: WatchIn, request: Request):
    """Navigation started: the monitor checks this trip on every step (and older trips no longer crowd the loop)."""
    loop = get_loop(request)
    loop.watch(body.itinerary_id)
    _day_of_travel(request, body.itinerary_id)
    return {"watching": loop.watching()}


def _day_of_travel(request: Request, itinerary_id: str) -> None:
    """Spec 11 day of travel: today's stops get their status and today's hours once a day (background, budgeted)."""
    places = getattr(request.app.state, "places", None)
    planner = getattr(request.app.state, "planner", None)
    runtime = getattr(request.app.state, "runtime", None)
    if places is None or planner is None:
        return
    try:
        stored = planner.repository.get(itinerary_id)
    except Exception:
        return
    today = (runtime.now() if runtime is not None else datetime.now()).date()
    start = stored.itinerary.trip_request.start_date
    route = stored.itinerary.daily_routes.get((today - start).days + 1)
    if route is not None:
        places.prefetch([v.poi.id for v in route.visits], "day_of_travel", today=True)


@router.get("/api/alerts")
def get_alerts(request: Request, itinerary_id: str = Query(min_length=1), monitor: MonitorService = Depends(get_monitor)):
    """Conditions that touch this trip now or ahead (rain, closures, jams, crowds), each with what it affects and
    honest actions; a pending proposal for the same trip is linked. Simulation reads the simulator's located events;
    Live has no source for them yet and answers []."""
    from .alerts import LOOKAHEAD_KM, compute_alerts, remaining_stops, route_ahead

    runtime = getattr(request.app.state, "runtime", None)
    try:
        stored = monitor.repository.get(itinerary_id)
    except Exception as e:
        return _v1_error(e)
    if runtime is None or not runtime.is_sim:
        return []
    try:
        now = runtime.now()
        events = runtime.events().list()
        pos = runtime.positions().latest(itinerary_id)
    except SimUnavailable:
        return []
    itinerary = stored.itinerary
    day = (now.date() - itinerary.trip_request.start_date).days + 1
    route = itinerary.daily_routes.get(day)
    if route is None:
        return []
    order = [v.poi.id for v in route.visits]
    done: set[str] = set()
    if pos and pos.get("vehicle"):
        # stops before the one the car drives to (or is at) are behind it
        target = pos.get("poi_id") if pos.get("status") == "at_stop" else pos.get("next_poi_id")
        if target in order:
            done = set(order[: order.index(target) + (1 if pos.get("status") == "at_stop" else 0)])
        elif pos.get("status") == "finished":
            done = set(order)
    stops = remaining_stops(itinerary, day, done, now, pos if pos and pos.get("vehicle") else None)
    legs = list(getattr(stored.day_routes.get(day), "legs", []) or [])
    ahead = route_ahead(legs, stops, pos if pos and pos.get("vehicle") else None, LOOKAHEAD_KM)
    pending = monitor.refresh(itinerary_id, now)
    return compute_alerts(events, stops, ahead, pos if pos and pos.get("vehicle") else None, now, pending)
