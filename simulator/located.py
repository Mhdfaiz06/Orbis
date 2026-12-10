"""Located events (docs/webapp/9_SIM_FIXES_PROMPT.md): rain, closures, jams... in a circle, for a time.

An event is {id, kind, label, lat, lon, radius_m, start, end, severity 1-3, params}. Weather kinds change the
weather inside their circle (strongest wins) and slow the vehicle there; traffic kinds slow it; closure kinds stop it
at the circle's edge until the event ends or a reroute leaves the circle. The old global weather and traffic windows
still work (no location = everywhere).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

# kind: (default radius m, slow factor or None, closed, condition for weather rows, label)
KINDS = {
    "rain": (8000, 1.15, False, "rain", "Rain"),
    "heavy_rain": (8000, 1.4, False, "heavy_rain", "Heavy rain"),
    "thunderstorm": (8000, 1.5, False, "storm", "Thunderstorm"),
    "fog": (5000, 1.3, False, "fog", "Fog"),
    "flood": (2000, None, True, "heavy_rain", "Flood"),
    "landslide": (1000, None, True, None, "Landslide"),
    "road_closed": (500, None, True, None, "Road closed"),
    "traffic_jam": (1500, 2.5, False, None, "Traffic jam"),
    "accident": (1000, 3.0, False, None, "Accident"),
    "crowd": (1000, 1.2, False, None, "Crowd"),
}
WEATHER_RANK = {"rain": 1, "fog": 1, "heavy_rain": 2, "storm": 3}
WHERE = ("point", "vehicle", "poi", "route_ahead")


def metres(p: tuple[float, float], q: tuple[float, float]) -> float:
    """Metres between two (lon, lat) points."""
    lat = math.radians((p[1] + q[1]) / 2)
    return math.hypot((q[0] - p[0]) * 111320.0 * math.cos(lat), (q[1] - p[1]) * 110540.0)


@dataclass
class Event:
    id: str
    kind: str
    lat: float
    lon: float
    radius_m: float
    start: datetime
    end: datetime
    severity: int = 2
    label: str = ""
    where: str = "point"
    params: dict = field(default_factory=dict)

    @property
    def factor(self) -> Optional[float]:
        return self.params.get("factor", KINDS[self.kind][1])

    @property
    def closed(self) -> bool:
        return bool(self.params.get("closed", KINDS[self.kind][2]))

    @property
    def condition(self) -> Optional[str]:
        return KINDS[self.kind][3]

    def contains(self, lon: float, lat: float) -> bool:
        return metres((self.lon, self.lat), (lon, lat)) <= self.radius_m

    def active(self, at: datetime) -> bool:
        return self.start <= at < self.end

    def to_dict(self, now: Optional[datetime] = None) -> dict:
        d = {"id": self.id, "kind": self.kind, "label": self.label, "lat": round(self.lat, 6), "lon": round(self.lon, 6),
             "radius_m": self.radius_m, "start": self.start.isoformat(timespec="seconds"),
             "end": self.end.isoformat(timespec="seconds"), "severity": self.severity, "where": self.where,
             "factor": self.factor, "closed": self.closed, "condition": self.condition}
        if now is not None:
            d["active"] = self.active(now)
            d["upcoming"] = now < self.start
        return d


def same_place(a: Event, b: Event) -> bool:
    """Two events of one kind that overlap in place and time: the newer replaces the older (no stacking)."""
    near = metres((a.lon, a.lat), (b.lon, b.lat)) <= max(a.radius_m, b.radius_m) / 2
    return a.kind == b.kind and near and a.start < b.end and b.start < a.end


def crossings(p: tuple[float, float], q: tuple[float, float], e: Event) -> list[float]:
    """Fractions 0..1 along p->q where the segment crosses the event's circle (local metre plane)."""
    lat0 = math.radians(e.lat)
    kx, ky = 111320.0 * math.cos(lat0), 110540.0
    px, py = (p[0] - e.lon) * kx, (p[1] - e.lat) * ky
    dx, dy = (q[0] - p[0]) * kx, (q[1] - p[1]) * ky
    a = dx * dx + dy * dy
    if a == 0:
        return []
    b = 2 * (px * dx + py * dy)
    c = px * px + py * py - e.radius_m ** 2
    disc = b * b - 4 * a * c
    if disc <= 0:
        return []
    r = math.sqrt(disc)
    return [t for t in ((-b - r) / (2 * a), (-b + r) / (2 * a)) if 0 < t < 1]


def pieces(path: list, cum: list[float], events: list[Event]) -> list[tuple[float, float, list[Event]]]:
    """Split a path into pieces (d0, d1, events whose circle contains the piece)."""
    if not events or len(path) < 2:
        return [(0.0, cum[-1] if cum else 0.0, [])]
    cuts = {0.0, cum[-1]}
    for i, (p, q) in enumerate(zip(path, path[1:])):
        seg = cum[i + 1] - cum[i]
        for e in events:
            for t in crossings(p, q, e):
                cuts.add(cum[i] + seg * t)
    marks = sorted(cuts)
    out = []
    for d0, d1 in zip(marks, marks[1:]):
        if d1 - d0 < 1e-6:
            continue
        mid = _point_at(path, cum, (d0 + d1) / 2)
        out.append((d0, d1, [e for e in events if e.contains(*mid)]))
    return out or [(0.0, cum[-1], [])]


def _point_at(path: list, cum: list[float], d: float) -> tuple[float, float]:
    for i in range(len(path) - 1):
        if cum[i + 1] >= d:
            seg = cum[i + 1] - cum[i]
            k = 0.0 if seg == 0 else (d - cum[i]) / seg
            return path[i][0] + (path[i + 1][0] - path[i][0]) * k, path[i][1] + (path[i + 1][1] - path[i][1]) * k
    return path[-1]
