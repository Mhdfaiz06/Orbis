"""The virtual world: clock, weather, traffic, closures, crowd, travellers and a log.

All control functions live here; the HTTP server and the scenario runner both call them.
Inputs are validated here (ValueError on bad input) so every caller gets the same rules.
"""

from __future__ import annotations

import itertools
import threading
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Optional

from .clock import Clock
from .events import EventLog, WorldEvent
from .tracker import Stop, Traveller, demo_stops
from .located import KINDS as EVENT_KINDS, WEATHER_RANK, WHERE, Event, metres, same_place
from .vehicle import Segment, Vehicle, public

# Same values as backend WeatherCondition (backend/app/scheduling/models.py).
CONDITIONS = ("clear", "cloudy", "rain", "heavy_rain", "storm", "hot", "unknown")
CROWD_LEVELS = ("low", "medium", "high")
MIN_TRAFFIC, MAX_TRAFFIC = 1.0, 3.0

# Synthetic numbers per condition: precipitation mm/h, rain probability %, temperature C, WMO code.
_WEATHER_ROWS = {
    "clear": (0.0, 0, 24.0, 0),
    "cloudy": (0.0, 10, 22.0, 3),
    "rain": (2.5, 80, 20.0, 61),
    "heavy_rain": (10.0, 95, 19.0, 65),
    "storm": (20.0, 95, 19.0, 95),
    "hot": (0.0, 0, 37.0, 0),
    "unknown": (None, None, None, None),
}
DEFAULT_CONDITION = "clear"


@dataclass(frozen=True)
class WeatherWindow:
    day: date
    start: time
    end: time
    condition: str

    def covers(self, at: datetime) -> bool:
        return at.date() == self.day and self.start <= at.time() < self.end

    def to_dict(self) -> dict:
        return {"date": self.day.isoformat(), "from": self.start.strftime("%H:%M"),
                "to": self.end.strftime("%H:%M"), "condition": self.condition}


