"""Orbis simulator HTTP service.

    uvicorn simulator.server:app --port 8100

Read endpoints (/sim/clock, /sim/weather/hourly, /sim/traffic/windows, /sim/closures,
/sim/crowd, /sim/position) are what the backend's sim adapters call. The control API
(/sim/control/*) and the god-mode panel (/) change the world. Errors use the backend's
envelope: {"error": {"code", "message", "details"}}.

Browser access (decision C1 in docs/webapp/1_INTEGRATION_AND_BUILD.md: the app calls the simulator directly):
  SIM_CORS_ORIGINS   comma list of allowed origins (default: the app dev server on 5174 and the backend on 8000)
  SIM_CONTROL_TOKEN  when set, every /sim/control/* call needs the header X-Sim-Token (else 401); reads stay open
"""

from __future__ import annotations

import hmac
import os
from datetime import date
from pathlib import Path
from typing import Literal, Optional

import requests
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

from .runner import ScenarioNotFound, list_scenarios, run_scenario
from .tracker import STYLES, demo_stops
from .world import CONDITIONS, CROWD_LEVELS, World

BACKEND_URL = os.getenv("SIM_BACKEND_URL", "http://localhost:8000").rstrip("/")
PANEL = Path(__file__).parent / "panel.html"

DEFAULT_CORS_ORIGINS = "http://localhost:5174,http://127.0.0.1:5174,http://localhost:8000,http://127.0.0.1:8000"

app = FastAPI(title="Orbis simulator", version="1.0.0")
world = World()


def cors_origins() -> list[str]:
    raw = os.getenv("SIM_CORS_ORIGINS") or DEFAULT_CORS_ORIGINS
    return [o.strip().rstrip("/") for o in raw.split(",") if o.strip()]


# -- error envelope ---------------------------------------------------------
_CODES = {400: "invalid_request", 404: "not_found", 405: "method_not_allowed", 422: "invalid_request",
          503: "unavailable"}


def _error(status: int, message: str, details: Optional[dict] = None) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {
        "code": _CODES.get(status, "error"), "message": message, "details": details or {}}})


@app.exception_handler(StarletteHTTPException)
async def _http_error(_req: Request, exc: StarletteHTTPException):
    return _error(exc.status_code, str(exc.detail))


@app.exception_handler(RequestValidationError)
async def _validation_error(_req: Request, exc: RequestValidationError):
    errors = [{"loc": list(e.get("loc", [])), "msg": e.get("msg", "")} for e in exc.errors()]
    return _error(422, "The request is not valid.", {"errors": errors})


@app.exception_handler(ValueError)
async def _value_error(_req: Request, exc: ValueError):
    return _error(400, str(exc))


# -- request bodies -----------------------------------------------------------
class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class WeatherIn(_Body):
    date: date
    from_: str = Field(alias="from", pattern=r"^\d{2}:\d{2}$")
    to: str = Field(pattern=r"^\d{2}:\d{2}$")
    condition: Literal[CONDITIONS]  # type: ignore[valid-type]


class TrafficIn(_Body):
    from_: str = Field(alias="from")
    to: str
    factor: float = Field(ge=1.0, le=3.0)


class ClosureIn(_Body):
    poi_id: str = Field(min_length=1)
    from_: str = Field(alias="from")
    to: str
    reason: str = Field(default="", max_length=200)
    region: str = Field(default="munnar", pattern=r"^[a-z0-9_]+$")


class CrowdIn(_Body):
    poi_id: str = Field(min_length=1)
    from_: str = Field(alias="from")
    to: str
    level: Literal[CROWD_LEVELS]  # type: ignore[valid-type]


class ClockIn(_Body):
    now: Optional[str] = None
    speed: Optional[float] = Field(default=None, gt=0, le=3600)
    paused: Optional[bool] = None
    jump_minutes: Optional[float] = Field(default=None, ge=-10080, le=10080)


class StopIn(_Body):
    poi_id: str
    name: str = ""
    lat: float
    lon: float
    arrival: str
    departure: str
    # road geometry of the leg that ends at this stop, [[lon, lat], ...] (the plan's legs[i].geometry); the traveller
    # drives along it. Without it the traveller moves in a straight line.
    path: Optional[list[list[float]]] = Field(default=None, max_length=20000)


class VehicleIn(_Body):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    speed_kmh: Optional[float] = Field(default=None, ge=20, le=120)
    itinerary_id: Optional[str] = None


class SegmentIn(_Body):
    kind: Literal["drive", "dwell"]
    path: Optional[list[list[float]]] = Field(default=None, max_length=20000)
    dwell_minutes: Optional[float] = Field(default=None, ge=0, le=24 * 60)
    to_poi_id: Optional[str] = None
    poi_id: Optional[str] = None
    name: str = ""
    wait: bool = False


