from __future__ import annotations

import calendar as cal
import logging
import os
from datetime import date, datetime, time, timedelta
from typing import Optional

import requests

from . import config
from .models import Forecast, HourForecast

logger = logging.getLogger(__name__)

OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
TIMEZONE = "Asia/Kolkata"
HOURLY_FIELDS = "precipitation_probability,precipitation,weather_code,visibility,wind_speed_10m,temperature_2m"
WEATHER_MODES = ("live", "mock")

MOCK_RAIN_POP = 90
MOCK_RAIN_MM = 3.0
MOCK_DRY_POP = 10
CLEAR_VISIBILITY_M = 10000
FOG_VISIBILITY_ESTIMATE_M = 800
FOG_HOURS = range(5, 9)


class WeatherFetchError(RuntimeError):
    """Open-Meteo could not be reached or replied with something unexpected."""


def parse_hourly(data: dict) -> list[HourForecast]:
    try:
        hourly = data["hourly"]
        times = hourly["time"]
    except (KeyError, TypeError) as e:
        raise WeatherFetchError(f"Unexpected Open-Meteo response: missing {e}") from e

    def column(name):
        values = hourly.get(name)
        return values if values is not None else [None] * len(times)

    rows = zip(
        times,
        column("precipitation_probability"),
        column("precipitation"),
        column("weather_code"),
        column("visibility"),
        column("temperature_2m"),
        column("wind_speed_10m"),
    )

    return [
        HourForecast(
            at=datetime.fromisoformat(at),
            pop=None if pop is None else float(pop),
            mm=None if mm is None else float(mm),
            code=None if code is None else int(code),
            visibility_m=None if vis is None else float(vis),
            temp_c=None if temp is None else float(temp),
            wind_kmh=None if wind is None else float(wind),
        )
        for at, pop, mm, code, vis, temp, wind in rows
    ]


class OpenMeteoHourly:
    name = "open-meteo"

    def __init__(self, session: Optional[requests.Session] = None, timeout: float = config.WEATHER_TIMEOUT_S,
                 retries: int = config.WEATHER_RETRIES) -> None:
        self._session = session or requests.Session()
        self._timeout = timeout
        self._retries = retries

    def fetch(self, latitude: float, longitude: float, start: date, end: date) -> list[HourForecast]:
        params = {
            "latitude": latitude,
            "longitude": longitude,
            "hourly": HOURLY_FIELDS,
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "timezone": TIMEZONE,
        }
        last_error: Optional[Exception] = None

        for _ in range(self._retries + 1):
            try:
                response = self._session.get(OPEN_METEO_URL, params=params, timeout=self._timeout)
                response.raise_for_status()
                return parse_hourly(response.json())
            except (requests.RequestException, ValueError, WeatherFetchError) as e:
                last_error = e

        raise WeatherFetchError(f"Open-Meteo request failed: {last_error}") from last_error


def mock_hours(day: date, rain_windows: list[tuple[time, time]] = (), fog_until: Optional[time] = None) -> list[HourForecast]:
    """Deterministic hours for WEATHER_MODE=mock: dry unless an hour is inside a rain window."""

    hours = []

    for hour in range(24):
        at = datetime.combine(day, time(hour, 0))
        wet = any(start <= at.time() < end for start, end in rain_windows)
        foggy = fog_until is not None and at.time() < fog_until
        hours.append(
            HourForecast(
                at=at,
                pop=MOCK_RAIN_POP if wet else MOCK_DRY_POP,
                mm=MOCK_RAIN_MM if wet else 0.0,
                code=61 if wet else (45 if foggy else 2),
                visibility_m=FOG_VISIBILITY_ESTIMATE_M if foggy else CLEAR_VISIBILITY_M,
                temp_c=20.0,
                wind_kmh=8.0,
            )
        )

    return hours


