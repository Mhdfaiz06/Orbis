"""A simulated car the person drives (docs/webapp/8_SIM_DRIVE_PROMPT.md).

Unlike the timetable traveller (tracker.py), the vehicle starts parked at a chosen point, drives a route of segments
at a cruising speed (default 50 km/h, 20-120), is slowed by the world's traffic windows (speed / factor), waits at
each stop for its visit time, then drives on. Its position is a pure function of the simulated clock: no real-time
deltas, so 1x, 10x, 60x, pause, resume and jumps all give the same place for the same simulated time.

Distance is integrated exactly through the traffic windows (piecewise constant factors), not sampled.

A route is a list of segments:
  {"kind": "drive", "path": [[lon, lat], ...], "to_poi_id": "...", "name": "..."}
  {"kind": "dwell", "dwell_minutes": 45, "poi_id": "...", "name": "..."}
The first drive starts from where the vehicle is (its origin is put in front of the path).
Every change (drive, reroute, speed) rebases: the new route starts at the current position and time, so nothing jumps.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Callable, Optional

from .located import Event, pieces

MIN_SPEED, MAX_SPEED, DEFAULT_SPEED = 20.0, 120.0, 50.0

Window = tuple[datetime, datetime, float]  # (from, to, factor >= 1)


def metres(p: tuple[float, float], q: tuple[float, float]) -> float:
    lat = math.radians((p[1] + q[1]) / 2)
    return math.hypot((q[0] - p[0]) * 111320.0 * math.cos(lat), (q[1] - p[1]) * 110540.0)


def bearing(p: tuple[float, float], q: tuple[float, float]) -> float:
    la1, la2 = math.radians(p[1]), math.radians(q[1])
    dl = math.radians(q[0] - p[0])
    y = math.sin(dl) * math.cos(la2)
    x = math.cos(la1) * math.sin(la2) - math.sin(la1) * math.cos(la2) * math.cos(dl)
    return (math.degrees(math.atan2(y, x)) + 360) % 360


def check_speed(speed_kmh: float) -> float:
    v = float(speed_kmh)
    if not MIN_SPEED <= v <= MAX_SPEED:
        raise ValueError(f"speed_kmh must be between {MIN_SPEED:g} and {MAX_SPEED:g}")
    return v


@dataclass
class Segment:
    kind: str  # "drive" | "dwell"
    path: list = field(default_factory=list)  # [(lon, lat), ...] for drive
    dwell_minutes: float = 0.0
    poi_id: Optional[str] = None  # drive: the stop it ends at; dwell: the stop
    name: str = ""
    wait: bool = False  # dwell: stay until leave() ("At each stop: Ask me"); dwell_minutes is then the planned visit

    def __post_init__(self) -> None:
        if self.kind not in ("drive", "dwell"):
            raise ValueError("segment kind must be drive or dwell")
        if self.kind == "dwell" and self.dwell_minutes < 0:
            raise ValueError("dwell_minutes must not be negative")
        self._cum: Optional[list[float]] = None

    @classmethod
    def from_dict(cls, d: dict) -> "Segment":
        kind = str(d.get("kind", ""))
        path = [(float(x), float(y)) for x, y in (d.get("path") or [])]
        if kind == "drive" and len(path) < 1:
            raise ValueError("a drive segment needs a path")
        return cls(kind=kind, path=path, dwell_minutes=float(d.get("dwell_minutes") or 0.0),
                   poi_id=d.get("to_poi_id") or d.get("poi_id"), name=str(d.get("name") or ""), wait=bool(d.get("wait")))

    def to_dict(self) -> dict:
        if self.kind == "drive":
            return {"kind": "drive", "to_poi_id": self.poi_id, "name": self.name, "length_m": round(self.length, 1),
                    "path": [[round(x, 6), round(y, 6)] for x, y in self.path]}
        return {"kind": "dwell", "poi_id": self.poi_id, "name": self.name, "dwell_minutes": self.dwell_minutes,
                "wait": self.wait}

    @property
    def cumulative(self) -> list[float]:
        if self._cum is None:
            cum = [0.0]
            for p, q in zip(self.path, self.path[1:]):
                cum.append(cum[-1] + metres(p, q))
            self._cum = cum
        return self._cum

    @property
    def length(self) -> float:
        return self.cumulative[-1] if self.kind == "drive" else 0.0

    def at(self, d: float) -> tuple[float, float, float]:
        """(lon, lat, heading) at `d` metres along the path."""
        path, cum = self.path, self.cumulative
        if len(path) == 1:
            return path[0][0], path[0][1], 0.0
        d = min(max(d, 0.0), cum[-1])
        lo, hi = 0, len(cum) - 1
        while lo < hi - 1:  # last index with cum <= d
            mid = (lo + hi) // 2
            if cum[mid] <= d:
                lo = mid
            else:
                hi = mid
        i = lo
        while i < len(path) - 2 and cum[i + 1] - cum[i] == 0:
            i += 1
        seg = cum[i + 1] - cum[i]
        k = 0.0 if seg == 0 else (d - cum[i]) / seg
        p, q = path[i], path[i + 1]
        return p[0] + (q[0] - p[0]) * k, p[1] + (q[1] - p[1]) * k, bearing(p, q) if p != q else 0.0

    def after(self, d: float) -> "Segment":
        """The rest of this drive from `d` metres on (the current point first)."""
        lon, lat, _ = self.at(d)
        rest = [(lon, lat)] + [p for p, c in zip(self.path, self.cumulative) if c > d]
        return Segment("drive", rest, poi_id=self.poi_id, name=self.name)


def _factor(at: datetime, windows: list[Window]) -> float:
    return max((f for a, b, f in windows if a <= at < b), default=1.0)


def _breaks(after: datetime, windows: list[Window]) -> list[datetime]:
    return sorted({t for a, b, _ in windows for t in (a, b) if t > after})


def time_to_cover(start: datetime, metres_: float, speed_ms: float, windows: list[Window]) -> datetime:
    """When `metres_` are covered from `start` at `speed_ms`, divided by the traffic factor in force (exact)."""
    t, left = start, metres_
    for bp in _breaks(start, windows) + [None]:
        v = speed_ms / _factor(t, windows)
        if bp is None:
            return t + timedelta(seconds=left / v)
        span = (bp - t).total_seconds()
        if v * span >= left:
            return t + timedelta(seconds=left / v)
        left -= v * span
        t = bp
    return t  # not reached


def covered(start: datetime, end: datetime, speed_ms: float, windows: list[Window]) -> float:
    """Metres covered between `start` and `end` (exact integral of speed / factor)."""
    if end <= start:
        return 0.0
    total, t = 0.0, start
    for bp in [b for b in _breaks(start, windows) if b < end] + [end]:
        total += speed_ms / _factor(t, windows) * (bp - t).total_seconds()
        t = bp
    return total


def walk(seg: "Segment", start: datetime, speed_ms: float, windows: list[Window], events: list[Event],
         until: Optional[datetime] = None):
    """Drive `seg` from `start` through traffic windows and located events (exact, piecewise constant).

    Returns ("end", t_end) when the segment is finished (before `until`), ("at", d, factor, blocked_by) at `until`,
    or ("blocked", d, event) when a closure that never ends stops it (only without `until`)."""
    t = start
    for d0, d1, evs in pieces(seg.path, seg.cumulative, events):
        d = d0
        while d < d1 - 1e-9:
            bps = sorted({x for a, b, _ in windows for x in (a, b) if x > t} | {x for e in evs for x in (e.start, e.end) if x > t})
            nxt = bps[0] if bps else None
            closed = [e for e in evs if e.closed and e.active(t)]
            if closed:  # stopped at the circle's edge (or where it was when the closure began)
                if until is not None and (nxt is None or until < nxt):
                    return ("at", d, None, closed[0])
                if nxt is None:
                    return ("blocked", d, closed[0])
                t = nxt
                continue
            f = max([_factor(t, windows)] + [e.factor for e in evs if e.active(t) and e.factor])
            v = speed_ms / f
            need = (d1 - d) / v
            span = (nxt - t).total_seconds() if nxt else math.inf
            if until is not None:
                avail = (until - t).total_seconds()
                if avail < min(need, span):
                    return ("at", d + v * max(0.0, avail), f, None)
            if need <= span:
                t, d = t + timedelta(seconds=need), d1
            else:
                d, t = d + v * span, nxt
    return ("end", t)


class Vehicle:
    def __init__(self, lat: float, lon: float, speed_kmh: float = DEFAULT_SPEED, itinerary_id: Optional[str] = None) -> None:
        self.origin = (float(lon), float(lat))
        self.speed_kmh = check_speed(speed_kmh)
        self.itinerary_id = itinerary_id
        self.segments: list[Segment] = []
        self.t0: Optional[datetime] = None
        self.parked = True
        self.legs_before = 0  # drive legs finished before the current route (leg_index keeps counting)
        self.metres_before = 0.0  # distance driven before the current route (distance_m_along keeps growing)
        self.events: Callable[[], list[Event]] = lambda: []  # located events (the world sets this)

    # -- control -------------------------------------------------------------
    def _rebase(self, now: datetime, windows: list[Window]) -> dict:
        """Freeze the current state as a new start: origin = here, t0 = now, remaining segments only."""
        p = self.position(now, windows)
        if self.parked or self.t0 is None:
            return p
        remaining: list[Segment] = []
        i = p["_segment"]
        if i is not None:
            cur = self.segments[i]
            if cur.kind == "drive":
                remaining.append(cur.after(p["_d"]))
            else:
                remaining.append(Segment("dwell", dwell_minutes=max(0.0, p["_dwell_left_min"]), poi_id=cur.poi_id,
                                         name=cur.name, wait=cur.wait))
            remaining += self.segments[i + 1:]
        self.legs_before = p["leg_index"] if i is not None else self.legs_before
        self.metres_before = p["distance_m_along"]
        self.origin = (p["lon"], p["lat"])
        self.segments, self.t0 = remaining, now
        if not remaining:
            self.parked = True
        return p

    def drive(self, segments: list[Segment], now: datetime, windows: list[Window], itinerary_id: Optional[str] = None) -> None:
        if not segments:
            raise ValueError("a drive needs at least one segment")
        self._rebase(now, windows)
        if itinerary_id is not None:
            self.itinerary_id = itinerary_id
        if self.parked:
            self.legs_before, self.metres_before = 0, 0.0
        self.segments, self.t0, self.parked = _from(self.origin, segments), now, False

    def reroute(self, segments: list[Segment], now: datetime, windows: list[Window]) -> None:
        """Replace the remaining route from where the vehicle is now (no jump, no restart)."""
        if self.parked:
            raise ValueError("the vehicle is parked; start a drive first")
        if not segments:
            raise ValueError("a reroute needs at least one segment")
        p = self._rebase(now, windows)
        keep = []
        if p["status"] == "at_stop" and self.segments and self.segments[0].kind == "dwell":
            keep = [self.segments[0]]  # finish the visit, then the new route
        self.segments, self.t0, self.parked = _from(self.origin, keep + segments), now, False

    def leave(self, now: datetime, windows: list[Window]) -> None:
        """End the visit now and drive on from here (no jump)."""
        p = self.position(now, windows)
        if p["state"] != "dwelling":
            raise ValueError("the vehicle is not at a stop")
        self._rebase(now, windows)
        self.segments = [s for i, s in enumerate(self.segments) if not (i == 0 and s.kind == "dwell")]
        if not self.segments:
            self.parked = True

    def extend(self, extra_minutes: float, now: datetime, windows: list[Window]) -> None:
        """Stay longer at the current stop."""
        if not 0 < float(extra_minutes) <= 24 * 60:
            raise ValueError("extra_minutes must be between 0 and 1440")
        if self.position(now, windows)["state"] != "dwelling":
            raise ValueError("the vehicle is not at a stop")
        self._rebase(now, windows)
        self.segments[0].dwell_minutes += float(extra_minutes)

    def park(self, now: datetime, windows: list[Window]) -> None:
        p = self.position(now, windows)
        self.origin = (p["lon"], p["lat"])
        self.segments, self.t0, self.parked = [], None, True

    def move_to(self, lat: float, lon: float) -> None:
        if not self.parked:
            raise ValueError("the vehicle is driving; park it before moving it")
        self.origin = (float(lon), float(lat))

    def set_speed(self, speed_kmh: float, now: datetime, windows: list[Window]) -> None:
        v = check_speed(speed_kmh)
        self._rebase(now, windows)
        self.speed_kmh = v

    # -- reading -------------------------------------------------------------
    def position(self, now: datetime, windows: Optional[list[Window]] = None) -> dict:
        windows = windows or []
        base = {"itinerary_id": self.itinerary_id, "at": now.isoformat(timespec="seconds"), "simulated": True,
                "vehicle": True, "cruise_kmh": self.speed_kmh, "minutes_behind": 0}
        lon, lat = self.origin
        if self.parked or self.t0 is None or now < self.t0:
            return {**base, "lat": round(lat, 6), "lon": round(lon, 6), "heading": None, "speed_kmh": 0.0,
                    "state": "parked", "status": "not_started", "poi_id": None, "next_poi_id": self._next_poi(0),
                    "leg_index": self.legs_before, "progress": 0.0, "distance_m_along": round(self.metres_before, 1),
                    "eta_next": None, "_segment": None, "_d": 0.0, "_dwell_left_min": 0.0}
        v = self.speed_kmh / 3.6
        t, along, legs = self.t0, self.metres_before, self.legs_before
        prev_point = self.origin
        last_poi: Optional[str] = None
        events = self.events()
        for i, seg in enumerate(self.segments):
            if seg.kind == "drive":
                res = walk(seg, t, v, windows, events, until=now)
                if res[0] == "at":
                    _, d, f, blocked = res
                    x, y, heading = seg.at(d)
                    full = walk(seg, t, v, windows, events)
                    eta = full[1].isoformat(timespec="seconds") if full[0] == "end" else None
                    return {**base, "lat": round(y, 6), "lon": round(x, 6), "heading": round(heading, 1),
                            "speed_kmh": 0.0 if blocked else round(self.speed_kmh / f, 1), "state": "driving",
                            "status": "travelling", "poi_id": None, "next_poi_id": seg.poi_id,
                            "next_name": seg.name or seg.poi_id, "leg_index": legs,
                            "progress": round(d / seg.length, 4) if seg.length else 1.0,
                            "distance_m_along": round(along + d, 1), "distance_m_leg": round(d, 1),
                            "remaining_m_leg": round(seg.length - d, 1), "eta_next": eta,
                            "blocked": {"event_id": blocked.id, "kind": blocked.kind, "label": blocked.label} if blocked else None,
                            "_segment": i, "_d": d, "_dwell_left_min": 0.0}
                end = res[1]
                t, along, legs = end, along + seg.length, legs + 1
                prev_point = seg.path[-1] if seg.path else prev_point
                last_poi = seg.poi_id
            else:
                end = t + timedelta(minutes=seg.dwell_minutes)
                if now < end or seg.wait:  # a waiting dwell lasts until leave()
                    x, y = prev_point
                    left = (end - now).total_seconds() / 60
                    return {**base, "lat": round(y, 6), "lon": round(x, 6), "heading": None, "speed_kmh": 0.0,
                            "state": "dwelling", "status": "at_stop", "poi_id": seg.poi_id or last_poi,
                            "next_poi_id": self._next_poi(i + 1), "next_name": self._next_name(i + 1),
                            "leg_index": legs, "progress": 1.0,
                            "distance_m_along": round(along, 1), "eta_next": None,
                            "leave_at": end.isoformat(timespec="seconds"), "leaves_at": end.isoformat(timespec="seconds"),
                            "dwell_left_min": round(max(0.0, left), 2), "waits_for_next": seg.wait,
                            "_segment": i, "_d": 0.0, "_dwell_left_min": max(0.0, left)}
                t = end
        x, y = prev_point
        return {**base, "lat": round(y, 6), "lon": round(x, 6), "heading": None, "speed_kmh": 0.0,
                "state": "finished", "status": "finished", "poi_id": last_poi, "next_poi_id": None, "leg_index": legs,
                "progress": 1.0, "distance_m_along": round(along, 1), "eta_next": None, "_segment": None, "_d": 0.0,
                "_dwell_left_min": 0.0}

    def point_ahead(self, now: datetime, windows: list[Window], metres_ahead: float) -> tuple[float, float]:
        """(lon, lat) `metres_ahead` along the remaining route (the end of the route if it is shorter)."""
        p = self.position(now, windows)
        i, d = p["_segment"], p["_d"]
        if self.parked or i is None:
            return self.origin
        left = metres_ahead
        for seg in self.segments[i:]:
            if seg.kind != "drive":
                continue
            room = seg.length - d
            if left <= room:
                x, y, _ = seg.at(d + left)
                return x, y
            left -= room
            d = 0.0
        last = next((s.path[-1] for s in reversed(self.segments) if s.kind == "drive" and s.path), self.origin)
        return last

    def _next_poi(self, start: int) -> Optional[str]:
        return next((s.poi_id for s in self.segments[start:] if s.kind == "drive"), None)

    def _next_name(self, start: int) -> Optional[str]:
        return next((s.name or s.poi_id for s in self.segments[start:] if s.kind == "drive"), None)

    def to_dict(self, now: datetime, windows: Optional[list[Window]] = None) -> dict:
        p = public(self.position(now, windows))
        return {"position": p, "speed_kmh": self.speed_kmh, "itinerary_id": self.itinerary_id,
                "state": p["state"], "origin": {"lat": self.origin[1], "lon": self.origin[0]},
                "route": [s.to_dict() for s in self.segments], "t0": self.t0.isoformat(timespec="seconds") if self.t0 else None}


def _from(origin: tuple[float, float], segments: list[Segment]) -> list[Segment]:
    """The first drive starts where the vehicle is: its origin goes in front of the path (unless already there)."""
    out = list(segments)
    for i, seg in enumerate(out):
        if seg.kind == "drive":
            if not seg.path or metres(seg.path[0], origin) > 0.5:
                out[i] = Segment("drive", [origin] + list(seg.path), poi_id=seg.poi_id, name=seg.name)
            break
    return out


def public(position: dict) -> dict:
    """The position without the internal bookkeeping keys."""
    return {k: v for k, v in position.items() if not k.startswith("_")}