class DriveIn(_Body):
    itinerary_id: str = Field(min_length=1)
    segments: list[SegmentIn] = Field(min_length=1, max_length=100)


class RerouteIn(_Body):
    segments: list[SegmentIn] = Field(min_length=1, max_length=100)


class DwellIn(_Body):
    extra_minutes: float = Field(gt=0, le=24 * 60)


class WhereIn(_Body):
    type: Literal["point", "vehicle", "poi", "route_ahead"] = "point"
    lat: Optional[float] = Field(default=None, ge=-90, le=90)
    lon: Optional[float] = Field(default=None, ge=-180, le=180)
    poi_id: Optional[str] = None
    ahead_km: Optional[float] = Field(default=None, gt=0, le=200)


class EventIn(_Body):
    kind: Literal["rain", "heavy_rain", "thunderstorm", "fog", "flood", "landslide", "road_closed", "traffic_jam",
                  "accident", "crowd"]
    where: WhereIn
    radius_m: Optional[float] = Field(default=None, gt=0, le=50000)
    start: Optional[str] = None
    duration_min: float = Field(default=120, gt=0, le=24 * 60)
    severity: Optional[int] = Field(default=None, ge=1, le=3)
    label: Optional[str] = Field(default=None, max_length=80)


class SpeedIn(_Body):
    speed_kmh: float = Field(ge=20, le=120)


class TravellerIn(_Body):
    itinerary_id: str = Field(min_length=1)
    style: Literal[tuple(STYLES)] = "punctual"  # type: ignore[valid-type]
    stops: Optional[list[StopIn]] = None


class ScenarioIn(_Body):
    itinerary_id: Optional[str] = None


@app.middleware("http")
async def _control_token(request: Request, call_next):
    """SIM_CONTROL_TOKEN set: /sim/control/* needs a matching X-Sim-Token header. Read at call time."""
    expected = (os.getenv("SIM_CONTROL_TOKEN") or "").strip()
    if expected and request.method != "OPTIONS" and request.url.path.startswith("/sim/control/"):
        given = request.headers.get("x-sim-token") or ""
        if not hmac.compare_digest(given.encode(), expected.encode()):
            return JSONResponse(status_code=401, content={"error": {
                "code": "unauthorized", "message": "This simulator needs its key (X-Sim-Token) to change the world.",
                "details": {}}})
    return await call_next(request)


# Added after the token middleware, so it wraps it: a 401 still carries the CORS headers the browser needs to read it.
app.add_middleware(CORSMiddleware, allow_origins=cors_origins(), allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
                   allow_headers=["Content-Type", "X-Sim-Token"])


# -- panel and health ---------------------------------------------------------
@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def panel():
    return PANEL.read_text(encoding="utf-8")


@app.get("/health")
def health():
    return {"ok": True, "service": "orbis-simulator"}


# -- read endpoints (the backend's sim adapters call these) -------------------
@app.get("/sim/clock")
def get_clock():
    return world.clock.to_dict()


@app.get("/sim/weather/hourly")
def get_weather(lat: float = Query(ge=-90, le=90), lon: float = Query(ge=-180, le=180), date: date = Query()):
    # Located events covering (lat, lon) first (spec 9), then the global windows, then the default.
    return world.hourly_weather(date, lat, lon)


@app.get("/sim/traffic/windows")
def get_traffic():
    return world.traffic_windows()


@app.get("/sim/closures")
def get_closures():
    return world.closure_rows()


@app.get("/sim/crowd")
def get_crowd():
    return list(world.crowd)


@app.get("/sim/position")
def get_position(itinerary_id: str):
    p = world.position_for(itinerary_id)
    if p is None:
        raise HTTPException(404, "No simulated traveller for this itinerary.")
    return p


@app.get("/sim/vehicle")
def get_vehicle():
    """The vehicle, or null when no start point has been set (not a 404: the panel polls this every second)."""
    return world.vehicle_dict()


@app.post("/sim/control/vehicle")
def control_vehicle(body: VehicleIn):
    return world.set_vehicle(body.lat, body.lon, body.speed_kmh, body.itinerary_id)


@app.post("/sim/control/vehicle/drive")
def control_vehicle_drive(body: DriveIn):
    return world.vehicle_drive(body.itinerary_id, [x.model_dump() for x in body.segments])


@app.post("/sim/control/vehicle/reroute")
def control_vehicle_reroute(body: RerouteIn):
    return world.vehicle_reroute([x.model_dump() for x in body.segments])


@app.post("/sim/control/vehicle/leave")
def control_vehicle_leave():
    return world.vehicle_leave()


