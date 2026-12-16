"""Unit tests for Google Place Details signal fetcher and scripts/fetch_signals.py (M1 Stage 2)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from backend.app.signals import JsonSignalStore
from fetch_engine.config import ConfigError
from fetch_engine.sources.google_source import (
    SIGNAL_FIELD_MASK,
    fetch_place_details,
    parse_place_signal_payload,
)
from scripts.fetch_signals import main as fetch_signals_main
from scripts.fetch_signals import run_fetch_signals


class _FakePlacesClient:
    def __init__(self, responses: dict[str, object]) -> None:
        self._responses = responses
        self.calls: list[str] = []

    def details(self, place_id: str):
        self.calls.append(place_id)
        item = self._responses[place_id]
        if isinstance(item, Exception):
            raise item
        return item


def test_fetch_place_details_uses_required_field_mask_and_parses_fields():
    captured: list[tuple[str, dict[str, str]]] = []

    def fake_get(url: str, headers: dict[str, str]):
        captured.append((url, headers))
        return {
            "rating": 4.6,
            "userRatingCount": 12400,
            "priceLevel": "PRICE_LEVEL_INEXPENSIVE",
        }

    out = fetch_place_details("ChIJ123", api_key="test-key", http_get=fake_get)
    assert out == {"rating": 4.6, "rating_count": 12400, "price_level": 1}
    assert len(captured) == 1
    assert captured[0][0].endswith("/ChIJ123")
    assert captured[0][1]["X-Goog-FieldMask"] == SIGNAL_FIELD_MASK


def test_parse_place_signal_payload_keeps_missing_none_and_rejects_invalid():
    assert parse_place_signal_payload({}) == {
        "rating": None,
        "rating_count": None,
        "price_level": None,
    }
    assert parse_place_signal_payload({"rating": 4.2}) == {
        "rating": 4.2,
        "rating_count": None,
        "price_level": None,
    }

    for bad in (
        "not-a-dict",
        {"rating": 5.5},
        {"rating": -0.1},
        {"rating": True},
        {"userRatingCount": -1},
        {"userRatingCount": "100"},
        {"priceLevel": "PRICE_LEVEL_BOGUS"},
        {"priceLevel": 9},
    ):
        with pytest.raises(ValueError):
            parse_place_signal_payload(bad)


def test_fetch_place_details_requires_key_when_no_http_mock(monkeypatch):
    monkeypatch.delenv("GOOGLE_PLACES_API_KEY", raising=False)
    with pytest.raises(ConfigError):
        fetch_place_details("ChIJ123")


def test_run_fetch_signals_writes_eligible_skips_missing_and_respects_max(tmp_path):
    now = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)
    snap_path = tmp_path / "signals_snapshot.json"
    sleeps: list[float] = []

    pois = [
        {"poi_key": "osm:node/1", "poi_id": "munnar_001", "name": "Tea Museum", "google_place_id": "gp_1"},
        {"poi_key": "osm:node/2", "poi_id": "munnar_002", "name": "Unnamed Trail", "google_place_id": None},
        {"poi_id": "munnar_003", "name": "Echo Point", "google_place_id": "gp_3"},
        {"poi_key": "osm:node/4", "name": "Missing GP", "google_place_id": "   "},
        {"poi_key": "osm:node/5", "name": "Eravikulam", "google_place_id": "gp_5"},
    ]
    fake_client = _FakePlacesClient({
        "gp_1": {"rating": 4.5, "userRatingCount": 3100, "priceLevel": "PRICE_LEVEL_INEXPENSIVE"},
        "gp_3": {"rating": 4.3},
        "gp_5": {"rating": 4.7, "userRatingCount": 8900},
    })

    summary = run_fetch_signals(
        "munnar",
        pois=pois,
        snapshot_path=snap_path,
        places_client=fake_client,
        max_calls=2,
        sleep_s=0.25,
        ttl_days=30,
        clock=lambda: now,
        sleeper=sleeps.append,
    )

    assert summary["total_pois"] == 5
    assert summary["eligible_with_google_place_id"] == 3
    assert summary["selected_for_fetch"] == 2
    assert summary["skipped_no_google_place_id"] == 2
    assert summary["written"] == 2
    assert summary["errors"] == 0
    assert fake_client.calls == ["gp_1", "gp_3"]
    assert sleeps == [0.25]

    store = JsonSignalStore(snap_path, clock=lambda: now)
    r1 = store.get("osm:node/1")
    assert r1 is not None
    assert r1["poi_id"] == "munnar_001"
    assert r1["rating"] == 4.5
    assert r1["rating_count"] == 3100
    assert r1["price_level"] == 1
    assert r1["stale"] is False
    assert r1["expires_at"] == (now + timedelta(days=30)).isoformat(timespec="seconds")

    # Fallback poi_id lookup works cleanly too.
    assert store.get("munnar_001")["poi_key"] == "osm:node/1"

    r3 = store.get("munnar_003")
    assert r3 is not None
    assert r3["rating"] == 4.3
    assert r3["rating_count"] is None
    assert r3["price_level"] is None
    assert store.get("osm:node/5") is None


def test_run_fetch_signals_handles_invalid_and_failed_responses_safely(tmp_path):
    now = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)
    snap_path = tmp_path / "signals_snapshot.json"
    pois = [
        {"poi_key": "osm:bad", "name": "Bad Rating", "google_place_id": "gp_bad"},
        {"poi_key": "osm:err", "name": "Network Err", "google_place_id": "gp_err"},
        {"poi_key": "osm:ok", "name": "Valid Place", "google_place_id": "gp_ok"},
    ]
    fake_client = _FakePlacesClient({
        "gp_bad": {"rating": 9.9, "userRatingCount": 10},
        "gp_err": RuntimeError("temporary failure"),
        "gp_ok": {"rating": 4.1, "userRatingCount": 120},
    })

    summary = run_fetch_signals(
        "munnar",
        pois=pois,
        snapshot_path=snap_path,
        places_client=fake_client,
        sleep_s=0.0,
        clock=lambda: now,
    )

    assert summary["written"] == 1
    assert summary["errors"] == 2
    store = JsonSignalStore(snap_path, clock=lambda: now)
    assert store.get("osm:bad") is None
    assert store.get("osm:err") is None
    assert store.get("osm:ok")["rating"] == 4.1


def test_dry_run_makes_no_network_calls_or_writes(tmp_path, monkeypatch, capsys):
    import httpx

    def boom(*args, **kwargs):
        raise AssertionError("Dry run must not touch the network")

    monkeypatch.setattr(httpx, "get", boom)
    monkeypatch.setattr(httpx, "post", boom)

    pois_file = tmp_path / "pois.json"
    pois_file.write_text(
        '[{"poi_key":"osm:1","name":"Tea Museum","google_place_id":"gp_1"},'
        '{"poi_id":"munnar_002","name":"Viewpoint"}]',
        encoding="utf-8",
    )
    snap_path = tmp_path / "signals_snapshot.json"

    rc = fetch_signals_main([
        "--region", "munnar",
        "--pois", str(pois_file),
        "--snapshot", str(snap_path),
        "--dry-run",
    ])
    out = capsys.readouterr().out
    assert rc == 0
    assert not snap_path.exists()
    assert "with_google_place_id=1" in out
    assert "skipped=1" in out
    assert "would fetch: osm:1 (Tea Museum) -> gp_1" in out


def test_offline_match_then_place_details_after_season_preserves_season_note_and_expires(tmp_path, monkeypatch):
    import json
    from backend.app.services.poi_repository import load_region_pois
    from fetch_engine.export import to_recommender_json, write_json
    from fetch_engine.models import POI
    from fetch_engine.sources.google_match import match_pois_to_google
    from scripts.fetch_signals import populate_season_signals

    data_dir = tmp_path / "data"
    (data_dir / "climate").mkdir(parents=True)
    climate_src = Path(__file__).resolve().parents[2] / "data" / "climate" / "munnar.json"
    (data_dir / "climate" / "munnar.json").write_text(climate_src.read_text(encoding="utf-8"), encoding="utf-8")

    exported = to_recommender_json(
        [
            POI(
                name="Eravikulam National Park",
                latitude=10.1912,
                longitude=77.0587,
                sources=["osm"],
                osm_id="node/30",
                category="wildlife_reserve",
            ),
            POI(
                name="Temple",
                latitude=10.0774,
                longitude=77.0583,
                sources=["osm"],
                osm_id="node/99",
                category="worship_site",
            ),
        ],
        "munnar",
        include_ids=True,
    )
    matched, match_report = match_pois_to_google(
        exported,
        search_fn=lambda poi: [
            {
                "id": "ChIJ_eravikulam",
                "displayName": {"text": "Eravikulam National Park"},
                "location": {"latitude": poi["latitude"], "longitude": poi["longitude"]},
            }
        ],
        dry_run=False,
    )
    assert len(match_report["proposed"]) == 1
    assert len(match_report["skipped_generic"]) == 1
    write_json(matched, data_dir / "munnar_pois.json")

    loaded = load_region_pois("munnar", data_dir)
    snap_path = data_dir / "signals_snapshot.json"
    clock_now = [datetime(2026, 12, 11, 10, 0, tzinfo=timezone.utc)]

    # Step 1: season populated first (source="web", sets season + season_note).
    populate_season_signals(
        "munnar",
        pois=loaded,
        data_dir=data_dir,
        snapshot_path=snap_path,
        clock=lambda: clock_now[0],
    )
    # Step 2: mocked Google Place Details runs second (source="google", no season_note).
    fake_client = _FakePlacesClient({
        "ChIJ_eravikulam": {
            "rating": 4.6,
            "userRatingCount": 12400,
            "priceLevel": "PRICE_LEVEL_INEXPENSIVE",
        }
    })
    summary = run_fetch_signals(
        "munnar",
        pois=loaded,
        snapshot_path=snap_path,
        places_client=fake_client,
        sleep_s=0.0,
        ttl_days=30,
        clock=lambda: clock_now[0],
    )
    assert summary["eligible_with_google_place_id"] == 1
    assert summary["skipped_no_google_place_id"] == 1
    assert summary["written"] == 1

    store = JsonSignalStore(snap_path, clock=lambda: clock_now[0])
    sig = store.get("osm:node/30")
    assert sig is not None
    assert sig["source"] == "google"
    assert sig["rating"] == 4.6
    assert sig["rating_count"] == 12400
    assert sig["price_level"] == 1
    assert len(sig["season"]) == 12
    assert sig["season_note"]  # preserved from earlier 'web' season row
    assert sig["stale"] is False

    # Unresolved generic POI keeps season data cleanly with None Google ratings.
    temple_sig = store.get("osm:node/99")
    assert temple_sig is not None
    assert temple_sig["rating"] is None
    assert temple_sig["rating_count"] is None

    # Advance past 30-day expiry -> stale=True while keeping cached values offline.
    clock_now[0] = clock_now[0] + timedelta(days=31)
    expired = store.get("osm:node/30")
    assert expired is not None and expired["stale"] is True
    assert expired["rating"] == 4.6
    bulk = store.load_all()
    assert bulk["osm:node/30"]["stale"] is True
    assert json.loads(snap_path.read_text(encoding="utf-8"))["signals"]["osm:node/30"]["rating"] == 4.6


def test_matching_and_fetch_signals_share_places_daily_cap_across_runs(tmp_path, monkeypatch):
    import json
    from scripts.match_google_places import run_match_cli

    now = datetime.now(timezone.utc)
    usage_file = tmp_path / "places_daily_usage.json"
    monkeypatch.setenv("PLACES_DAILY_CAP", "3")
    monkeypatch.setenv("PLACES_USAGE_FILE", str(usage_file))

    pois = [
        {"poi_key": "osm:1", "poi_id": "munnar_001", "name": "Eravikulam National Park", "latitude": 10.19, "longitude": 77.05},
        {"poi_key": "osm:2", "poi_id": "munnar_002", "name": "KDHP Tea Museum", "latitude": 10.09, "longitude": 77.06},
        {"poi_key": "osm:3", "poi_id": "munnar_003", "name": "Mattupetty Dam", "latitude": 10.10, "longitude": 77.12, "google_place_id": "ChIJ_3"},
        {"poi_key": "osm:4", "poi_id": "munnar_004", "name": "Top Station", "latitude": 10.12, "longitude": 77.24, "google_place_id": "ChIJ_4"},
    ]
    pois_file = tmp_path / "munnar_pois.json"
    pois_file.write_text(json.dumps(pois, indent=2), encoding="utf-8")
    snap_path = tmp_path / "signals_snapshot.json"

    # Dry-run of fetch_signals consumes zero quota even with eligible POIs.
    dry = run_fetch_signals(
        "munnar",
        pois_path=pois_file,
        snapshot_path=snap_path,
        dry_run=True,
        clock=lambda: now,
    )
    assert dry["selected_for_fetch"] == 2
    assert dry["daily_cap"]["used"] == 0
    assert not usage_file.exists()

    # Matching consumes 2 of the 3 daily slots.
    _, match_report, _ = run_match_cli(
        region="munnar",
        pois_path=pois_file,
        dry_run=False,
        max_queries=10,
        sleep_s=0.0,
        today=lambda: now.date(),
        search_fn=lambda poi: [{
            "id": f"ChIJ_{poi['poi_id']}",
            "displayName": {"text": poi["name"]},
            "location": {"latitude": poi["latitude"], "longitude": poi["longitude"]},
        }],
    )
    assert match_report["queries_run"] == 2
    assert match_report["daily_cap"]["used"] == 2

    # fetch_signals reads the updated POIs (4 eligible) but shares the same daily cap (only 1 slot left).
    fake_client = _FakePlacesClient({
        "ChIJ_3": {"rating": 4.4, "userRatingCount": 500},
        "ChIJ_4": {"rating": 4.7, "userRatingCount": 900},
        "ChIJ_munnar_001": {"rating": 4.6, "userRatingCount": 1200},
        "ChIJ_munnar_002": {"rating": 4.5, "userRatingCount": 800},
    })
    fetch_summary = run_fetch_signals(
        "munnar",
        pois_path=pois_file,
        snapshot_path=snap_path,
        places_client=fake_client,
        max_calls=10,
        sleep_s=0.0,
        clock=lambda: now,
    )
    assert fetch_summary["written"] == 1
    assert fetch_summary["daily_cap_reached"] is True
    assert fetch_summary["daily_cap"] == {"counter": "google_places", "used": 3, "limit": 3, "left": 0}
    assert fake_client.calls == ["ChIJ_munnar_001"]

    # Repeated CLI run on the same day cannot bypass PLACES_DAILY_CAP (even without --dry-run and no API key needed because cap blocks first).
    rc = fetch_signals_main([
        "--region", "munnar",
        "--pois", str(pois_file),
        "--snapshot", str(snap_path),
        "--usage-file", str(usage_file),
    ])
    assert rc == 0
    assert fake_client.calls == ["ChIJ_munnar_001"]
