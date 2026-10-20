from datetime import date, time

import pytest
import requests

from backend.app.scheduling.models import WeatherCondition
from backend.app.services.weather import (
    MockWeatherProvider,
    OpenMeteoProvider,
    WeatherError,
    condition_from_wmo,
    parse_open_meteo,
    worst_condition,
)

# Shape of an Open-Meteo hourly response (recorded format, values made up).
OPEN_METEO_SAMPLE = {
    "hourly": {
        "time": ["2026-11-03T09:00", "2026-11-03T13:00", "2026-11-03T15:00", "2026-11-03T18:00"],
        "weather_code": [1, 3, 63, 95],
        "precipitation": [0.0, 0.0, 4.2, 12.0],
        "temperature_2m": [21.0, 24.0, 19.5, 18.0],
    }
}


class FakeResponse:
    def __init__(self, payload, status=200):
        self._payload = payload
        self.status_code = status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}")

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def get(self, url, params=None, timeout=None):
        self.calls.append((url, params))
        return self.response


@pytest.mark.parametrize(
    "code,temp,expected",
    [
        (0, 25, WeatherCondition.CLEAR),
        (3, 25, WeatherCondition.CLOUDY),
        (61, 25, WeatherCondition.RAIN),
        (65, 25, WeatherCondition.HEAVY_RAIN),
        (81, 25, WeatherCondition.RAIN),
        (96, 25, WeatherCondition.STORM),
        (0, 37, WeatherCondition.HOT),
    ],
)
def test_wmo_mapping(code, temp, expected):
    assert condition_from_wmo(code, temp) is expected


def test_parse_and_worst_condition_in_window():
    hours = parse_open_meteo(OPEN_METEO_SAMPLE)

    assert [h.condition for h in hours] == [
        WeatherCondition.CLEAR,
        WeatherCondition.CLOUDY,
        WeatherCondition.RAIN,
        WeatherCondition.STORM,
    ]
    assert worst_condition(hours, time(9), time(14)) is WeatherCondition.CLOUDY
    assert worst_condition(hours, time(14), time(17)) is WeatherCondition.RAIN
    assert worst_condition(hours) is WeatherCondition.STORM
    assert worst_condition(hours, time(5), time(6)) is WeatherCondition.UNKNOWN


def test_open_meteo_provider_uses_fake_session():
    session = FakeSession(FakeResponse(OPEN_METEO_SAMPLE))
    provider = OpenMeteoProvider(session=session)

    hours = provider.hourly(10.09, 77.06, date(2026, 11, 3))

    assert len(hours) == 4
    url, params = session.calls[0]
    assert "open-meteo" in url
    assert params["start_date"] == "2026-11-03" and params["timezone"] == "Asia/Kolkata"


def test_open_meteo_errors_are_raised():
    with pytest.raises(WeatherError, match="request failed"):
        OpenMeteoProvider(session=FakeSession(FakeResponse({}, status=503))).hourly(10, 77, date(2026, 11, 3))

    with pytest.raises(WeatherError, match="missing"):
        parse_open_meteo({"daily": {}})


def test_mock_provider_windows():
    provider = MockWeatherProvider(WeatherCondition.CLEAR)
    provider.set_window(time(14), time(17), WeatherCondition.HEAVY_RAIN)

    hours = provider.hourly(10, 77, date(2026, 11, 3))

    assert worst_condition(hours, time(9), time(13)) is WeatherCondition.CLEAR
    assert worst_condition(hours, time(14), time(17)) is WeatherCondition.HEAVY_RAIN


def test_weather_endpoint_in_mock_mode(client, monkeypatch):
    monkeypatch.setenv("MOCK_WEATHER", "rainy")

    body = client.get("/api/weather", params={"lat": 10.09, "lon": 77.06, "day": "2026-11-03"}).json()

    assert body["provider"] == "mock"
    assert body["condition"] == "rain"
    assert len(body["hourly"]) == 24
