"""Tests for V1/V3 traffic-aware planning integration in config, PlannerService, and providers."""
from __future__ import annotations

import logging
from datetime import datetime

import pytest

from backend.app.config import get_settings
from backend.app.services.itinerary_store import InMemoryItineraryRepository
from backend.app.services.planner import PlannerService
from backend.app.services.routing import START_ID, Router
from backend.app.traffic.ports import InMemoryLegStats
from backend.app.traffic.providers import (
    GoogleProvider,
    LearnedProvider,
    OsrmProvider,
    SimProvider,
    make_provider,
)
from recommender.models import UserPreferences


def _prefs(**overrides) -> UserPreferences:
    data = {
        "destination": "Munnar",
        "start_date": "2026-11-03",
        "number_of_days": 1,
        "budget": 5000,
        "currency": "INR",
        "daily_start_time": "09:00",
        "daily_end_time": "18:00",
        "travel_mode": "driving",
        "interests": ["nature", "tea", "photography"],
        "preferred_categories": ["nature", "viewpoint", "museum"],
        "must_visit": ["Fixture Hill Viewpoint"],
        "group_size": 2,
        "accessibility_required": False,
        "weather_condition": "clear",
    }
    data.update(overrides)
    return UserPreferences(**data)


def _offline_settings(monkeypatch, data_dir, **env_overrides):
    monkeypatch.setenv("RECOMMENDER_MODE", "canned")
    monkeypatch.setenv("WEATHER_MODE", "mock")
    monkeypatch.setenv("ROUTING_MODE", "haversine")
    monkeypatch.setenv("ORBIS_DATA_DIR", str(data_dir))
    monkeypatch.delenv("POI_DATA_FILE", raising=False)
    monkeypatch.setenv("ALNS_ITERATIONS", "30")
    monkeypatch.setenv("SCHEDULER_SEED", "42")
    monkeypatch.delenv("TRAFFIC_PROVIDER", raising=False)
    monkeypatch.delenv("GOOGLE_MAPS_API_KEY", raising=False)
    for key, value in env_overrides.items():
        if value is None:
            monkeypatch.delenv(key, raising=False)
        else:
            monkeypatch.setenv(key, value)
    return get_settings()


def _snapshot(outcome) -> dict:
    itinerary = outcome.stored.itinerary
    return {
        "feasible": outcome.feasible,
        "violations": list(outcome.violations),
        "warnings": list(outcome.warnings),
        "score": itinerary.score,
        "total_cost": itinerary.total_cost,
        "total_distance_km": itinerary.total_distance_km,
        "total_travel_time_minutes": itinerary.total_travel_time_minutes,
        "days": {
            day: {
                "visits": [
                    (
                        v.poi.id,
                        v.arrival_time.strftime("%H:%M"),
                        v.departure_time.strftime("%H:%M"),
                        v.travel_time_from_previous,
                        round(v.travel_distance_from_previous, 4),
                        v.waiting_time_minutes,
                    )
                    for v in route.visits
                ],
                "legs": [dict(leg) for leg in outcome.stored.day_routes[day].legs],
            }
            for day, route in sorted(itinerary.daily_routes.items())
        },
    }


def test_unknown_traffic_provider_raises_same_value_error(monkeypatch, data_dir):
    with pytest.raises(ValueError) as make_err:
        make_provider("nonsense")
    with pytest.raises(ValueError) as cfg_err:
        _offline_settings(monkeypatch, data_dir, TRAFFIC_PROVIDER="nonsense")
    assert str(cfg_err.value) == str(make_err.value)


def test_osrm_traffic_provider_golden_equivalence(monkeypatch, data_dir):
    settings = _offline_settings(monkeypatch, data_dir, TRAFFIC_PROVIDER="osrm")
    planner_a = PlannerService(settings, InMemoryItineraryRepository(), Router(mode="haversine"))
    planner_b = PlannerService(
        settings, InMemoryItineraryRepository(), Router(mode="haversine"), traffic_provider=OsrmProvider()
    )

    out_a = planner_a.plan(_prefs(), "munnar")
    out_b = planner_b.plan(_prefs(), "munnar")

    snap_a = _snapshot(out_a)
    snap_b = _snapshot(out_b)
    assert snap_a == snap_b
    for day_data in snap_a["days"].values():
        assert day_data["legs"]
        for leg in day_data["legs"]:
            assert leg["minutes"] == leg["base_minutes"]
            assert leg["traffic_factor"] == 1.0
            assert leg["traffic_samples"] is None


def test_sim_morning_window_increases_leg_minutes_and_sets_traffic_factor(monkeypatch, data_dir):
    settings = _offline_settings(monkeypatch, data_dir)
    base_planner = PlannerService(
        settings, InMemoryItineraryRepository(), Router(mode="haversine"), traffic_provider=OsrmProvider()
    )
    base_out = base_planner.plan(_prefs(), "munnar")
    base_leg0 = base_out.stored.day_routes[1].legs[0]
    assert base_leg0["minutes"] > 0

    sim = SimProvider([(datetime(2026, 11, 3, 8, 30), datetime(2026, 11, 3, 11, 0), 2.0)])
    sim_planner = PlannerService(
        settings, InMemoryItineraryRepository(), Router(mode="haversine"), traffic_provider=sim
    )
    sim_out = sim_planner.plan(_prefs(), "munnar")

    sim_leg0 = sim_out.stored.day_routes[1].legs[0]
    assert sim_leg0["base_minutes"] == base_leg0["minutes"]
    assert sim_leg0["minutes"] == base_leg0["minutes"] * 2
    assert sim_leg0["traffic_factor"] == pytest.approx(2.0, abs=0.01)
    assert sim_out.stored.itinerary.daily_routes[1].visits[0].travel_time_from_previous == sim_leg0["minutes"]


