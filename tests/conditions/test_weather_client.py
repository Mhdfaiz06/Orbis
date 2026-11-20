from __future__ import annotations

import json
from datetime import date, time
from pathlib import Path

import pytest
import requests

from backend.app.conditions.data import load_climate
from backend.app.conditions.evaluate import weather_windows
from backend.app.conditions.weather import (
    OpenMeteoHourly,
    WeatherFetchError,
    get_forecast,
    parse_hourly,
    weather_mode,
)
from backend.app.scheduling.models import WeatherCondition

FIXTURES = Path(__file__).parent / "fixtures"
RECORDED = FIXTURES / "open_meteo_live_recorded.json"
TODAY = date(2026, 11, 2)


def recorded() -> dict:
    return json.loads(RECORDED.read_text(encoding="utf-8"))


def rain_14_17() -> dict:
    """The recorded reply with 14:00-17:00 turned into rain (pop 85%, 2.4 mm/h, WMO 61) and the rest dry."""

    data = recorded()
    hourly = data["hourly"]

    for i, stamp in enumerate(hourly["time"]):
        hour = int(stamp[11:13])
        wet = 14 <= hour < 17
        hourly["precipitation_probability"][i] = 85 if wet else 10
        hourly["precipitation"][i] = 2.4 if wet else 0.0
        hourly["weather_code"][i] = 61 if wet else 2
        hourly["visibility"][i] = 12000.0

    return data


class FakeResponse:
    def __init__(self, payload, status=200):
        self.payload = payload
        self.status = status

    def raise_for_status(self):
        if self.status >= 400:
            raise requests.HTTPError(f"{self.status}")

    def json(self):
        return self.payload


class FakeSession:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def get(self, url, params=None, timeout=None):
        self.calls.append(params)
        reply = self.replies.pop(0)

        if isinstance(reply, Exception):
            raise reply

        return reply


def test_parses_the_recorded_live_reply():
    hours = parse_hourly(recorded())

    assert len(hours) == 24
    assert all(h.pop is not None and h.visibility_m is not None and h.wind_kmh is not None for h in hours)
    assert hours[0].at.hour == 0 and hours[-1].at.hour == 23


def test_missing_hourly_block_is_a_clear_error():
    with pytest.raises(WeatherFetchError):
        parse_hourly({"latitude": 10})


def test_client_retries_once_then_succeeds():
    session = FakeSession([requests.Timeout("slow"), FakeResponse(recorded())])
    hours = OpenMeteoHourly(session=session, retries=1).fetch(10.08, 77.06, date(2026, 11, 3), date(2026, 11, 3))

    assert len(hours) == 24
    assert len(session.calls) == 2
    assert "visibility" in session.calls[0]["hourly"] and session.calls[0]["timezone"] == "Asia/Kolkata"


def test_client_gives_up_after_the_retry():
    session = FakeSession([FakeResponse({}, 502), FakeResponse({}, 502)])

    with pytest.raises(WeatherFetchError):
        OpenMeteoHourly(session=session, retries=1).fetch(10.08, 77.06, date(2026, 11, 3), date(2026, 11, 3))


def test_unreachable_open_meteo_falls_back_to_climatology_and_says_so():
    session = FakeSession([requests.ConnectionError("down"), requests.ConnectionError("down")])
    day = date(2026, 11, 3)

    forecast = get_forecast(10.08, 77.06, [day], today=TODAY, mode="live", climate=load_climate("munnar"),
                            client=OpenMeteoHourly(session=session))

    assert forecast.source_for(day) == "climatology"
    assert forecast.label() == "climatology"
    assert "Open-Meteo unavailable" in forecast.notes[0]
    assert len(forecast.for_date(day)) == 24


def test_dates_beyond_the_horizon_use_climatology():
    near, far = date(2026, 11, 3), date(2026, 12, 20)
    session = FakeSession([FakeResponse(recorded())])

    forecast = get_forecast(10.08, 77.06, [near, far], today=TODAY, mode="live", climate=load_climate("munnar"),
                            client=OpenMeteoHourly(session=session))

    assert forecast.source_for(near) == "open-meteo"
    assert forecast.source_for(far) == "climatology"
    assert forecast.label() == "climatology+open-meteo"
    assert len(session.calls) == 1


def test_mock_mode_never_calls_the_network():
    session = FakeSession([])
    day = date(2026, 11, 3)

    forecast = get_forecast(10.08, 77.06, [day], today=TODAY, mode="mock",
                            mock_rain={day: [(time(14), time(17))]}, client=OpenMeteoHourly(session=session))

    assert forecast.source_for(day) == "mock"
    assert weather_windows(forecast, day) == [(time(14), time(17), WeatherCondition.RAIN)]
    assert session.calls == []


def test_no_climatology_means_a_loud_failure():
    session = FakeSession([requests.ConnectionError("down"), requests.ConnectionError("down")])

    with pytest.raises(WeatherFetchError):
        get_forecast(10.08, 77.06, [date(2026, 11, 3)], today=TODAY, mode="live", climate=None,
                     client=OpenMeteoHourly(session=session))


def test_unknown_weather_mode_is_rejected():
    with pytest.raises(ValueError):
        weather_mode("sunny")


def test_rain_fixture_becomes_one_scheduler_window():
    session = FakeSession([FakeResponse(rain_14_17())])
    day = date.fromisoformat(recorded()["hourly"]["time"][0][:10])
    forecast = get_forecast(10.08, 77.06, [day], today=day, mode="live", client=OpenMeteoHourly(session=session))

    assert weather_windows(forecast, day) == [(time(14), time(17), WeatherCondition.RAIN)]
