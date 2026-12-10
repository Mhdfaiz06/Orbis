"""Simulated traveller moving along an itinerary.

Styles:
  punctual     keeps to the plan (never ahead of it)
  lingerer     stays 50% longer at every stop
  slow_driver  drives 50% slower between stops

Traffic windows from the world slow every leg further (factor >= 1).

A stop may carry `path`, the road geometry of the leg that ends at it ([[lon, lat], ...] from the plan). Between stops
the traveller then moves along that road at constant speed (distance along the line, not a straight cut), and the
position has the heading of the road under it, the speed, the leg index and the progress (spec 5).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Callable, Optional

STYLES = {
    "punctual": {"dwell": 1.0, "travel": 1.0},
    "lingerer": {"dwell": 1.5, "travel": 1.0},
    "slow_driver": {"dwell": 1.0, "travel": 1.5},
}


@dataclass(frozen=True)
class Stop:
    poi_id: str
    lat: float
    lon: float
    arrival: datetime
    departure: datetime
    name: str = ""
    path: tuple = field(default=(), compare=False)  # ((lon, lat), ...) of the leg ending here

    @classmethod
    def from_dict(cls, d: dict) -> "Stop":
        arrival = _dt(d["arrival"])
        departure = _dt(d["departure"])
        if departure < arrival:
            raise ValueError(f"stop {d['poi_id']}: departure is before arrival")
        return cls(
            poi_id=str(d["poi_id"]),
            lat=float(d["lat"]),
            lon=float(d["lon"]),
            arrival=arrival,
            departure=departure,
            name=str(d.get("name", "")),
            path=tuple((float(x), float(y)) for x, y in (d.get("path") or [])),
        )

    def to_dict(self) -> dict:
        return {
            "poi_id": self.poi_id,
            "name": self.name,
            "lat": self.lat,
            "lon": self.lon,
            "arrival": self.arrival.isoformat(timespec="minutes"),
            "departure": self.departure.isoformat(timespec="minutes"),
        }


@dataclass(frozen=True)
class _Leg:
    """Actual (simulated) times at one stop."""

    stop: Stop
    arrive: datetime
    leave: datetime


TrafficFactor = Callable[[datetime], float]


class Traveller:
    def __init__(self, itinerary_id: str, stops: list[Stop], style: str = "punctual") -> None:
        if style not in STYLES:
            raise ValueError(f"unknown traveller style: {style}")
        if not stops:
            raise ValueError("a traveller needs at least one stop")
        stops = sorted(stops, key=lambda s: s.arrival)
        self.itinerary_id = itinerary_id
        self.stops = stops
        self.style = style

    # -- timeline ----------------------------------------------------------
    def timeline(self, traffic_factor: Optional[TrafficFactor] = None) -> list[_Leg]:
        factor = traffic_factor or (lambda _at: 1.0)
        knobs = STYLES[self.style]
        legs: list[_Leg] = []
        arrive = self.stops[0].arrival
        for i, stop in enumerate(self.stops):
            if i > 0:
                prev_plan = self.stops[i - 1]
                planned_travel = stop.arrival - prev_plan.departure
                start = legs[-1].leave
                travel = planned_travel * knobs["travel"] * max(1.0, factor(start))
                arrive = max(start + travel, stop.arrival)
            dwell = (stop.departure - stop.arrival) * knobs["dwell"]
            legs.append(_Leg(stop=stop, arrive=arrive, leave=arrive + dwell))
        return legs

    def position(self, now: datetime, traffic_factor: Optional[TrafficFactor] = None) -> dict:
        legs = self.timeline(traffic_factor)
        base = {"itinerary_id": self.itinerary_id, "at": now.isoformat(timespec="seconds"),
                "style": self.style, "simulated": True}

        first = legs[0]
        if now < first.arrive:
            return {**base, **_point(first.stop), "status": "not_started", "poi_id": None,
                    "next_poi_id": first.stop.poi_id, "minutes_behind": 0, **_still(-1)}

        for i, leg in enumerate(legs):
            if leg.arrive <= now < leg.leave:
                nxt = legs[i + 1].stop.poi_id if i + 1 < len(legs) else None
                return {**base, **_point(leg.stop), "status": "at_stop", "poi_id": leg.stop.poi_id,
                        "next_poi_id": nxt, "minutes_behind": _behind(leg.arrive, leg.stop.arrival), **_still(i)}
            if i + 1 < len(legs) and leg.leave <= now < legs[i + 1].arrive:
                nxt = legs[i + 1]
                span = (nxt.arrive - leg.leave).total_seconds() or 1.0
                f = (now - leg.leave).total_seconds() / span
                line = _leg_line(leg.stop, nxt.stop)
                lon, lat, heading, length_m = along(line, f)
                # How late we will be at the next stop, as known now.
                return {**base, "lat": round(lat, 6), "lon": round(lon, 6), "status": "travelling",
                        "poi_id": None, "next_poi_id": nxt.stop.poi_id,
                        "eta_next": nxt.arrive.isoformat(timespec="seconds"),
                        "minutes_behind": _behind(nxt.arrive, nxt.stop.arrival),
                        "heading": round(heading, 1), "speed_kmh": round(length_m / 1000 / (span / 3600), 1),
                        "leg_index": i, "progress": round(f, 4), "on_road": bool(nxt.stop.path)}

        last = legs[-1]
        return {**base, **_point(last.stop), "status": "finished", "poi_id": last.stop.poi_id,
                "next_poi_id": None, "minutes_behind": _behind(last.leave, last.stop.departure), **_still(len(legs) - 1)}

    def to_dict(self) -> dict:
        return {"itinerary_id": self.itinerary_id, "style": self.style,
                "stops": [s.to_dict() for s in self.stops]}


def _point(stop: Stop) -> dict:
    return {"lat": stop.lat, "lon": stop.lon}


def _still(leg_index: int) -> dict:
    """Not moving: no heading, speed 0. `leg_index` is the last leg finished (-1 before the first)."""
    return {"heading": None, "speed_kmh": 0.0, "leg_index": leg_index, "progress": 0.0 if leg_index < 0 else 1.0}


def _leg_line(a: Stop, b: Stop) -> list[tuple[float, float]]:
    """The road from stop a to stop b: b's path, pinned to both stops; a straight line without one."""
    line = [(a.lon, a.lat), *b.path, (b.lon, b.lat)] if b.path else [(a.lon, a.lat), (b.lon, b.lat)]
    out: list[tuple[float, float]] = []
    for p in line:
        if not out or out[-1] != p:
            out.append(p)
    return out if len(out) > 1 else [out[0], out[0]]