def test_stop_that_no_longer_fits_is_dropped_with_warning(monkeypatch, data_dir):
    settings = _offline_settings(monkeypatch, data_dir)
    base_planner = PlannerService(
        settings, InMemoryItineraryRepository(), Router(mode="haversine"), traffic_provider=OsrmProvider()
    )
    base_out = base_planner.plan(_prefs(), "munnar")
    base_visits = base_out.stored.itinerary.daily_routes[1].visits
    assert len(base_visits) >= 3

    # Heavy all-day slowdown pushes later/lower-value stops past daily_end_time (18:00)
    heavy_sim = SimProvider([(datetime(2026, 11, 3, 8, 0), datetime(2026, 11, 3, 20, 0), 8.0)])
    sim_planner = PlannerService(
        settings, InMemoryItineraryRepository(), Router(mode="haversine"), traffic_provider=heavy_sim
    )
    sim_out = sim_planner.plan(_prefs(), "munnar")

    sim_visits = sim_out.stored.itinerary.daily_routes[1].visits
    assert len(sim_visits) < len(base_visits)
    assert any("Dropped " in w and "traffic delays" in w for w in sim_out.warnings)
    # Mandatory stop stays if it fits
    assert any(v.poi.is_mandatory for v in sim_visits)
    # Legs and visits stay in sync
    assert len(sim_out.stored.day_routes[1].legs) == len(sim_visits)
    for visit, leg in zip(sim_visits, sim_out.stored.day_routes[1].legs):
        assert visit.travel_time_from_previous == leg["minutes"]


def test_google_without_key_falls_back_to_osrm_and_logs_once(monkeypatch, data_dir, caplog):
    caplog.set_level(logging.WARNING)
    caplog.clear()
    settings = _offline_settings(
        monkeypatch, data_dir, TRAFFIC_PROVIDER="google", GOOGLE_MAPS_API_KEY=""
    )
    planner = PlannerService(settings, InMemoryItineraryRepository(), Router(mode="haversine"))
    assert isinstance(planner.traffic_provider, OsrmProvider)
    warnings = [r for r in caplog.records if "GOOGLE_MAPS_API_KEY" in r.message]
    assert len(warnings) == 1

    out = planner.plan(_prefs(), "munnar")
    assert out.feasible


def test_failing_google_provider_falls_back_per_leg_without_failing_plan(monkeypatch, data_dir, caplog):
    caplog.set_level(logging.WARNING)
    settings = _offline_settings(monkeypatch, data_dir)

    calls = []

    def flaky_post(url, headers, body):
        calls.append(body)
        if len(calls) == 1:
            raise RuntimeError("simulated upstream 503")
        return {"routes": [{"duration": "900s", "staticDuration": "600s"}]}

    provider = GoogleProvider("TEST_KEY", http_post=flaky_post)
    planner = PlannerService(
        settings, InMemoryItineraryRepository(), Router(mode="haversine"), traffic_provider=provider
    )
    out = planner.plan(_prefs(), "munnar")

    assert out.feasible
    legs = out.stored.day_routes[1].legs
    assert len(legs) >= 2
    # First leg fell back to base_minutes; later leg used mocked 900s = 15 min
    assert legs[0]["minutes"] == legs[0]["base_minutes"]
    assert legs[0]["traffic_factor"] == 1.0
    assert legs[1]["minutes"] == 15
    assert "google traffic unavailable" in caplog.text


def test_learned_provider_sets_traffic_factor_and_samples(monkeypatch, data_dir):
    settings = _offline_settings(monkeypatch, data_dir)
    base_planner = PlannerService(
        settings, InMemoryItineraryRepository(), Router(mode="haversine"), traffic_provider=OsrmProvider()
    )
    base_out = base_planner.plan(_prefs(), "munnar")
    base_visits = base_out.stored.itinerary.daily_routes[1].visits
    first_poi = base_visits[0].poi
    origin_coord = settings.start_location
    first_coord = (first_poi.location.latitude, first_poi.location.longitude)
    base_leg0 = base_out.stored.day_routes[1].legs[0]

    # 2026-11-03 is Tuesday (weekday); depart 09:00 -> hour_bucket = 8
    stats = InMemoryLegStats()
    stats.put(origin_coord, first_coord, 8, "weekday", {"ratio": 1.5, "samples": 7})
    learned = LearnedProvider(stats, OsrmProvider(), min_samples=5)

    learned_planner = PlannerService(
        settings, InMemoryItineraryRepository(), Router(mode="haversine"), traffic_provider=learned
    )
    learned_out = learned_planner.plan(_prefs(), "munnar")
    learned_legs = learned_out.stored.day_routes[1].legs

    assert learned_legs[0]["from_poi_id"] == START_ID
    assert learned_legs[0]["base_minutes"] == base_leg0["minutes"]
    assert learned_legs[0]["minutes"] == int(round(base_leg0["minutes"] * 1.5))
    assert learned_legs[0]["traffic_factor"] == round(learned_legs[0]["minutes"] / base_leg0["minutes"], 4)
    assert learned_legs[0]["traffic_samples"] == 7
    # Legs without learned rows fall back with traffic_samples = None
    assert learned_legs[1]["traffic_samples"] is None
