"""
Weather service: Open-Meteo forecast (no key) or a mock, behind one interface.

WEATHER_MODE=live  -> OpenMeteoProvider (network)
WEATHER_MODE=mock  -> MockWeatherProvider (MOCK_WEATHER=clear|cloudy|rain|...)

Forecasts are mapped to the scheduler's WeatherCondition. The worst
condition inside a time window decides (storm > heavy_rain > rain > hot >
cloudy > clear).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Optional, Protocol

import requests

from ..scheduling.models import WeatherCondition

OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
TIMEZONE = "Asia/Kolkata"
HOT_CELSIUS = 35.0

# Higher = worse; used to pick the decisive condition in a window.
SEVERITY = {
    WeatherCondition.UNKNOWN: 0,
    WeatherCondition.CLEAR: 1,
    WeatherCondition.CLOUDY: 2,
    WeatherCondition.HOT: 3,
    WeatherCondition.RAIN: 4,
    WeatherCondition.HEAVY_RAIN: 5,
    WeatherCondition.STORM: 6,
}


class WeatherError(RuntimeError):
    """Raised when the forecast cannot be fetched or parsed."""


@dataclass(frozen=True)
class HourlyWeather:
    at: datetime
    condition: WeatherCondition
    precipitation_mm: Optional[float] = None
    temperature_c: Optional[float] = None
    weather_code: Optional[int] = None


class WeatherProvider(Protocol):
    name: str

    def hourly(self, latitude: float, longitude: float, day: date) -> list[HourlyWeather]:
        ...


def condition_from_wmo(code: int, temperature_c: Optional[float] = None) -> WeatherCondition:
    """Map a WMO weather code (Open-Meteo `weather_code`) to WeatherCondition."""

    if code >= 95:
        return WeatherCondition.STORM

    if code in (65, 67, 82):
        return WeatherCondition.HEAVY_RAIN

    if 51 <= code <= 67 or 80 <= code <= 82:
        return WeatherCondition.RAIN

    if temperature_c is not None and temperature_c >= HOT_CELSIUS:
        return WeatherCondition.HOT

    if code in (0, 1):
        return WeatherCondition.CLEAR

    if code in (2, 3, 45, 48) or 71 <= code <= 77 or code in (85, 86):
        return WeatherCondition.CLOUDY

    return WeatherCondition.UNKNOWN


def worst_condition(
    hours: list[HourlyWeather],
    start: Optional[time] = None,
    end: Optional[time] = None,
) -> WeatherCondition:
    selected = [
        h
        for h in hours
        if (start is None or h.at.time() >= start) and (end is None or h.at.time() < end)
    ]

    if not selected:
        return WeatherCondition.UNKNOWN

    return max((h.condition for h in selected), key=lambda c: SEVERITY[c])


class OpenMeteoProvider:
    name = "open-meteo"

    def __init__(self, session: Optional[requests.Session] = None, timeout: float = 10.0) -> None:
        self._session = session or requests.Session()
        self._timeout = timeout

    def hourly(self, latitude: float, longitude: float, day: date) -> list[HourlyWeather]:
        params = {
            "latitude": latitude,
            "longitude": longitude,
            "hourly": "weather_code,precipitation,temperature_2m",
            "start_date": day.isoformat(),
            "end_date": day.isoformat(),
            "timezone": TIMEZONE,
        }

        try:
            response = self._session.get(OPEN_METEO_URL, params=params, timeout=self._timeout)
            response.raise_for_status()
            data = response.json()
        except (requests.RequestException, ValueError) as e:
            raise WeatherError(f"Open-Meteo request failed: {e}") from e

        return parse_open_meteo(data)


def parse_open_meteo(data: dict) -> list[HourlyWeather]:
    try:
        hourly = data["hourly"]
        times = hourly["time"]
        codes = hourly["weather_code"]
        rain = hourly.get("precipitation", [None] * len(times))
        temps = hourly.get("temperature_2m", [None] * len(times))
    except (KeyError, TypeError) as e:
        raise WeatherError(f"Unexpected Open-Meteo response: missing {e}") from e

    result = []

    for at, code, mm, temp in zip(times, codes, rain, temps):
        if code is None:
            condition = WeatherCondition.UNKNOWN
        else:
            condition = condition_from_wmo(int(code), temp)

        result.append(
            HourlyWeather(
                at=datetime.fromisoformat(at),
                condition=condition,
                precipitation_mm=mm,
                temperature_c=temp,
                weather_code=code,
            )
        )

    return result


class MockWeatherProvider:
    """Same condition every hour, unless a window override is set."""

    name = "mock"

    def __init__(self, condition: WeatherCondition = WeatherCondition.CLEAR) -> None:
        self.condition = condition
        self.windows: list[tuple[time, time, WeatherCondition]] = []

    def set_window(self, start: time, end: time, condition: WeatherCondition) -> None:
        self.windows.append((start, end, condition))

    def hourly(self, latitude: float, longitude: float, day: date) -> list[HourlyWeather]:
        hours = []

        for hour in range(24):
            at = datetime.combine(day, time(hour, 0))
            condition = self.condition

            for start, end, override in self.windows:
                if start <= at.time() < end:
                    condition = override

            hours.append(HourlyWeather(at=at, condition=condition))

        return hours


def get_weather_provider(mode: str, mock_condition: WeatherCondition) -> WeatherProvider:
    if mode == "live":
        return OpenMeteoProvider()

    if mode == "mock":
        return MockWeatherProvider(mock_condition)

    raise ValueError(f"Unknown WEATHER_MODE '{mode}'.")
