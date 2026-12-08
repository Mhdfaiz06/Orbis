"""The ports the monitor, planner and app read the world through. Real and simulator adapters implement them.

Weather keeps the existing protocols: services.weather.WeatherProvider (hourly conditions for /api/weather) and
ForecastPort below (the conditions Forecast the monitor analyses).
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Optional, Protocol

from ..conditions.models import Forecast


class Clock(Protocol):
    def now(self) -> datetime:
        """Naive local (Kerala) time, like itinerary times."""
        ...


class ForecastPort(Protocol):
    name: str

    def forecast(self, latitude: float, longitude: float, dates: list[date], today: date) -> Forecast:
        ...


class Closures(Protocol):
    def list(self, region: Optional[str] = None) -> list[dict]:
        """Rows shaped like the closures store: {id, region, poi_id, from_ts, to_ts, reason, source}."""
        ...


class Crowd(Protocol):
    def list(self) -> list[dict]:
        """Rows: {poi_id, from, to, level, source}; from/to are ISO datetimes, level low|medium|high."""
        ...


class TrafficWindows(Protocol):
    def windows(self) -> list[dict]:
        """Rows: {from, to, factor}; factor >= 1 multiplies travel times inside the window."""
        ...


class Positions(Protocol):
    def latest(self, itinerary_id: str) -> Optional[dict]:
        """The traveller's last known position for an itinerary, or None."""
        ...
