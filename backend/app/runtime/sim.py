"""Simulator adapters: HTTP to the simulator service (SIM_URL). Every failure becomes SimUnavailable."""

from __future__ import annotations

from datetime import date, datetime
from typing import Optional

import requests

from ..conditions.models import Forecast, HourForecast
from ..scheduling.models import WeatherCondition
from ..services.weather import HourlyWeather

CLEAR_VISIBILITY_M = 10000.0


class SimUnavailable(RuntimeError):
    """The simulator could not be reached or answered with something unexpected."""


class SimClient:
    def __init__(self, base: str, timeout: float = 3.0, session: Optional[requests.Session] = None) -> None:
        self.base = base.rstrip("/")
        self.timeout = timeout
        self._session = session or requests.Session()

    def get(self, path: str, **params):
        try:
            r = self._session.get(self.base + path, params=params or None, timeout=self.timeout)
            if r.status_code == 404:
                return None
            r.raise_for_status()
            return r.json()
        except (requests.RequestException, ValueError) as e:
            raise SimUnavailable(f"The simulator is not reachable at {self.base}.") from e


def _rows(client: SimClient, path: str, **params) -> list[dict]:
    data = client.get(path, **params)
    if not isinstance(data, list):
        raise SimUnavailable(f"Unexpected simulator answer for {path}.")
    return data


class SimWeather:
    """services.weather.WeatherProvider over the simulator (used by /api/weather)."""

    name = "sim"

    def __init__(self, client: SimClient) -> None:
        self.client = client

    def hourly(self, latitude: float, longitude: float, day: date) -> list[HourlyWeather]:
        rows = _rows(self.client, "/sim/weather/hourly", lat=latitude, lon=longitude, date=day.isoformat())
        try:
            return [HourlyWeather(at=datetime.fromisoformat(r["at"]),
                                  condition=WeatherCondition(r["condition"]),
                                  precipitation_mm=r.get("precipitation_mm"),
                                  temperature_c=r.get("temperature_c"),
                                  weather_code=r.get("weather_code")) for r in rows]
        except (KeyError, ValueError) as e:
            raise SimUnavailable(f"Unexpected simulator weather row: {e}") from e


class SimForecast:
    """conditions Forecast over the simulator (what the monitor analyses). Every date is labelled 'sim'."""

    name = "sim"

    def __init__(self, client: SimClient) -> None:
        self.client = client

    def forecast(self, latitude: float, longitude: float, dates: list[date], today: date) -> Forecast:
        out = Forecast()
        for day in sorted(set(dates)):
            for r in _rows(self.client, "/sim/weather/hourly", lat=latitude, lon=longitude, date=day.isoformat()):
                try:
                    out.hours.append(HourForecast(
                        at=datetime.fromisoformat(r["at"]),
                        pop=r.get("precipitation_probability"),
                        mm=r.get("precipitation_mm"),
                        code=r.get("weather_code"),
                        visibility_m=r.get("visibility_m", CLEAR_VISIBILITY_M),
                        temp_c=r.get("temperature_c"),
                        wind_kmh=None,
                    ))
                except (KeyError, ValueError) as e:
                    raise SimUnavailable(f"Unexpected simulator weather row: {e}") from e
            out.source_by_date[day] = "sim"
        out.hours.sort(key=lambda h: h.at)
        return out


class SimClock:
    def __init__(self, client: SimClient) -> None:
        self.client = client

    def now(self) -> datetime:
        return self.state()[0]

    def state(self) -> tuple[datetime, float, bool]:
        """(now, speed, paused) in one call."""
        data = self.client.get("/sim/clock")
        try:
            now = datetime.fromisoformat(data["now"]).replace(tzinfo=None, microsecond=0)
            return now, float(data.get("speed", 1.0)), bool(data.get("paused", False))
        except (KeyError, TypeError, ValueError) as e:
            raise SimUnavailable("Unexpected simulator clock answer.") from e


class SimClosures:
    def __init__(self, client: SimClient) -> None:
        self.client = client

    def list(self, region: Optional[str] = None) -> list[dict]:
        rows = _rows(self.client, "/sim/closures")
        return [r for r in rows if region is None or r.get("region", region) == region]


class SimCrowd:
    def __init__(self, client: SimClient) -> None:
        self.client = client

    def list(self) -> list[dict]:
        return _rows(self.client, "/sim/crowd")


class SimTraffic:
    def __init__(self, client: SimClient) -> None:
        self.client = client

    def windows(self) -> list[dict]:
        return _rows(self.client, "/sim/traffic/windows")


class SimPositions:
    def __init__(self, client: SimClient) -> None:
        self.client = client

    def latest(self, itinerary_id: str) -> Optional[dict]:
        return self.client.get("/sim/position", itinerary_id=itinerary_id)


class SimEvents:
    """Located events (spec 9): rain, closures, jams in a circle, from GET /sim/events."""

    def __init__(self, client: SimClient) -> None:
        self.client = client

    def list(self) -> list[dict]:
        body = self.client.get("/sim/events")
        return list(body.get("events", [])) if isinstance(body, dict) else []