class World:
    def __init__(self, clock: Optional[Clock] = None) -> None:
        self.clock = clock or Clock()
        self.lock = threading.RLock()
        self._ids = itertools.count(1)
        self.log = EventLog()
        self._clear_state()

    def _clear_state(self) -> None:
        self.weather: list[WeatherWindow] = []
        self.traffic: list[tuple[datetime, datetime, float]] = []
        self.closures: list[dict] = []
        self.crowd: list[dict] = []
        self.travellers: dict[str, Traveller] = {}
        self.vehicle: Optional[Vehicle] = None  # the car the person drives (one per world)
        self.located: list[Event] = []  # located events (spec 9): rain, closures, jams in a circle

    def _record(self, kind: str, message: str, **data) -> None:
        self.log.add(WorldEvent(kind=kind, message=message, virtual_at=self.clock.now(),
                                real_at=datetime.now().replace(microsecond=0), data=data))

    def _next_id(self, prefix: str) -> str:
        return f"{prefix}-{next(self._ids)}"

    # -- clock -------------------------------------------------------------
    def set_clock(self, *, now: Optional[str] = None, speed: Optional[float] = None,
                  paused: Optional[bool] = None, jump_minutes: Optional[float] = None) -> None:
        with self.lock:
            if now is not None:
                self.clock.set(_dt(now))
            if jump_minutes:
                self.clock.jump(float(jump_minutes))
            if speed is not None:
                self.clock.set_speed(speed)
            if paused is True:
                self.clock.pause()
            elif paused is False:
                self.clock.resume()
            c = self.clock.to_dict()
            self._record("clock", f"clock {c['now']} at {c['speed']:g}x{' (paused)' if c['paused'] else ''}", **c)

    # -- weather -----------------------------------------------------------
    def add_weather(self, day, start, end, condition: str) -> dict:
        condition = str(condition)
        if condition not in CONDITIONS:
            raise ValueError(f"condition must be one of {', '.join(CONDITIONS)}")
        w = WeatherWindow(_date(day), _time(start), _time(end), condition)
        if w.end <= w.start:
            raise ValueError("'to' must be after 'from'")
        with self.lock:
            self.weather.append(w)
            self._record("weather", f"{condition} on {w.day} {w.start:%H:%M}-{w.end:%H:%M}", **w.to_dict())
        return w.to_dict()

    def condition_at(self, at: datetime) -> str:
        """The latest-added window covering `at` wins; otherwise the default."""
        for w in reversed(self.weather):
            if w.covers(at):
                return w.condition
        return DEFAULT_CONDITION

    def located_condition(self, lat: float, lon: float, start: datetime, end: datetime) -> Optional[str]:
        """The strongest weather of located events covering (lat, lon) at any time in [start, end), or None."""
        best, rank = None, 0
        for e in self.located:
            cond = e.condition
            if cond and e.start < end and start < e.end and e.contains(lon, lat) and WEATHER_RANK.get(cond, 0) > rank:
                best, rank = cond, WEATHER_RANK[cond]
        return best

    def hourly_weather(self, day, lat: Optional[float] = None, lon: Optional[float] = None) -> list[dict]:
        """Located events containing (lat, lon) win (strongest), then the global windows, then the default."""
        d = _date(day)
        rows = []
        with self.lock:
            for h in range(24):
                at = datetime.combine(d, time(h))
                here = self.located_condition(lat, lon, at, at + timedelta(hours=1)) if lat is not None and lon is not None else None
                cond = here or self.condition_at(at)
                row_cond = "cloudy" if cond == "fog" else cond
                mm, pop, temp, code = _WEATHER_ROWS[row_cond]
                rows.append({"at": at.isoformat(timespec="minutes"), "condition": row_cond,
                             "precipitation_mm": mm, "precipitation_probability": pop,
                             "temperature_c": temp, "weather_code": 45 if cond == "fog" else code,
                             "visibility_m": 200 if cond == "fog" else 20000,
                             "located": here is not None})
        return rows

    # -- traffic -----------------------------------------------------------
    def add_traffic(self, start, end, factor: float) -> dict:
        a, b, f = _dt(start), _dt(end), float(factor)
        if b <= a:
            raise ValueError("'to' must be after 'from'")
        if not MIN_TRAFFIC <= f <= MAX_TRAFFIC:
            raise ValueError(f"factor must be between {MIN_TRAFFIC} and {MAX_TRAFFIC}")
        with self.lock:
            self.traffic.append((a, b, f))
            self._record("traffic", f"traffic x{f:g} {a:%d %b %H:%M}-{b:%H:%M}", **_traffic_dict(a, b, f))
        return _traffic_dict(a, b, f)

    def traffic_factor(self, at: datetime) -> float:
        return max((f for a, b, f in self.traffic if a <= at < b), default=1.0)

    def traffic_windows(self) -> list[dict]:
        return [_traffic_dict(a, b, f) for a, b, f in self.traffic]

    # -- closures ----------------------------------------------------------
    def add_closure(self, poi_id: str, start, end, reason: str = "", region: str = "munnar") -> dict:
        if not str(poi_id).strip():
            raise ValueError("poi_id is required")
        a, b = _dt(start), _dt(end)
        if b <= a:
            raise ValueError("'to' must be after 'from'")
        row = {"id": self._next_id("sim-closure"), "region": region, "poi_id": str(poi_id),
               "from_ts": a.isoformat(timespec="minutes"), "to_ts": b.isoformat(timespec="minutes"),
               "reason": str(reason)[:200], "source": "sim"}
        with self.lock:
            self.closures.append(row)
            self._record("closure", f"{poi_id} closed {a:%d %b %H:%M}-{b:%H:%M}" + (f" ({reason})" if reason else ""), **row)
        return row

    # -- crowd -------------------------------------------------------------
    def add_crowd(self, poi_id: str, start, end, level: str) -> dict:
        if level not in CROWD_LEVELS:
            raise ValueError(f"level must be one of {', '.join(CROWD_LEVELS)}")
        if not str(poi_id).strip():
            raise ValueError("poi_id is required")
        a, b = _dt(start), _dt(end)
        if b <= a:
            raise ValueError("'to' must be after 'from'")
        row = {"id": self._next_id("sim-crowd"), "poi_id": str(poi_id), "from": a.isoformat(timespec="minutes"),
               "to": b.isoformat(timespec="minutes"), "level": level, "source": "sim"}
        with self.lock:
            self.crowd.append(row)
            self._record("crowd", f"{poi_id} crowd {level} {a:%d %b %H:%M}-{b:%H:%M}", **row)
        return row

    # -- traveller ---------------------------------------------------------
    def start_traveller(self, itinerary_id: str, style: str = "punctual",
                        stops: Optional[list[dict]] = None) -> dict:
        if not str(itinerary_id).strip():
            raise ValueError("itinerary_id is required")
        if stops:
            parsed = [Stop.from_dict(s) for s in stops]
        elif str(itinerary_id) in self.travellers:  # a scenario restarting a known traveller keeps the trip's stops
            parsed = list(self.travellers[str(itinerary_id)].stops)
        else:
            parsed = demo_stops(self.clock.now())
        t = Traveller(str(itinerary_id), parsed, style)
        with self.lock:
            self.travellers[t.itinerary_id] = t
            self._record("traveller", f"traveller {style} started on {itinerary_id} ({len(parsed)} stops)",
                         itinerary_id=t.itinerary_id, style=style)
        return t.to_dict()

    def position_for(self, itinerary_id: str) -> Optional[dict]:
        """The vehicle when it drives this trip; else this trip's timetable traveller; else an unassigned vehicle."""
        with self.lock:
            v = self.vehicle
            if v is not None and v.itinerary_id == itinerary_id:
                return public(v.position(self.clock.now(), self.traffic))
            t = self.travellers.get(itinerary_id)
            if t is not None:
                return t.position(self.clock.now(), self.traffic_factor)
            if v is not None and v.itinerary_id is None:
                return {**public(v.position(self.clock.now(), self.traffic)), "itinerary_id": itinerary_id}
            return None

    # -- located events (spec 9) ----------------------------------------------
    def add_event(self, kind: str, where: dict, duration_min: float, radius_m: Optional[float] = None,
                  start: Optional[str] = None, severity: Optional[int] = None, label: Optional[str] = None) -> dict:
        """A rain, closure, jam ... in a circle. `where`: {type: point|vehicle|poi|route_ahead, lat, lon, ahead_km}
        (a poi is resolved to lat/lon by the caller). The same kind over the same place and time replaces the older
        event instead of stacking."""
        if kind not in EVENT_KINDS:
            raise ValueError(f"kind must be one of {', '.join(EVENT_KINDS)}")
        if not 0 < float(duration_min) <= 24 * 60:
            raise ValueError("duration_min must be between 0 and 1440")
        kind_radius, _f, _c, _cond, kind_label = EVENT_KINDS[kind]
        with self.lock:
            lat, lon, where_type = self._resolve_where(where)
            a = _dt(start) if start else self.clock.now()
            e = Event(self._next_id("ev"), kind, lat, lon, float(radius_m or kind_radius), a,
                      a + timedelta(minutes=float(duration_min)), int(severity or 2), label or kind_label, where_type)
            if where_type == "poi" and (where or {}).get("poi_id"):
                e.params["poi_id"] = str(where["poi_id"])  # a closure there closes the place itself
            if e.radius_m <= 0 or not 1 <= e.severity <= 3:
                raise ValueError("radius_m must be above 0 and severity 1-3")
            replaced = [x for x in self.located if same_place(x, e)]
            self.located = [x for x in self.located if x not in replaced] + [e]
            self._record("event", f"{e.label} at {lat:.4f},{lon:.4f} r{e.radius_m:.0f} m {a:%H:%M}-{e.end:%H:%M}"
                         + (f" (replaced {', '.join(x.id for x in replaced)})" if replaced else ""), id=e.id, event_kind=kind)
            return {"event": e.to_dict(self.clock.now()), "replaced": [x.id for x in replaced]}

    def _resolve_where(self, where: dict) -> tuple[float, float, str]:
        kind = (where or {}).get("type", "point")
        if kind not in WHERE:
            raise ValueError(f"where.type must be one of {', '.join(WHERE)}")
        if kind in ("point", "poi"):
            try:
                return float(where["lat"]), float(where["lon"]), kind
            except (KeyError, TypeError, ValueError) as e:
                raise ValueError("where needs lat and lon") from e
        if self.vehicle is None:
            raise ValueError("there is no vehicle; set a start point first")
        p = self.vehicle.position(self.clock.now(), self.traffic)
        if kind == "vehicle":
            return p["lat"], p["lon"], kind
        ahead = float(where.get("ahead_km") or 2.0) * 1000
        lon, lat = self.vehicle.point_ahead(self.clock.now(), self.traffic, ahead)
        return lat, lon, kind

    def closure_rows(self) -> list[dict]:
        """The closures list the backend reads: manual ones, plus places closed by a located closure on them."""
        with self.lock:
            rows = list(self.closures)
            for e in self.located:
                if e.closed and e.params.get("poi_id"):
                    rows.append({"id": e.id, "region": "munnar", "poi_id": e.params["poi_id"],
                                 "from_ts": e.start.isoformat(timespec="minutes"), "to_ts": e.end.isoformat(timespec="minutes"),
                                 "reason": e.label, "source": "sim"})
            return rows

    def delete_event(self, event_id: str) -> dict:
        with self.lock:
            before = len(self.located)
            self.located = [e for e in self.located if e.id != event_id]
            if len(self.located) == before:
                raise ValueError(f"no event {event_id}")
            self._record("event", f"event {event_id} removed", id=event_id)
            return self.events_dict()

    def clear_events(self) -> dict:
        with self.lock:
            self.located = []
            self._record("event", "all events cleared")
            return self.events_dict()

    def events_dict(self) -> dict:
        with self.lock:
            now = self.clock.now()
            rows = [e.to_dict(now) for e in self.located if e.end > now]
            return {"events": rows, "active": [r["id"] for r in rows if r["active"]], "upcoming": [r["id"] for r in rows if r["upcoming"]]}

    # -- vehicle -------------------------------------------------------------
    def set_vehicle(self, lat: float, lon: float, speed_kmh: Optional[float] = None,
                    itinerary_id: Optional[str] = None) -> dict:
        """Put the parked vehicle at a point (the start chosen on the panel), creating it if needed."""
        if not (-90 <= float(lat) <= 90 and -180 <= float(lon) <= 180):
            raise ValueError("lat/lon out of range")
        with self.lock:
            v = self.vehicle
            if v is None:
                v = self.vehicle = Vehicle(lat, lon, speed_kmh if speed_kmh is not None else 50.0, itinerary_id)
                v.events = lambda: list(self.located)
            else:
                v.move_to(lat, lon)
                if speed_kmh is not None:
                    v.set_speed(speed_kmh, self.clock.now(), self.traffic)
                if itinerary_id is not None:
                    v.itinerary_id = itinerary_id
            self._record("vehicle", f"vehicle parked at {float(lat):.5f},{float(lon):.5f}", lat=float(lat), lon=float(lon))
            return self.vehicle_dict()

    def _need_vehicle(self) -> Vehicle:
        if self.vehicle is None:
            raise ValueError("there is no vehicle; set a start point first")
        return self.vehicle

    def vehicle_drive(self, itinerary_id: str, segments: list[dict]) -> dict:
        parsed = [Segment.from_dict(x) for x in segments]
        with self.lock:
            v = self._need_vehicle()
            v.drive(parsed, self.clock.now(), self.traffic, itinerary_id=str(itinerary_id))
            stops = sum(1 for x in parsed if x.kind == "drive")
            self._record("vehicle", f"vehicle driving {itinerary_id}: {stops} leg(s) at {v.speed_kmh:g} km/h",
                         itinerary_id=str(itinerary_id), legs=stops)
            return self.vehicle_dict()

    def vehicle_reroute(self, segments: list[dict]) -> dict:
        parsed = [Segment.from_dict(x) for x in segments]
        with self.lock:
            v = self._need_vehicle()
            v.reroute(parsed, self.clock.now(), self.traffic)
            self._record("vehicle", f"vehicle rerouted ({len(parsed)} segment(s))")
            return self.vehicle_dict()

    def vehicle_leave(self) -> dict:
        with self.lock:
            v = self._need_vehicle()
            v.leave(self.clock.now(), self.traffic)
            self._record("vehicle", "vehicle left the stop")
            return self.vehicle_dict()

    def vehicle_dwell(self, extra_minutes: float) -> dict:
        with self.lock:
            v = self._need_vehicle()
            v.extend(extra_minutes, self.clock.now(), self.traffic)
            self._record("vehicle", f"vehicle stays {float(extra_minutes):g} min longer")
            return self.vehicle_dict()

    def vehicle_park(self) -> dict:
        with self.lock:
            v = self._need_vehicle()
            v.park(self.clock.now(), self.traffic)
            self._record("vehicle", "vehicle parked")
            return self.vehicle_dict()

    def vehicle_speed(self, speed_kmh: float) -> dict:
        with self.lock:
            v = self._need_vehicle()
            v.set_speed(speed_kmh, self.clock.now(), self.traffic)
            self._record("vehicle", f"vehicle speed {v.speed_kmh:g} km/h")
            return self.vehicle_dict()

    def vehicle_dict(self) -> Optional[dict]:
        with self.lock:
            return self.vehicle.to_dict(self.clock.now(), self.traffic) if self.vehicle else None

    # -- whole world -------------------------------------------------------
    def reset(self) -> None:
        with self.lock:
            self._clear_state()
            self.clock = Clock(real=self.clock._real)
            self.log.clear()
            self._record("reset", "world reset")

    def state(self) -> dict:
        with self.lock:
            return {
                "clock": self.clock.to_dict(),
                "weather": [w.to_dict() for w in self.weather],
                "traffic": self.traffic_windows(),
                "closures": list(self.closures),
                "crowd": list(self.crowd),
                "travellers": [{"itinerary_id": i, "style": t.style, "position": self.position_for(i)}
                               for i, t in self.travellers.items()],
                "vehicle": self.vehicle_dict(),
                "events": self.events_dict()["events"],
                "log": [e.to_dict() for e in self.log.items()][-50:],
            }


def _traffic_dict(a: datetime, b: datetime, f: float) -> dict:
    return {"from": a.isoformat(timespec="minutes"), "to": b.isoformat(timespec="minutes"), "factor": f}


def _date(value) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except ValueError as e:
        raise ValueError(f"bad date {value!r}, expected YYYY-MM-DD") from e


def _time(value) -> time:
    if isinstance(value, time):
        return value
    s = str(value)
    if s in ("24:00", "24:00:00"):
        return time(23, 59, 59)
    try:
        return time.fromisoformat(s)
    except ValueError as e:
        raise ValueError(f"bad time {value!r}, expected HH:MM") from e


def _dt(value) -> datetime:
    if isinstance(value, datetime):
        return value.replace(tzinfo=None, microsecond=0)
    try:
        return datetime.fromisoformat(str(value)).replace(tzinfo=None, microsecond=0)
    except ValueError as e:
        raise ValueError(f"bad datetime {value!r}, expected YYYY-MM-DDTHH:MM") from e
