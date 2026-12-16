"""Integration tests ensuring planning runs offline from cached signals without network calls (M1)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app.main import create_app
from backend.app.observability import get_trace_store
from backend.app.signals import JsonSignalStore
from fetch_engine.sources import google_source

REPO_ROOT = Path(__file__).resolve().parents[2]
POI_FIXTURE = REPO_ROOT / "tests" / "fixtures" / "pois_fixture.json"


def test_app_attaches_offline_signal_store_and_plans_without_google_calls(tmp_path, monkeypatch):
    shutil.copy(POI_FIXTURE, tmp_path / "munnar_pois.json")
    pois = json.loads(POI_FIXTURE.read_text(encoding="utf-8"))
    first_id = pois[0]["poi_id"]

    snap_store = JsonSignalStore(tmp_path / "signals_snapshot.json")
    snap_store.upsert({
        "poi_key": first_id,
        "source": "google",
        "rating": 4.6,
        "rating_count": 4200,
        "price_level": 1,
        "season_note": "Best Dec-Feb",
    })

    def fail_google(*args, **kwargs):
        raise AssertionError("Google Places API must never be called inside a plan request")

    monkeypatch.setattr(google_source, "fetch_place_details", fail_google)
    monkeypatch.delenv("GOOGLE_PLACES_API_KEY", raising=False)
    monkeypatch.setenv("ITINERARY_STORE", "memory")
    monkeypatch.setenv("RECOMMENDER_MODE", "canned")
    monkeypatch.setenv("WEATHER_MODE", "mock")
    monkeypatch.setenv("ROUTING_MODE", "haversine")
    monkeypatch.setenv("ORBIS_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("POI_DATA_FILE", raising=False)
    monkeypatch.setenv("MONITOR_AUTORUN", "false")
    monkeypatch.setenv("ALNS_ITERATIONS", "20")
    get_trace_store().clear()

    with TestClient(create_app()) as client:
        signals = client.app.state.signals
        assert isinstance(signals, JsonSignalStore)
        cached = signals.get(first_id)
        assert cached is not None
        assert cached["rating"] == 4.6
        assert cached["stale"] is False

        resp = client.post(
            "/api/plan",
            json={
                "region": "munnar",
                "preferences": {
                    "destination": "Munnar",
                    "start_date": "2026-12-20",
                    "number_of_days": 1,
                    "budget": 5000,
                    "currency": "INR",
                    "daily_start_time": "09:00",
                    "daily_end_time": "17:00",
                    "travel_mode": "driving",
                    "interests": ["nature", "tea"],
                    "preferred_categories": ["nature", "viewpoint", "museum"],
                    "must_visit": [],
                    "group_size": 2,
                    "accessibility_required": False,
                    "weather_condition": "clear",
                },
            },
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["itinerary"]["itinerary_id"]
        assert len(data["recommended"]) > 0


def test_planner_passes_app_signals_and_place_stats_and_survives_missing_stats(tmp_path, monkeypatch):
    shutil.copy(POI_FIXTURE, tmp_path / "munnar_pois.json")
    pois = json.loads(POI_FIXTURE.read_text(encoding="utf-8"))
    target_id = pois[0]["poi_id"]

    snap_store = JsonSignalStore(tmp_path / "signals_snapshot.json")
    snap_store.upsert({
        "poi_key": target_id,
        "source": "google",
        "rating": 4.7,
        "rating_count": 3200,
    })

    monkeypatch.delenv("GOOGLE_PLACES_API_KEY", raising=False)
    monkeypatch.setenv("ITINERARY_STORE", "memory")
    monkeypatch.setenv("RECOMMENDER_MODE", "canned")
    monkeypatch.setenv("WEATHER_MODE", "mock")
    monkeypatch.setenv("ROUTING_MODE", "haversine")
    monkeypatch.setenv("ORBIS_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("POI_DATA_FILE", raising=False)
    monkeypatch.setenv("MONITOR_AUTORUN", "false")
    monkeypatch.setenv("ALNS_ITERATIONS", "20")
    get_trace_store().clear()

    with TestClient(create_app()) as client:
        client.app.state.events.replace_stats(
            {
                "place_stats": [
                    {
                        "poi_key": target_id,
                        "month": "2026-12-01",
                        "adds": 8.0,
                        "visits": 19.0,
                        "removes": 0.0,
                        "skips": 0.0,
                    }
                ]
            },
            {"ran_at": "2026-12-11T10:00:00"},
        )

        captured: list[tuple[object, object]] = []
        import backend.app.services.planner as planner_mod

        real_select = planner_mod.select

        def spy_select(*args, **kwargs):
            captured.append((kwargs.get("signal_store"), kwargs.get("place_stats")))
            return real_select(*args, **kwargs)

        monkeypatch.setattr(planner_mod, "select", spy_select)

        body = {
            "region": "munnar",
            "preferences": {
                "destination": "Munnar",
                "start_date": "2026-12-20",
                "number_of_days": 1,
                "budget": 5000,
                "currency": "INR",
                "daily_start_time": "09:00",
                "daily_end_time": "17:00",
                "travel_mode": "driving",
                "interests": ["nature", "tea"],
                "preferred_categories": ["nature", "viewpoint", "museum"],
                "must_visit": [],
                "group_size": 2,
                "accessibility_required": False,
                "weather_condition": "clear",
            },
        }
        resp = client.post("/api/plan", json=body)
        assert resp.status_code == 200, resp.text
        assert len(captured) == 1
        assert captured[0][0] is client.app.state.signals
        assert isinstance(captured[0][1], list) and captured[0][1][0]["poi_key"] == target_id
        rec_target = next((r for r in resp.json()["recommended"] if r["poi_id"] == target_id), None)
        assert rec_target is not None
        assert "19 learned visits" in rec_target["reason"]

        # Safe handling if signal_store is None and place_stats provider fails.
        client.app.state.planner.signal_store = None
        client.app.state.planner.place_stats_provider = lambda: (_ for _ in ()).throw(RuntimeError("db down"))
        resp_fallback = client.post("/api/plan", json=body)
        assert resp_fallback.status_code == 200, resp_fallback.text
        assert captured[1] == (None, None)
