"""Traffic-aware travel time providers (`osrm`, `sim`, `google`) and leg re-timing."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

log = logging.getLogger(__name__)
IST = timezone(timedelta(hours=5, minutes=30))
ROUTES_URL = "https://routes.googleapis.com/directions/v2:computeRoutes"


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
    ) -> None:
        self.key = api_key
        self.cache_minutes = cache_minutes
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


def make_provider(
    mode: str,
    *,
    api_key: str = "",
    sim_windows: Optional[list] = None,
    http_post: Optional[Callable] = None,
):
    """Build a traffic provider for `osrm`, `sim`, or `google` (falling back to OSRM if no key)."""
    normalized = (mode or "osrm").lower()
    if normalized == "sim":
        return SimProvider(sim_windows)
    if normalized == "google":
        return GoogleProvider(api_key, http_post) if api_key else OsrmProvider()
    if normalized == "osrm":
        return OsrmProvider()
    raise ValueError(f"unknown TRAFFIC_PROVIDER {normalized!r}; use sim, osrm or google")


def retime_legs(legs: list[dict], coords: dict, depart: datetime, provider) -> list[dict]:
    """Apply `provider` sequentially across day legs, returning updated `minutes` and `base_minutes`."""
    out, current_depart = [], depart
    for leg in legs:
        adjusted = provider.minutes(
            coords[leg["from_poi_id"]],
            coords[leg["to_poi_id"]],
            current_depart,
            leg["minutes"],
        )
        out.append({**leg, "minutes": int(round(adjusted)), "base_minutes": leg["minutes"]})
        current_depart += timedelta(minutes=adjusted)
    return out