def _metres(p: tuple[float, float], q: tuple[float, float]) -> float:
    lat = math.radians((p[1] + q[1]) / 2)
    return math.hypot((q[0] - p[0]) * 111320.0 * math.cos(lat), (q[1] - p[1]) * 110540.0)


def bearing(p: tuple[float, float], q: tuple[float, float]) -> float:
    la1, la2 = math.radians(p[1]), math.radians(q[1])
    dl = math.radians(q[0] - p[0])
    y = math.sin(dl) * math.cos(la2)
    x = math.cos(la1) * math.sin(la2) - math.sin(la1) * math.cos(la2) * math.cos(dl)
    return (math.degrees(math.atan2(y, x)) + 360) % 360


def along(line: list[tuple[float, float]], f: float) -> tuple[float, float, float, float]:
    """(lon, lat, heading, total metres) at fraction `f` (0..1) of the line's length."""
    f = min(1.0, max(0.0, f))
    seg = [_metres(p, q) for p, q in zip(line, line[1:])]
    total = sum(seg)
    target = total * f
    walked = 0.0
    for (p, q), d in zip(zip(line, line[1:]), seg):
        if d > 0 and walked + d >= target:
            k = (target - walked) / d
            return p[0] + (q[0] - p[0]) * k, p[1] + (q[1] - p[1]) * k, bearing(p, q), total
        walked += d
    p, q = line[-2], line[-1]
    return q[0], q[1], bearing(p, q) if p != q else 0.0, total


def _behind(actual: datetime, planned: datetime) -> int:
    return max(0, round((actual - planned).total_seconds() / 60))


def _dt(value) -> datetime:
    if isinstance(value, datetime):
        return value.replace(tzinfo=None, microsecond=0)
    return datetime.fromisoformat(str(value)).replace(tzinfo=None, microsecond=0)


def demo_stops(day: datetime) -> list[Stop]:
    """A small Munnar day used when no itinerary is supplied (panel 'Start' button)."""
    d = day.replace(hour=0, minute=0, second=0, microsecond=0)
    t = lambda h, m=0: d + timedelta(hours=h, minutes=m)  # noqa: E731
    return [
        Stop("tea_museum", 10.0889, 77.0595, t(9), t(10), "Tea Museum"),
        Stop("mattupetty_dam", 10.1056, 77.1240, t(10, 40), t(11, 40), "Mattupetty Dam"),
        Stop("echo_point", 10.1160, 77.1466, t(12), t(12, 45), "Echo Point"),
        Stop("top_station", 10.1243, 77.2402, t(14), t(15, 30), "Top Station"),
    ]