@app.post("/sim/control/vehicle/dwell")
def control_vehicle_dwell(body: DwellIn):
    return world.vehicle_dwell(body.extra_minutes)


@app.post("/sim/control/vehicle/park")
def control_vehicle_park():
    return world.vehicle_park()


@app.post("/sim/control/vehicle/speed")
def control_vehicle_speed(body: SpeedIn):
    return world.vehicle_speed(body.speed_kmh)


@app.get("/sim/events")
def get_events():
    return world.events_dict()


def _poi_point(poi_id: str) -> tuple[float, float]:
    for p in get_pois("munnar")["pois"]:
        if p["poi_id"] == poi_id and p.get("lat") is not None:
            return float(p["lat"]), float(p["lon"])
    raise ValueError(f"unknown place {poi_id}")


@app.post("/sim/control/event")
def control_event(body: EventIn):
    where = body.where.model_dump()
    if body.where.type == "poi":
        if not body.where.poi_id:
            raise ValueError("where.poi_id is required for a place")
        where["lat"], where["lon"] = _poi_point(body.where.poi_id)
    return world.add_event(body.kind, where, body.duration_min, body.radius_m, body.start, body.severity, body.label)


@app.delete("/sim/control/event/{event_id}")
def control_event_delete(event_id: str):
    return world.delete_event(event_id)


@app.post("/sim/control/events/clear")
def control_events_clear():
    return world.clear_events()


@app.get("/sim/state")
def get_state():
    return world.state()


@app.get("/sim/scenarios")
def get_scenarios():
    return list_scenarios()


@app.get("/sim/pois")
def get_pois(region: str = Query("munnar", pattern=r"^[a-z0-9_]+$")):
    """Place picker for the panel. Proxies the backend's /api/pois (avoids browser CORS);
    falls back to the demo stops when the backend is not running."""
    try:
        r = requests.get(f"{BACKEND_URL}/api/pois", params={"region": region}, timeout=3)
        r.raise_for_status()
        data = r.json()
        items = data.get("pois", data) if isinstance(data, dict) else data
        pois = [{"poi_id": str(p.get("poi_id") or p.get("id") or p.get("key")), "name": p.get("name", ""),
                 "lat": p.get("latitude", p.get("lat")), "lon": p.get("longitude", p.get("lon"))}
                for p in items if isinstance(p, dict)]
        if pois:
            return {"source": "backend", "pois": pois}
    except (requests.RequestException, ValueError):
        pass
    return {"source": "demo", "pois": [{"poi_id": s.poi_id, "name": s.name, "lat": s.lat, "lon": s.lon}
                                       for s in demo_stops(world.clock.now())]}


@app.get("/sim/monitor")
def get_monitor_status():
    """The backend's GET /api/monitor/status, for the panel ("monitor last ran 20 s ago")."""
    try:
        r = requests.get(f"{BACKEND_URL}/api/monitor/status", timeout=3)
        r.raise_for_status()
        return {"reachable": True, **r.json()}
    except (requests.RequestException, ValueError):
        return {"reachable": False}


# -- control API --------------------------------------------------------------
@app.post("/sim/control/weather")
def control_weather(body: WeatherIn):
    world.add_weather(body.date, body.from_, body.to, body.condition)
    return world.state()


@app.post("/sim/control/traffic")
def control_traffic(body: TrafficIn):
    world.add_traffic(body.from_, body.to, body.factor)
    return world.state()


@app.post("/sim/control/closure")
def control_closure(body: ClosureIn):
    world.add_closure(body.poi_id, body.from_, body.to, body.reason, body.region)
    return world.state()


@app.post("/sim/control/crowd")
def control_crowd(body: CrowdIn):
    world.add_crowd(body.poi_id, body.from_, body.to, body.level)
    return world.state()


@app.post("/sim/control/clock")
def control_clock(body: ClockIn):
    world.set_clock(now=body.now, speed=body.speed, paused=body.paused, jump_minutes=body.jump_minutes)
    return world.state()


@app.post("/sim/control/traveller")
def control_traveller(body: TravellerIn):
    stops = [s.model_dump() for s in body.stops] if body.stops else None
    world.start_traveller(body.itinerary_id, body.style, stops)
    return world.state()


@app.post("/sim/control/scenario/{name}")
def control_scenario(name: str, body: Optional[ScenarioIn] = None):
    try:
        run_scenario(world, name, body.itinerary_id if body else None)
    except ScenarioNotFound:
        raise HTTPException(404, f"Unknown scenario: {name}.")
    return world.state()


@app.post("/sim/control/reset")
def control_reset():
    world.reset()
    return world.state()
