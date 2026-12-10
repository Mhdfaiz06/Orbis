"""Adapter connecting the evaluation harness to the FastAPI backend via TestClient."""

from __future__ import annotations

import os
from contextlib import contextmanager
from pathlib import Path
from datetime import datetime
from typing import Any, Iterator

from fastapi.testclient import TestClient

from backend.app.api.routes import itinerary_out
from backend.app.main import create_app
from recommender.models import UserPreferences

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_POI_FILE = REPO_ROOT / "recommender" / "data" / "pois.json"

# Deterministic rotation of Munnar trip profiles across trials so `make_plan(i)`
# exercises varied interests, categories, trip lengths, budgets, and start dates.
_TRIAL_PROFILES: list[dict[str, Any]] = [
    {
        "destination": "Munnar",
        "start_date": "2026-11-03",
        "number_of_days": 2,
        "budget": 5000,
        "currency": "INR",
        "daily_start_time": "09:00",
        "daily_end_time": "18:00",
        "travel_mode": "driving",
        "interests": ["nature", "tea", "photography"],
        "preferred_categories": ["nature", "viewpoint", "museum"],
        "must_visit": [],
        "group_size": 2,
        "accessibility_required": False,
        "weather_condition": "clear",
    },
    {
        "destination": "Munnar",
        "start_date": "2026-11-05",
        "number_of_days": 3,
        "budget": 6000,
        "currency": "INR",
        "daily_start_time": "09:00",
        "daily_end_time": "18:00",
        "travel_mode": "driving",
        "interests": ["heritage", "museum", "history"],
        "preferred_categories": ["museum", "historical", "viewpoint"],
        "must_visit": [],
        "group_size": 2,
        "accessibility_required": False,
        "weather_condition": "clear",
    },
    {
        "destination": "Munnar",
        "start_date": "2026-11-08",
        "number_of_days": 2,
        "budget": 3000,
        "currency": "INR",
        "daily_start_time": "09:00",
        "daily_end_time": "17:30",
        "travel_mode": "driving",
        "interests": ["viewpoint", "trekking", "nature"],
        "preferred_categories": ["viewpoint", "nature"],
        "must_visit": [],
        "group_size": 4,
        "accessibility_required": False,
        "weather_condition": "cloudy",
    },
    {
        "destination": "Munnar",
        "start_date": "2026-11-12",
        "number_of_days": 3,
        "budget": 8000,
        "currency": "INR",
        "daily_start_time": "09:30",
        "daily_end_time": "18:00",
        "travel_mode": "driving",
        "interests": ["shopping", "tea", "culture"],
        "preferred_categories": ["shopping", "museum", "nature"],
        "must_visit": [],
        "group_size": 2,
        "accessibility_required": False,
        "weather_condition": "clear",
    },
    {
        "destination": "Munnar",
        "start_date": "2026-11-16",
        "number_of_days": 2,
        "budget": 4000,
        "currency": "INR",
        "daily_start_time": "09:00",
        "daily_end_time": "17:00",
        "travel_mode": "driving",
        "interests": ["nature", "wildlife", "photography"],
        "preferred_categories": ["nature", "viewpoint", "historical"],
        "must_visit": [],
        "group_size": 3,
        "accessibility_required": False,
        "weather_condition": "clear",
    },
]

# Maps itinerary_id -> (client, preferences_dict, env_config) so close_stop and
# replan_without_stop hit the exact app instance that created the plan.
TRIAL_CLOCK = datetime(2026, 11, 2, 20, 0)

_SESSIONS: dict[str, tuple[TestClient, dict[str, Any], dict[str, str]]] = {}
_CLIENTS: dict[tuple[tuple[str, str], ...], TestClient] = {}


def _resolve_poi_file(poi_data_file: str | Path | None = None) -> str | None:
    if poi_data_file is not None:
        return str(poi_data_file)
    munnar_pois = REPO_ROOT / "data" / "munnar_pois.json"
    if munnar_pois.exists():
        return None
    return str(DEFAULT_POI_FILE)


