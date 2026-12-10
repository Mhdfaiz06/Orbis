from __future__ import annotations

import argparse
import hashlib
import json
import logging
import math
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

import requests

from ..config import REPO_ROOT
from ..scheduling.models import TravelInfo, TravelMode
from ..navigation.instructions import step_out
from ..scheduling.travel import TravelMatrix, estimate_travel_time, haversine_distance

logger = logging.getLogger(__name__)

ROUTING_MODES = ("osrm", "haversine")

OSRM_URL = os.getenv("OSRM_URL", "https://router.project-osrm.org").rstrip("/")
OSRM_PROFILE = os.getenv("OSRM_PROFILE", "driving")
ROUTING_TIMEOUT_S = float(os.getenv("ROUTING_TIMEOUT_S", "10"))
ROUTING_RETRIES = int(os.getenv("ROUTING_RETRIES", "1"))
OSRM_MAX_COORDS = int(os.getenv("OSRM_MAX_COORDS", "100"))
OSRM_WARM_SLEEP_S = float(os.getenv("OSRM_WARM_SLEEP_S", "1.5"))
HAVERSINE_ROAD_FACTOR = float(os.getenv("HAVERSINE_ROAD_FACTOR", "1.4"))
ROUTE_CACHE_DIR = Path(os.getenv("ROUTE_CACHE_DIR", str(REPO_ROOT / ".route_cache")))
ROUTE_SIMPLIFY_M = float(os.getenv("ROUTE_SIMPLIFY_M", "10"))

START_ID = "__start__"

SOURCES = ("osrm", "cache", "haversine", "haversine_fallback")


class RoutingError(RuntimeError):
    """OSRM failed after the retry (only raised internally; callers get a fallback)."""


@dataclass(frozen=True)
class Point:
    id: str
    lat: float
    lon: float

    @property
    def coord(self) -> str:
        return f"{self.lon:.6f},{self.lat:.6f}"


@dataclass
class MatrixResult:
    matrix: TravelMatrix
    source: str
    warning: Optional[str] = None
    requests: int = 0


@dataclass
class DayRoute:
    geometry: dict
    legs: list[dict]
    source: str
    warning: Optional[str] = None


