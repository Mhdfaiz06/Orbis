"""Backend API tests for M3 GET /api/discover and capabilities discover=true."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app.main import create_app
from backend.app.observability import get_trace_store
from backend.app.signals import JsonSignalStore
from fetch_engine.sources import google_source


def _poi(poi_id: str, name: str, category: str, lat: float = 10.0889, lon: float = 77.0595, **extra):
    row = {
        "poi_id": poi_id,
        "name": name,
        "category": category,
        "description": f"{name} ({category}).",
        "latitude": lat,
        "longitude": lon,
        "visit_duration_minutes": 60,
        "entry_cost": 0,
        "indoor": category in {"museum", "shopping", "religious"},
        "outdoor": category not in {"museum", "shopping", "religious"},
    }
    row.update(extra)
    return row


def _build_discover_client(tmp_path: Path, monkeypatch, pois: list[dict], signals: list[dict] | None = None):
    (tmp_path / "munnar_pois.json").write_text(json.dumps(pois), encoding="utf-8")
    if signals:
        store = JsonSignalStore(tmp_path / "signals_snapshot.json")
        for s in signals:
            store.upsert(s)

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
    return TestClient(create_app())


def _sample_catalog():
    pois = [_poi(f"munnar_{i:03d}", f"Waterfall Spot {i}", "nature") for i in range(1, 15)]
    pois += [
        _poi("munnar_020", "KDHP Tea Museum", "museum", description="Historic tea processing museum"),
        _poi("munnar_021", "Top Station", "viewpoint", description="Scenic mountain viewpoint"),
        _poi("munnar_022", "Chinnar Reserve", "wildlife", description="Wildlife sanctuary"),
        _poi("munnar_023", "Spice Bazaar", "shopping", description="Local spice market"),
        _poi("munnar_024", "Munnar Park", "leisure", description="Family park and garden"),
        _poi("munnar_025", "Jeep Trail", "adventure", description="Hill trekking adventure"),
    ]
    return pois


def test_discover_max_12_grounded_reasons_structured_badges_and_cold_start(tmp_path, monkeypatch):
    pois = _sample_catalog()
    signals = [
        {
            "poi_key": p["poi_id"],
            "source": "google",
            "rating": 4.4,
            "rating_count": 1200,
            "season_note": "Clear winter weather in Dec",
            "season": [{"month": 12, "hazard": 0.12, "hazard_level": "low", "demand_index": 0.9, "source": "web"}],
        }
        for p in pois[:6]
    ]
    with _build_discover_client(tmp_path, monkeypatch, pois, signals) as client:
        resp = client.get("/api/discover?region=munnar&month=12")
        assert resp.status_code == 200, resp.text
        cards = resp.json()
        assert 1 <= len(cards) <= 12
        for card in cards:
            assert set(card["poi"].keys()) == {"poi_id", "name", "category", "lat", "lon"}
            assert isinstance(card["score"], float)
            assert len(card["reasons"]) >= 1
            assert card["source"] in {"trending", "internet", "similar"}
            assert card["in_trip"] is False
            for badge in card["badges"]:
                assert set(badge.keys()) == {"kind", "text", "level"}
                assert badge["level"] in {"ok", "warn", "danger"}

        # Empty place_stats cold start still returns cards and capabilities reports discover=true.
        caps = client.get("/api/capabilities").json()["features"]
        assert caps["discover"] is True


def test_discover_excludes_hazard_blocked_and_seasonally_closed_places(tmp_path, monkeypatch):
    pois = _sample_catalog()[:6] + [
        _poi("munnar_090", "Landslide Ridge", "viewpoint"),
        _poi(
            "munnar_091",
            "Eravikulam National Park",
            "nature",
            seasonal_closures=[{"from": "02-01", "to": "03-31", "reason": "Calving closure"}],
        ),
    ]
    signals = [
        {
            "poi_key": "munnar_090",
            "source": "google",
            "rating": 4.9,
            "rating_count": 9000,
            "season": [{"month": 2, "hazard": 0.92, "hazard_level": "high", "demand_index": 0.8, "source": "web"}],
        },
        {
            "poi_key": "munnar_091",
            "source": "google",
            "rating": 4.8,
            "rating_count": 12000,
            "season": [
                {"month": 2, "hazard": 0.10, "hazard_level": "low", "demand_index": 0.8, "closed": True, "source": "web"},
                {"month": 12, "hazard": 0.15, "hazard_level": "low", "demand_index": 0.95, "closed": False, "source": "web"},
            ],
        },
    ]
    with _build_discover_client(tmp_path, monkeypatch, pois, signals) as client:
        feb_ids = {c["poi"]["poi_id"] for c in client.get("/api/discover?region=munnar&month=2").json()}
        assert "munnar_090" not in feb_ids
        assert "munnar_091" not in feb_ids

        dec_ids = {c["poi"]["poi_id"] for c in client.get("/api/discover?region=munnar&month=12").json()}
        assert "munnar_091" in dec_ids


def test_discover_exploration_slot_mmr_diversity_and_determinism(tmp_path, monkeypatch):
    pois = _sample_catalog()
    signals = [
        # High rating, ZERO views -> prime hidden gem for exploration slot (index 4 & 9).
        {"poi_key": "munnar_021", "source": "google", "rating": 4.9, "rating_count": 8000},
        {"poi_key": "munnar_022", "source": "google", "rating": 4.8, "rating_count": 5000},
    ]
    with _build_discover_client(tmp_path, monkeypatch, pois, signals) as client:
        # Mark top nature spots as popular/trending on Orbis so exploration picks an unvisited high-R spot.
        client.app.state.events.replace_stats(
            {
                "place_stats": [
                    {
                        "poi_key": f"munnar_{i:03d}",
                        "month": "2026-12-01",
                        "adds": 20.0 - i,
                        "visits": 15.0,
                        "removes": 0.0,
                        "skips": 0.0,
                    }
                    for i in range(1, 10)
                ]
            },
            {"ran_at": "2026-12-11T10:00:00"},
        )
        first = client.get("/api/discover?region=munnar&month=12").json()
        second = client.get("/api/discover?region=munnar&month=12").json()
        assert first == second  # deterministic order
        assert len(first) == 12

        # 5th card (index 4) and 10th card (index 9) are the exploration slots flagged source="internet".
        assert first[4]["source"] == "internet"
        assert first[4]["poi"]["poi_id"] in {"munnar_021", "munnar_022"}
        assert first[4]["hidden_gem"] is True
        assert first[9]["source"] == "internet"
        assert first[9]["hidden_gem"] is True

        # MMR variety ensures 12 cards are not all waterfalls/nature.
        categories = [c["poi"]["category"] for c in first]
        assert categories.count("nature") < 12
        assert len(set(categories)) >= 4


def test_discover_interests_narrows_categories(tmp_path, monkeypatch):
    pois = _sample_catalog()
    with _build_discover_client(tmp_path, monkeypatch, pois) as client:
        cards = client.get("/api/discover?region=munnar&month=12&interests=tea,museum").json()
        cats = {c["poi"]["category"] for c in cards}
        assert "museum" in cats
        assert not (cats & {"wildlife", "shopping", "adventure"})


def test_discover_itinerary_exclusion_inferred_region_and_covisits(tmp_path, monkeypatch):
    pois = [
        _poi("munnar_001", "Tea Garden", "nature", lat=10.09, lon=77.06, description="tea estate"),
        _poi("munnar_002", "KDHP Tea Museum", "museum", lat=10.088, lon=77.062, description="tea museum"),
        _poi("munnar_003", "Top Station", "viewpoint", lat=10.12, lon=77.24, description="viewpoint"),
        _poi("munnar_004", "Echo Point", "nature", lat=10.12, lon=77.19, description="lake echo"),
        _poi("munnar_005", "Spice Market", "shopping", lat=10.085, lon=77.06, description="spices"),
        _poi("munnar_006", "Blossom Park", "leisure", lat=10.08, lon=77.058, description="garden"),
    ]
    with _build_discover_client(tmp_path, monkeypatch, pois) as client:
        plan_resp = client.post(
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
                    "interests": ["tea", "nature"],
                    "preferred_categories": ["nature", "museum"],
                    "must_visit": ["Tea Garden"],
                    "group_size": 2,
                    "accessibility_required": False,
                    "weather_condition": "clear",
                },
            },
        )
        assert plan_resp.status_code == 200, plan_resp.text
        itinerary = plan_resp.json()["itinerary"]
        it_id = itinerary["itinerary_id"]
        in_trip = {v["poi_id"] for d in itinerary["days"] for v in d["visits"]}
        anchor = next(iter(in_trip))

        partner = next(p["poi_id"] for p in pois if p["poi_id"] not in in_trip)
        a, b = sorted((anchor, partner))
        client.app.state.events.replace_stats(
            {"co_visits": [{"poi_a": a, "poi_b": b, "count": 9.0, "updated_at": "2026-12-11T10:00:00"}]},
            {"ran_at": "2026-12-11T10:00:00"},
        )

        # Calling without region/month (exactly how shared/runtimeApi.ts calls it) derives both from itinerary.
        disc_resp = client.get(f"/api/discover?itinerary_id={it_id}")
        assert disc_resp.status_code == 200, disc_resp.text
        cards = disc_resp.json()
        returned_ids = {c["poi"]["poi_id"] for c in cards}
        assert not (returned_ids & in_trip)
        partner_card = next((c for c in cards if c["poi"]["poi_id"] == partner), None)
        assert partner_card is not None
        assert partner_card["source"] == "similar"
        assert any("paired" in r.lower() for r in partner_card["reasons"])


def test_discover_unknown_region_invalid_month_and_zero_network_calls(tmp_path, monkeypatch):
    import httpx

    def boom(*args, **kwargs):
        raise AssertionError("Discover endpoint must never make network calls")

    monkeypatch.setattr(httpx, "get", boom)
    monkeypatch.setattr(httpx, "post", boom)
    monkeypatch.setattr(google_source, "fetch_place_details", boom)

    pois = _sample_catalog()[:6]
    with _build_discover_client(tmp_path, monkeypatch, pois) as client:
        r_unknown = client.get("/api/discover?region=atlantis&month=12")
        assert r_unknown.status_code == 404
        assert r_unknown.json()["error"]["code"] == "not_found"

        r_bad_it = client.get("/api/discover?itinerary_id=missing_trip")
        assert r_bad_it.status_code == 404
        assert r_bad_it.json()["error"]["code"] == "not_found"

        assert client.get("/api/discover?region=munnar&month=0").status_code == 422
        assert client.get("/api/discover?region=munnar&month=13").status_code == 422

        ok = client.get("/api/discover?region=munnar&month=12")
        assert ok.status_code == 200
        assert len(ok.json()) == 6


def test_discover_real_munnar_snapshot_offline_exclusions_and_variety(monkeypatch):
    import httpx
    from backend.app.config import REPO_ROOT

    def boom(*args, **kwargs):
        raise AssertionError("Offline Munnar Discover must never hit the network")

    monkeypatch.setattr(httpx, "get", boom)
    monkeypatch.setattr(httpx, "post", boom)
    monkeypatch.delenv("GOOGLE_PLACES_API_KEY", raising=False)
    monkeypatch.setenv("ITINERARY_STORE", "memory")
    monkeypatch.setenv("RECOMMENDER_MODE", "canned")
    monkeypatch.setenv("ORBIS_DATA_DIR", str(REPO_ROOT / "data"))
    monkeypatch.delenv("POI_DATA_FILE", raising=False)
    monkeypatch.setenv("MONITOR_AUTORUN", "false")
    get_trace_store().clear()

    with TestClient(create_app()) as client:
        dec = client.get("/api/discover?region=munnar&month=12").json()
        assert len(dec) == 12
        assert len({c["poi"]["poi_id"] for c in dec}) == 12
        assert len({c["poi"]["category"] for c in dec}) >= 4
        assert dec[4]["source"] == "internet" and dec[4]["hidden_gem"] is True
        assert dec[9]["source"] == "internet" and dec[9]["hidden_gem"] is True
        assert all(c["reasons"] and c["badges"] for c in dec)

        # February calving closure excludes Eravikulam National Park (munnar_030).
        feb_ids = {c["poi"]["poi_id"] for c in client.get("/api/discover?region=munnar&month=2").json()}
        assert "munnar_030" not in feb_ids

        # July monsoon excludes hard-hazard (>=0.85) outdoor POIs.
        jul = client.get("/api/discover?region=munnar&month=7").json()
        assert len(jul) == 12
        assert not any(
            b["kind"] == "hazard" and b["level"] == "danger"
            for c in jul
            for b in c["badges"]
        )
