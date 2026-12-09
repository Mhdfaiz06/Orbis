"""Real adapters: wrap what already exists (Open-Meteo, the Kerala wall clock, the closures store)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Optional

from ..conditions.itinerary import fetch_forecast
from ..conditions.models import Forecast
from ..monitor import config as monitor_config
from ..services.weather import OpenMeteoProvider


class RealClock:
    def now(self) -> datetime:
        return monitor_config.local_now()


class RealWeather(OpenMeteoProvider):
    """services.weather.WeatherProvider: Open-Meteo, unchanged."""


class RealForecast:
    """The existing conditions forecast (WEATHER_MODE live/mock, climatology fallback), unchanged."""

    name = "real"

    def forecast(self, latitude: float, longitude: float, dates: list[date], today: date) -> Forecast:
        return fetch_forecast(latitude, longitude, dates, today=today)


class StoreClosures:
    """Closures entered through /api/conditions/closures (the monitor store)."""

    def __init__(self, store) -> None:
        self.store = store

    def list(self, region: Optional[str] = None) -> list[dict]:
        return self.store.list_closures(region)


class NoCrowd:
    """Live crowd comes from curated profiles in conditions data, not from a feed: nothing extra."""

    def list(self) -> list[dict]:
        return []


class NoTraffic:
    """Live traffic is already in the OSRM travel times: no extra windows."""

    def windows(self) -> list[dict]:
        return []


class PhonePositions:
    """Last position posted by the traveller's phone. Stub until the /position route is merged."""

    def __init__(self) -> None:
        self._last: dict[str, dict] = {}

    def record(self, itinerary_id: str, position: dict) -> None:
        self._last[itinerary_id] = dict(position)

    def latest(self, itinerary_id: str) -> Optional[dict]:
        return self._last.get(itinerary_id)