@dataclass
class Router:
    mode: str = "osrm"
    url: str = OSRM_URL
    profile: str = OSRM_PROFILE
    cache_dir: Optional[Path] = None
    timeout: float = ROUTING_TIMEOUT_S
    retries: int = ROUTING_RETRIES
    max_coords: int = OSRM_MAX_COORDS
    road_factor: float = HAVERSINE_ROAD_FACTOR
    http_get: Optional[Callable] = None
    sleep: Callable[[float], None] = time.sleep
    _pairs: Optional[dict] = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if self.cache_dir is None:
            self.cache_dir = ROUTE_CACHE_DIR

        if self.mode not in ROUTING_MODES:
            raise ValueError(f"Unknown ROUTING_MODE '{self.mode}'. Expected one of: {', '.join(ROUTING_MODES)}.")

    # http + cache

    def _cache_path(self, service: str, coords: str, query: str) -> Path:
        key = hashlib.sha256(f"{self.url}|{service}|{self.profile}|{coords}|{query}".encode()).hexdigest()[:32]
        return self.cache_dir / f"{service}_{key}.json"

    def _get(self, service: str, coords: str, query: str) -> tuple[dict, bool]:
        """(OSRM JSON, from_cache). Raises RoutingError after the retries."""

        path = self._cache_path(service, coords, query)

        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))["response"], True

        url = f"{self.url}/{service}/v1/{self.profile}/{coords}?{query}"
        last: Optional[Exception] = None

        for attempt in range(1, self.retries + 2):
            try:
                get = self.http_get or requests.get
                resp = get(url, timeout=self.timeout, headers={"User-Agent": "Orbis-capstone/0.1"})
                resp.raise_for_status()
                body = resp.json()

                if body.get("code") != "Ok":
                    raise RoutingError(f"OSRM {service} answered {body.get('code')}: {body.get('message')}")

                self.cache_dir.mkdir(parents=True, exist_ok=True)
                path.write_text(
                    json.dumps({"service": service, "coords": coords, "query": query, "response": body}),
                    encoding="utf-8",
                )
                self._pairs = None
                return body, False
            except (requests.RequestException, ValueError, RoutingError) as e:
                last = e
                logger.warning("OSRM %s attempt %d failed: %s", service, attempt, e)

                if attempt <= self.retries:
                    self.sleep(1.0)

        raise RoutingError(f"OSRM {service} failed after {self.retries + 1} attempt(s): {last}")

    def _pair_index(self) -> dict:
        """(from 'lon,lat', to 'lon,lat') -> (seconds, metres) from every cached /table response."""

        if self._pairs is not None:
            return self._pairs

        pairs: dict = {}

        for path in sorted(self.cache_dir.glob("table_*.json")) if self.cache_dir.exists() else []:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                logger.warning("Ignoring unreadable route cache file %s.", path)
                continue

            _index_table(pairs, data["coords"], data["query"], data["response"])

        self._pairs = pairs
        return pairs

    # matrix

    def matrix(self, points: list[Point], travel_mode: TravelMode = TravelMode.DRIVING) -> MatrixResult:
        if self.mode == "haversine":
            return MatrixResult(self._haversine(points, travel_mode), "haversine")

        coords = sorted({p.coord for p in points})
        pairs = self._pair_index()
        missing = [c for c in coords if any((c, d) not in pairs for d in coords if d != c)]

        if not missing:
            return MatrixResult(_from_pairs(points, pairs), "cache")

        try:
            count = self._fetch_tables(coords)
            matrix = _from_pairs(points, self._pair_index())
        except (RoutingError, KeyError) as e:
            warning = f"Road routing unavailable ({e}); travel times are straight-line x{self.road_factor}."
            logger.warning(warning)
            return MatrixResult(self._haversine(points, travel_mode), "haversine_fallback", warning)

        return MatrixResult(matrix, "osrm" if count else "cache", requests=count)

    def extend_matrix(
        self,
        matrix: TravelMatrix,
        new_points: list[Point],
        *,
        known: list[Point],
        travel_mode: TravelMode = TravelMode.DRIVING,
    ) -> MatrixResult:
        """A copy of `matrix` with every pair between `new_points` and `known + new_points` added.

        `known` are the points the matrix already covers (their coordinates are not in the matrix).
        At most one /table call for a handful of new points (none if the pairs are cached); if OSRM
        fails the new pairs are straight-line estimates and the result carries a warning.
        """

        known_ids = {p.id for p in known}
        fresh = [p for p in new_points if p.id not in known_ids]
        merged = dict(matrix)

        if not fresh:
            return MatrixResult(merged, "cache")

        everyone = list(known) + fresh

        def add(sub: TravelMatrix) -> None:
            fresh_ids = {p.id for p in fresh}

            for (a, b), info in sub.items():
                if a in fresh_ids or b in fresh_ids:
                    merged[(a, b)] = info

        if self.mode == "haversine":
            add(self._haversine(everyone, travel_mode))
            return MatrixResult(merged, "haversine")

        coords = sorted({p.coord for p in everyone})
        fresh_coords = {p.coord for p in fresh}
        pairs = self._pair_index()
        missing = [
            (a, b) for a in coords for b in coords
            if a != b and (a in fresh_coords or b in fresh_coords) and (a, b) not in pairs
        ]

        if not missing:
            add(_from_pairs(everyone, pairs))
            return MatrixResult(merged, "cache")

        try:
            count = self._fetch_tables(coords)
            add(_from_pairs(everyone, self._pair_index()))
        except (RoutingError, KeyError) as e:
            warning = f"Road routing unavailable for new places ({e}); their travel times are straight-line x{self.road_factor}."
            logger.warning(warning)
            add(self._haversine(everyone, travel_mode))
            return MatrixResult(merged, "haversine_fallback", warning)

        return MatrixResult(merged, "osrm" if count else "cache", requests=count)

    def _fetch_tables(self, coords: list[str], pause: float = 0.0) -> int:
        """Fetch /table blocks covering every pair of coords; returns the number of network calls."""

        half = max(1, self.max_coords // 2)
        groups = [coords[i : i + half] for i in range(0, len(coords), half)] if len(coords) > self.max_coords else [coords]
        calls = 0

        for a in groups:
            for b in groups:
                block = a if a is b else a + b
                query = "annotations=duration,distance"

                if a is not b:
                    query += "&sources=" + ";".join(map(str, range(len(a))))
                    query += "&destinations=" + ";".join(map(str, range(len(a), len(block))))

                _, cached = self._get("table", ";".join(block), query)

                if not cached:
                    calls += 1

                    if pause:
                        self.sleep(pause)

        return calls

    def _haversine(self, points: list[Point], travel_mode: TravelMode) -> TravelMatrix:
        matrix: TravelMatrix = {}

        for a in points:
            for b in points:
                km = 0.0 if a.id == b.id else haversine_distance(a.lat, a.lon, b.lat, b.lon) * self.road_factor
                matrix[(a.id, b.id)] = TravelInfo(
                    from_poi_id=a.id,
                    to_poi_id=b.id,
                    distance_km=km,
                    travel_time_minutes=estimate_travel_time(km, travel_mode),
                    travel_mode=travel_mode,
                    is_estimated=True,
                )

        return matrix

    # day route

    def _cached(self, service: str, coords: str, query: str) -> Optional[dict]:
        path = self._cache_path(service, coords, query)
        return json.loads(path.read_text(encoding="utf-8"))["response"] if path.exists() else None

    def day_route(self, stops: list[Point], matrix: TravelMatrix, matrix_source: str,
                  names: Optional[dict[str, str]] = None) -> DayRoute:
        """Geometry for the ordered stops; leg minutes/km always come from the matrix. With OSRM each leg also gets
        its own road `geometry` and turn-by-turn `steps` (instruction text from navigation.instructions); `names`
        (poi_id -> name) words the arrival steps."""

        legs = [
            {
                "from_poi_id": a.id,
                "to_poi_id": b.id,
                "minutes": matrix[(a.id, b.id)].travel_time_minutes,
                "km": round(matrix[(a.id, b.id)].distance_km, 2),
                "base_minutes": matrix[(a.id, b.id)].travel_time_minutes,
                "traffic_factor": 1.0,
                "traffic_samples": None,
            }
            for a, b in zip(stops, stops[1:])
        ]
        straight = {"type": "LineString", "coordinates": [[p.lon, p.lat] for p in stops]}

        if len(stops) < 2 or self.mode == "haversine" or matrix_source == "haversine_fallback":
            return DayRoute(straight, legs, matrix_source)

        coords = ";".join(p.coord for p in stops)
        try:
            body, cached = self._get("route", coords, STEPS_QUERY)
        except RoutingError as e:
            # A route cached before steps were asked for still draws the road (no turn-by-turn for it).
            old = self._cached("route", coords, NO_STEPS_QUERY)
            if old is None:
                warning = f"Road geometry unavailable ({e}); the map shows straight lines between stops."
                logger.warning(warning)
                return DayRoute(straight, legs, "straight_line", warning)
            body, cached = old, True

        route = body["routes"][0]
        geometry = {"type": "LineString", "coordinates": simplify(route["geometry"]["coordinates"], ROUTE_SIMPLIFY_M)}
        for leg, osrm_leg, stop in zip(legs, route.get("legs") or [], stops[1:]):
            steps = osrm_leg.get("steps") or []
            if steps:
                destination = (names or {}).get(stop.id)
                leg["steps"] = [step_out(st, destination, lambda c: simplify(c, ROUTE_SIMPLIFY_M / 2)) for st in steps]
                leg["geometry"] = {"type": "LineString", "coordinates": _join(st["geometry"]["coordinates"] for st in leg["steps"])}
        return DayRoute(geometry, legs, "cache" if cached else "osrm")

    def leg_route(self, a: Point, b: Point, destination: Optional[str] = None, avoid: Optional[list[dict]] = None) -> dict:
        """One leg from `a` (the traveller) to `b` with steps, for navigation and rerouting. Straight line with a
        depart and an arrive step when OSRM is off or fails (`source` says which). `avoid`: circles {lat, lon,
        radius_m} (closures, spec 9): OSRM alternatives are asked for and the first route that stays out of every
        circle is taken; when none does, the best one comes back with `no_alternative: true`."""

        coords = f"{a.coord};{b.coord}"
        if self.mode != "haversine":
            try:
                body, cached = self._get("route", coords, STEPS_QUERY + ("&alternatives=3" if avoid else ""))
                routes = body["routes"]
                clear = [r for r in routes if not any(_enters(r["geometry"]["coordinates"], c) for c in (avoid or []))]
                route = clear[0] if clear else routes[0]
                blocked = bool(avoid) and not clear
                steps = [step_out(st, destination, lambda c: simplify(c, ROUTE_SIMPLIFY_M / 2))
                         for st in (route.get("legs") or [{}])[0].get("steps") or []]
                return {
                    "geometry": {"type": "LineString", "coordinates": simplify(route["geometry"]["coordinates"], ROUTE_SIMPLIFY_M / 2)},
                    "distance_m": round(float(route.get("distance") or 0.0), 1),
                    "duration_s": round(float(route.get("duration") or 0.0), 1),
                    "steps": steps,
                    "source": "cache" if cached else "osrm",
                    "warning": "No road around the closure was found; this route goes through it." if blocked else None,
                    "no_alternative": blocked,
                }
            except RoutingError as e:
                warning = f"Road route unavailable ({e}); showing a straight line."
                logger.warning(warning)
                return {**straight_leg(a, b, destination, self.road_factor), "source": "straight_line", "warning": warning}
        return {**straight_leg(a, b, destination, self.road_factor), "source": "haversine", "warning": None}

    # warm

    def warm(self, points: list[Point]) -> int:
        coords = sorted({p.coord for p in points})
        return self._fetch_tables(coords, pause=OSRM_WARM_SLEEP_S)


STEPS_QUERY = "overview=full&geometries=geojson&steps=true"
NO_STEPS_QUERY = "overview=full&geometries=geojson&steps=false"


def _enters(coords: list, circle: dict) -> bool:
    """True when the line passes within the circle (checked at its points and segment midpoints)."""
    lat0, lon0, r = float(circle["lat"]), float(circle["lon"]), float(circle["radius_m"])
    pts = [(c[0], c[1]) for c in coords]
    probes = pts + [((p[0] + q[0]) / 2, (p[1] + q[1]) / 2) for p, q in zip(pts, pts[1:])]
    k = 111320.0 * math.cos(math.radians(lat0))
    return any(math.hypot((x - lon0) * k, (y - lat0) * 110540.0) <= r for x, y in probes)


def _join(parts) -> list:
    """Concatenate step geometries into one line without repeating the shared points."""
    out: list = []
    for coords in parts:
        for c in coords:
            if not out or out[-1] != c:
                out.append(c)
    return out


def _bearing(a: Point, b: Point) -> float:
    la1, la2 = math.radians(a.lat), math.radians(b.lat)
    dl = math.radians(b.lon - a.lon)
    y = math.sin(dl) * math.cos(la2)
    x = math.cos(la1) * math.sin(la2) - math.sin(la1) * math.cos(la2) * math.cos(dl)
    return (math.degrees(math.atan2(y, x)) + 360) % 360


def straight_leg(a: Point, b: Point, destination: Optional[str], road_factor: float) -> dict:
    """The no-road stand-in: a straight line, a depart step and an arrive step (distance and time estimated)."""
    km = haversine_distance(a.lat, a.lon, b.lat, b.lon) * road_factor
    minutes = estimate_travel_time(km, TravelMode.DRIVING)
    line = [[round(a.lon, 6), round(a.lat, 6)], [round(b.lon, 6), round(b.lat, 6)]]
    depart = {"maneuver": {"type": "depart", "bearing_after": round(_bearing(a, b)), "location": line[0]},
              "name": "", "distance": km * 1000, "duration": minutes * 60, "geometry": {"coordinates": line}}
    arrive = {"maneuver": {"type": "arrive", "location": line[1]}, "name": "", "distance": 0, "duration": 0,
              "geometry": {"coordinates": [line[1], line[1]]}}
    return {
        "geometry": {"type": "LineString", "coordinates": line},
        "distance_m": round(km * 1000, 1),
        "duration_s": round(minutes * 60, 1),
        "steps": [step_out(depart, destination), step_out(arrive, destination)],
    }


def simplify(coords: list, tolerance_m: float) -> list:
    """Douglas-Peucker on [lon, lat] points (local metre projection); keeps both ends."""

    if tolerance_m <= 0 or len(coords) < 3:
        return [list(c) for c in coords]

    lat0 = math.radians(sum(c[1] for c in coords) / len(coords))
    xy = [(c[0] * 111320.0 * math.cos(lat0), c[1] * 110540.0) for c in coords]
    keep = [False] * len(coords)
    keep[0] = keep[-1] = True
    stack = [(0, len(coords) - 1)]

    while stack:
        first, last = stack.pop()
        (x1, y1), (x2, y2) = xy[first], xy[last]
        length = math.hypot(x2 - x1, y2 - y1)
        worst, index = 0.0, None

        for i in range(first + 1, last):
            x0, y0 = xy[i]
            if length == 0:
                d = math.hypot(x0 - x1, y0 - y1)
            else:
                d = abs((x2 - x1) * (y1 - y0) - (x1 - x0) * (y2 - y1)) / length
            if d > worst:
                worst, index = d, i

        if index is not None and worst > tolerance_m:
            keep[index] = True
            stack.extend([(first, index), (index, last)])

    return [list(c) for c, k in zip(coords, keep) if k]


def _index_table(pairs: dict, coords: str, query: str, body: dict) -> None:
    coord_list = coords.split(";")
    params = dict(part.split("=", 1) for part in query.split("&") if "=" in part)
    src = [int(i) for i in params["sources"].split(";")] if "sources" in params else list(range(len(coord_list)))
    dst = [int(i) for i in params["destinations"].split(";")] if "destinations" in params else list(range(len(coord_list)))

    for i, s in enumerate(src):
        for j, d in enumerate(dst):
            seconds = body["durations"][i][j]
            metres = body["distances"][i][j]

            if seconds is not None and metres is not None:
                pairs[(coord_list[s], coord_list[d])] = (seconds, metres)


def _from_pairs(points: list[Point], pairs: dict) -> TravelMatrix:
    matrix: TravelMatrix = {}

    for a in points:
        for b in points:
            if a.coord == b.coord:
                seconds, metres = 0.0, 0.0
            else:
                seconds, metres = pairs[(a.coord, b.coord)]

            matrix[(a.id, b.id)] = TravelInfo(
                from_poi_id=a.id,
                to_poi_id=b.id,
                distance_km=metres / 1000.0,
                travel_time_minutes=0 if a.id == b.id else max(1, math.ceil(seconds / 60)),
                travel_mode=TravelMode.DRIVING,
                is_estimated=False,
            )

    return matrix


def get_router(mode: Optional[str] = None) -> Router:
    return Router(mode=(mode or os.getenv("ROUTING_MODE", "osrm")).strip().lower())


def _warm_main(argv: Optional[list[str]] = None) -> None:
    from ..config import get_settings
    from .poi_repository import load_region_pois

    ap = argparse.ArgumentParser(description="Precompute the OSRM travel matrix for a region's POIs.")
    ap.add_argument("--warm", metavar="REGION", required=True)
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    settings = get_settings()
    pois = load_region_pois(args.warm, settings.data_dir, settings.poi_data_file)
    points = [Point(p["poi_id"], p["latitude"], p["longitude"]) for p in pois]
    points.append(Point(START_ID, *settings.start_location))

    router = Router(mode="osrm")
    calls = router.warm(points)
    print(f"Warmed {len(points)} points with {calls} OSRM /table call(s); cache: {router.cache_dir}")


if __name__ == "__main__":
    _warm_main()