def climatology_hours(climate: dict, day: date) -> list[HourForecast]:
    """Typical hours for the month (never a forecast): rain chance from rain days, fog in the early morning."""

    month = climate["months"][str(day.month)]
    days_in_month = cal.monthrange(day.year, day.month)[1]
    rain_share = min(1.0, month["rain_days"] / days_in_month)
    rain_mm = month["rain_mm"] / max(1, month["rain_days"]) / 24
    foggy = month["fog_days"] / days_in_month >= 0.5
    hours = []

    for hour in range(24):
        warm = max(0.0, 1 - abs(hour - 14) / 9)
        hours.append(
            HourForecast(
                at=datetime.combine(day, time(hour, 0)),
                pop=round(rain_share * 100),
                mm=round(rain_mm, 2),
                code=None,
                visibility_m=FOG_VISIBILITY_ESTIMATE_M if foggy and hour in FOG_HOURS else CLEAR_VISIBILITY_M,
                temp_c=round(month["tmin"] + (month["tmax"] - month["tmin"]) * warm, 1),
                wind_kmh=None,
            )
        )

    return hours


def weather_mode(mode: Optional[str] = None) -> str:
    resolved = (mode or os.getenv("WEATHER_MODE") or "mock").strip().lower()

    if resolved not in WEATHER_MODES:
        raise ValueError(f"Unknown WEATHER_MODE '{resolved}'. Expected one of: {', '.join(WEATHER_MODES)}.")

    return resolved


def get_forecast(
    latitude: float,
    longitude: float,
    dates: list[date],
    *,
    today: date,
    mode: Optional[str] = None,
    climate: Optional[dict] = None,
    client: Optional[OpenMeteoHourly] = None,
    mock_rain: dict[date, list[tuple[time, time]]] = None,
) -> Forecast:
    """Hourly weather for `dates`, labelled per date: open-meteo, mock or climatology.

    Dates beyond FORECAST_HORIZON_DAYS, or every date when Open-Meteo fails, use climatology when
    WEATHER_FALLBACK=climatology and climate data exists; otherwise the failure is raised.
    """

    mode = weather_mode(mode)
    forecast = Forecast()
    horizon = today + timedelta(days=config.FORECAST_HORIZON_DAYS)
    near = sorted(d for d in dates if d <= horizon)
    far = sorted(d for d in dates if d > horizon)

    def fallback(days: list[date], why: str) -> None:
        if not days:
            return

        if config.WEATHER_FALLBACK != "climatology" or climate is None:
            raise WeatherFetchError(f"{why}; no climatology fallback for {', '.join(d.isoformat() for d in days)}.")

        forecast.notes.append(f"{why}; using climatology (typical for the month) for {', '.join(d.isoformat() for d in days)}.")

        for day in days:
            forecast.hours.extend(climatology_hours(climate, day))
            forecast.source_by_date[day] = "climatology"

    if mode == "mock":
        for day in near:
            forecast.hours.extend(mock_hours(day, (mock_rain or {}).get(day, [])))
            forecast.source_by_date[day] = "mock"
    elif near:
        try:
            hours = (client or OpenMeteoHourly()).fetch(latitude, longitude, near[0], near[-1])
        except WeatherFetchError as e:
            logger.warning("Weather fetch failed: %s", e)
            fallback(near, f"Open-Meteo unavailable ({e})")
        else:
            wanted = set(near)
            forecast.hours.extend(h for h in hours if h.at.date() in wanted)

            for day in near:
                forecast.source_by_date[day] = "open-meteo"

    fallback(far, f"Beyond the {config.FORECAST_HORIZON_DAYS}-day forecast horizon")
    forecast.hours.sort(key=lambda h: h.at)
    return forecast


def flag_source(forecast_source: str) -> str:
    """How a weather flag's source is shown: a real forecast, the mock, or typical-for-the-month."""

    return {"open-meteo": "forecast", "mock": "mock", "climatology": "climatology"}.get(forecast_source, forecast_source)
