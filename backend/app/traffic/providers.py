"""Traffic-aware travel time providers (`osrm`, `sim`, `google`, `tomtom`, `learned`) and leg re-timing.

Live providers (Google Routes, TomTom Routing) share one daily request cap (`TRAFFIC_DAILY_CAP`, default 2000): they
call `allow()` before every HTTP request (cache hits are free). Over the cap they answer the planned time, set
`degraded`, and GET /api/mode reports `traffic_provider_degraded`.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

from .ports import InMemoryLegStats, LegStats

log = logging.getLogger(__name__)
IST = timezone(timedelta(hours=5, minutes=30))
ROUTES_URL = "https://routes.googleapis.com/directions/v2:computeRoutes"
TOMTOM_ROUTE_URL = "https://api.tomtom.com/routing/1/calculateRoute/{a_lat},{a_lon}:{b_lat},{b_lon}/json"


def _always() -> bool:
    return True


class OsrmProvider:
    """No-op traffic provider that keeps the planned OSRM/base travel minutes."""

    name = "osrm"

    def minutes(self, a, b, depart: datetime, base: float) -> float:
        return base


class SimProvider:
    """Simulated traffic provider using `(from_dt, to_dt, factor)` congestion windows."""

    name = "sim"

    def __init__(self, windows: Optional[list] = None) -> None:
        self.windows = windows if windows is not None else []

    def minutes(self, a, b, depart: datetime, base: float) -> float:
        factor = max([x for s, e, x in self.windows if s <= depart < e], default=1.0)
        return base * factor


class GoogleProvider:
    """Google Routes API v2 (`TRAFFIC_AWARE`) provider with 15-minute bucket caching."""

    name = "google"

    def __init__(
        self,
        api_key: str,
        http_post: Optional[Callable] = None,
        cache_minutes: int = 15,
        allow: Callable[[], bool] = _always,
    ) -> None:
        self.key = api_key
        self.cache_minutes = cache_minutes
        self.allow = allow
        self.degraded = False
        self._cache: dict = {}
        if http_post is None:
            import httpx

            def _default_post(url: str, headers: dict, body: dict) -> dict:
                resp = httpx.post(url, headers=headers, json=body, timeout=8.0)
                resp.raise_for_status()
                return resp.json()

            http_post = _default_post
        self.post = http_post

    def minutes(self, a, b, depart: datetime, base: float) -> float:
        bucket = depart.replace(
            minute=depart.minute - depart.minute % self.cache_minutes,
            second=0,
            microsecond=0,
        )
        key = (round(a[0], 4), round(a[1], 4), round(b[0], 4), round(b[1], 4), bucket)
        if key in self._cache:
            return self._cache[key]
        if self.key and not self.allow():
            if not self.degraded:
                log.warning("google traffic: daily cap reached; using the planned time until tomorrow")
            self.degraded = True
            return base
        try:
            if not self.key:
                raise ValueError("missing GOOGLE_MAPS_API_KEY")
            if depart.tzinfo is None:
                local_when = max(depart, datetime.now()).replace(tzinfo=IST)
            else:
                local_when = max(depart.astimezone(IST), datetime.now(IST))
            when = local_when.astimezone(timezone.utc)
            body = {
                "origin": {"location": {"latLng": {"latitude": a[0], "longitude": a[1]}}},
                "destination": {"location": {"latLng": {"latitude": b[0], "longitude": b[1]}}},
                "travelMode": "DRIVE",
                "routingPreference": "TRAFFIC_AWARE",
                "departureTime": when.strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
            headers = {
                "Content-Type": "application/json",
                "X-Goog-Api-Key": self.key,
                "X-Goog-FieldMask": "routes.duration,routes.staticDuration",
            }
            data = self.post(ROUTES_URL, headers, body)
            seconds = float(str(data["routes"][0]["duration"]).rstrip("s"))
            minutes = seconds / 60.0
        except Exception as exc:
            log.warning("google traffic unavailable (%s); using the planned time", exc)
            minutes = base
        self._cache[key] = minutes
        return minutes


class TomTomProvider:
    """TomTom Routing API, traffic-aware: factor = live travel time / free-flow (no-traffic) time for the leg, applied
    to our planned minutes. 15-minute bucket cache; any error or the daily cap gives the planned time and a warning.
    We use only durations (and incident text in phase 4), never TomTom map tiles."""

    name = "tomtom"

    def __init__(self, api_key: str, http_get: Optional[Callable] = None, cache_minutes: int = 15,
                 allow: Callable[[], bool] = _always, clock: Callable[[], datetime] = datetime.now) -> None:
        self.key = api_key
        self.cache_minutes = cache_minutes
        self.allow = allow
        self.clock = clock
        self._cache: dict = {}
        self.degraded = False
        self.last_factor: Optional[float] = None
        self.calls = 0
        if http_get is None:
            import httpx

            def _default_get(url: str, params: dict) -> dict:
                resp = httpx.get(url, params=params, timeout=8.0)
                resp.raise_for_status()
                return resp.json()

            http_get = _default_get
        self.get = http_get

    def factor(self, a, b, depart: datetime) -> Optional[float]:
        """live / free-flow for the leg at `depart` (cached per 15 minutes), or None when unknown."""
        bucket = depart.replace(minute=depart.minute - depart.minute % self.cache_minutes, second=0, microsecond=0)
        key = (round(a[0], 4), round(a[1], 4), round(b[0], 4), round(b[1], 4), bucket)
        if key in self._cache:
            return self._cache[key]
        if not self.key:
            log.warning("tomtom traffic: missing TOMTOM_API_KEY; using the planned time")
            return None
        if not self.allow():
            if not self.degraded:
                log.warning("tomtom traffic: daily cap reached; using the planned time until tomorrow")
            self.degraded = True
            return None
        when = max(depart, self.clock() + timedelta(minutes=1))  # TomTom only accepts a departure in the future
        params = {"key": self.key, "traffic": "true", "travelMode": "car", "routeType": "fastest",
                  "computeTravelTimeFor": "all", "departAt": when.strftime("%Y-%m-%dT%H:%M:%S")}
        url = TOMTOM_ROUTE_URL.format(a_lat=a[0], a_lon=a[1], b_lat=b[0], b_lon=b[1])
        try:
            self.calls += 1
            summary = self.get(url, params)["routes"][0]["summary"]
            live = float(summary["travelTimeInSeconds"])
            free = float(summary.get("noTrafficTravelTimeInSeconds") or 0)
            factor = round(live / free, 4) if free > 0 else None
        except Exception as exc:
            log.warning("tomtom traffic unavailable (%s); using the planned time", type(exc).__name__)
            factor = None
        self._cache[key] = factor
        return factor

    def minutes(self, a, b, depart: datetime, base: float) -> float:
        f = self.factor(a, b, depart)
        self.last_factor = f
        return base * f if f is not None and f > 0 else base


class LearnedProvider:
    """Traffic provider backed by aggregated historical leg ratios with fallback."""

    name = "learned"

    def __init__(
        self,
        stats: Optional[LegStats] = None,
        fallback=None,
        min_samples: int = 5,
    ) -> None:
        self.stats = stats if stats is not None else InMemoryLegStats()
        self.fallback = fallback if fallback is not None else OsrmProvider()
        self.min_samples = min_samples
        self.last_samples: Optional[int] = None

    def minutes(self, a, b, depart: datetime, base: float) -> float:
        self.last_samples = None
        hour_bucket = depart.hour - (depart.hour % 2)
        day_type = "weekend" if depart.weekday() >= 5 else "weekday"
        row = self.stats.lookup(a, b, hour_bucket, day_type)
        if row is not None and row.get("samples", 0) >= self.min_samples:
            self.last_samples = int(row["samples"])
            return base * float(row["ratio"])
        return self.fallback.minutes(a, b, depart, base)


TRAFFIC_PROVIDERS = ("osrm", "sim", "google", "tomtom", "learned")


def validate_provider_mode(mode: str) -> str:
    """Normalize and validate `TRAFFIC_PROVIDER`, raising ValueError on unknown modes."""
    normalized = (mode or "osrm").lower()
    if normalized not in TRAFFIC_PROVIDERS:
        raise ValueError(f"unknown TRAFFIC_PROVIDER {normalized!r}; use sim, osrm, google, tomtom or learned")
    return normalized


def make_provider(
    mode: str,
    *,
    api_key: str = "",
    sim_windows: Optional[list] = None,
    http_post: Optional[Callable] = None,
    stats: Optional[LegStats] = None,
    fallback=None,
    min_samples: int = 5,
    tomtom_api_key: str = "",
    http_get: Optional[Callable] = None,
):
    """Build a traffic provider for `osrm`, `sim`, `google`, `tomtom` or `learned` (falling back to OSRM)."""
    normalized = validate_provider_mode(mode)
    if normalized == "sim":
        return SimProvider(sim_windows)
    if normalized == "google":
        if not api_key:
            log.warning("TRAFFIC_PROVIDER=google without GOOGLE_MAPS_API_KEY; falling back to osrm")
            return OsrmProvider()
        return GoogleProvider(api_key, http_post)
    if normalized == "tomtom":
        if not tomtom_api_key:
            log.warning("TRAFFIC_PROVIDER=tomtom without TOMTOM_API_KEY; falling back to osrm")
            return OsrmProvider()
        return TomTomProvider(tomtom_api_key, http_get)
    if normalized == "learned":
        return LearnedProvider(
            stats=stats if stats is not None else InMemoryLegStats(),
            fallback=fallback if fallback is not None else OsrmProvider(),
            min_samples=min_samples,
        )
    return OsrmProvider()


def retime_legs(legs: list[dict], coords: dict, depart: datetime, provider) -> list[dict]:
    """Apply `provider` sequentially across day legs, returning adjusted minutes and traffic metadata."""
    out, current_depart = [], depart
    for leg in legs:
        base = leg["minutes"]
        adjusted = provider.minutes(
            coords[leg["from_poi_id"]],
            coords[leg["to_poi_id"]],
            current_depart,
            base,
        )
        adj_int = int(round(adjusted))
        factor = round(adj_int / base, 4) if base > 0 else 1.0
        samples = getattr(provider, "last_samples", None)
        out.append(
            {
                **leg,
                "minutes": adj_int,
                "base_minutes": base,
                "traffic_factor": factor,
                "traffic_samples": samples,
            }
        )
        current_depart += timedelta(minutes=adjusted)
    return out