@contextmanager
def _temp_env(overrides: dict[str, str | None]) -> Iterator[None]:
    previous = {k: os.environ.get(k) for k in overrides}
    try:
        for k, v in overrides.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        yield
    finally:
        for k, v in previous.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def _env_for_trial(
    seed: int,
    alns_iterations: int,
    poi_data_file: str | Path | None = None,
) -> dict[str, str]:
    env = {
        "RECOMMENDER_MODE": "canned",
        "WEATHER_MODE": "mock",
        "ROUTING_MODE": "haversine",
        "ALNS_ITERATIONS": str(alns_iterations),
        "SCHEDULER_SEED": str(seed),
    }
    resolved_poi = _resolve_poi_file(poi_data_file)
    if resolved_poi is not None:
        env["POI_DATA_FILE"] = resolved_poi
    return env


def _get_client(env: dict[str, str]) -> TestClient:
    key = tuple(sorted(env.items()))
    client = _CLIENTS.get(key)
    if client is None:
        with _temp_env(env):
            client = TestClient(create_app())
        # The trials replay fixed November 2026 trips; plan them as of the evening before the first trip
        # (hard rule 0 rejects start dates in the past).
        client.app.state.planner.clock = lambda: TRIAL_CLOCK
        _CLIENTS[key] = client
    return client


def trial_preferences(i: int, overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    """Return deterministic trip preferences for trial `i`."""
    prefs = dict(_TRIAL_PROFILES[i % len(_TRIAL_PROFILES)])
    if overrides:
        prefs.update(overrides)
    return prefs


def make_plan(
    i: int,
    *,
    alns_iterations: int = 30,
    poi_data_file: str | Path | None = None,
    preferences_override: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a baseline itinerary for trial `i` via `POST /api/plan`."""
    env = _env_for_trial(seed=i, alns_iterations=alns_iterations, poi_data_file=poi_data_file)
    prefs = trial_preferences(i, preferences_override)
    client = _get_client(env)
    with _temp_env(env):
        resp = client.post("/api/plan", json={"preferences": prefs, "region": "munnar"})
    if resp.status_code != 200:
        raise RuntimeError(f"POST /api/plan failed for trial {i}: {resp.status_code} {resp.text}")
    body = resp.json()
    itinerary = body["itinerary"]
    _SESSIONS[itinerary["itinerary_id"]] = (client, prefs, env)
    return itinerary


def close_stop(plan: dict[str, Any], poi_id: str) -> dict[str, Any]:
    """Simulate a full-day closure of `poi_id` on `plan` via `POST /api/replan`."""
    it = plan.get("itinerary", plan)
    itinerary_id = it["itinerary_id"]
    if itinerary_id not in _SESSIONS:
        raise KeyError(f"Itinerary '{itinerary_id}' was not created by adapter.make_plan().")

    target_day = None
    for day_obj in it.get("days", []):
        if any(v.get("poi_id") == poi_id for v in day_obj.get("visits", [])):
            target_day = day_obj["day"]
            break
    if target_day is None:
        raise ValueError(f"POI '{poi_id}' is not present in itinerary '{itinerary_id}'.")

    client, _, env = _SESSIONS[itinerary_id]
    payload = {
        "itinerary_id": itinerary_id,
        "day": target_day,
        "consent": False,
        "disruption": {
            "type": "closure",
            "poi_id": poi_id,
            "start": "09:00",
            "end": "18:00",
        },
    }
    with _temp_env(env):
        resp = client.post("/api/replan", json=payload)
    if resp.status_code != 200:
        raise RuntimeError(f"POST /api/replan failed for {itinerary_id}: {resp.status_code} {resp.text}")
    return resp.json()["itinerary"]


def replan_without_stop(plan: dict[str, Any], poi_id: str) -> dict[str, Any]:
    """Build a fresh itinerary from scratch excluding `poi_id` for baseline comparison."""
    it = plan.get("itinerary", plan)
    itinerary_id = it["itinerary_id"]
    if itinerary_id not in _SESSIONS:
        raise KeyError(f"Itinerary '{itinerary_id}' was not created by adapter.make_plan().")

    client, prefs, env = _SESSIONS[itinerary_id]
    planner = client.app.state.planner
    user_prefs = UserPreferences.model_validate(prefs)
    with _temp_env(env):
        outcome = planner.plan(
            user_prefs,
            "munnar",
            exclude_ids={poi_id},
            save=False,
        )
    return itinerary_out(
        outcome.stored,
        outcome.feasible,
        outcome.violations,
        outcome.warnings,
    ).model_dump()
