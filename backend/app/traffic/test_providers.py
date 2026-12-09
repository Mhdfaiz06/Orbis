"""Offline unit tests for traffic-aware travel time providers and leg re-timing."""
from __future__ import annotations

import logging
from datetime import datetime

import pytest

from backend.app.traffic.ports import InMemoryLegStats
from backend.app.traffic.providers import (
    ROUTES_URL,
    GoogleProvider,
    LearnedProvider,
    OsrmProvider,
    SimProvider,
    make_provider,
    retime_legs,
)


def test_osrm_provider_keeps_base_minutes():
    provider = OsrmProvider()
    assert provider.name == "osrm"
    assert provider.minutes((10.0, 77.0), (10.1, 77.1), datetime(2026, 12, 18, 9, 0), 14.5) == 14.5


def test_sim_traffic_window():
    p = SimProvider([(datetime(2026, 12, 18, 10), datetime(2026, 12, 18, 13), 1.6)])
    assert p.minutes((0, 0), (1, 1), datetime(2026, 12, 18, 10, 0), 10) == 16
    assert p.minutes((0, 0), (1, 1), datetime(2026, 12, 18, 11, 0), 10) == 16
    assert p.minutes((0, 0), (1, 1), datetime(2026, 12, 18, 13, 0), 10) == 10
    assert p.minutes((0, 0), (1, 1), datetime(2026, 12, 18, 14, 0), 10) == 10


def test_sim_slowest_overlapping_window_wins_and_empty_defaults_to_one():
    p = SimProvider(
        [
            (datetime(2026, 12, 18, 9, 0), datetime(2026, 12, 18, 12, 0), 1.3),
            (datetime(2026, 12, 18, 10, 0), datetime(2026, 12, 18, 11, 0), 2.0),
        ]
    )
    assert p.minutes((0, 0), (1, 1), datetime(2026, 12, 18, 10, 30), 10) == 20
    assert p.minutes((0, 0), (1, 1), datetime(2026, 12, 18, 11, 30), 10) == 13
    assert SimProvider().minutes((0, 0), (1, 1), datetime(2026, 12, 18, 10, 0), 12) == 12


def test_google_ok_cache_and_ist_to_utc():
    seen = []

    def ok(url, headers, body):
        seen.append((url, headers, body))
        return {"routes": [{"duration": "1200s", "staticDuration": "900s"}]}

    g = GoogleProvider("KEY", ok)
    assert g.minutes((10, 77), (10.1, 77.1), datetime(2030, 1, 1, 9, 0), 15) == 20.0
    assert g.minutes((10, 77), (10.1, 77.1), datetime(2030, 1, 1, 9, 5), 15) == 20.0
    assert len(seen) == 1
    # Next 15-minute bucket misses cache
    assert g.minutes((10, 77), (10.1, 77.1), datetime(2030, 1, 1, 9, 15), 15) == 20.0
    assert len(seen) == 2

    url, headers, body = seen[0]
    assert url == ROUTES_URL
    assert headers["X-Goog-Api-Key"] == "KEY"
    assert headers["X-Goog-FieldMask"] == "routes.duration,routes.staticDuration"
    assert body["routingPreference"] == "TRAFFIC_AWARE"
    assert body["travelMode"] == "DRIVE"
    assert body["departureTime"] == "2030-01-01T03:30:00Z"


def test_google_fallbacks_and_make_provider(caplog):
    def boom(*_args):
        raise RuntimeError("quota")

    with caplog.at_level(logging.WARNING):
        assert GoogleProvider("K", boom).minutes((0, 0), (1, 1), datetime(2030, 1, 1), 15) == 15
    assert "google traffic unavailable" in caplog.text

    caplog.clear()
    called = []
    with caplog.at_level(logging.WARNING):
        assert (
            GoogleProvider("", lambda *a: called.append(a) or {}).minutes(
                (0, 0), (1, 1), datetime(2030, 1, 1), 12
            )
            == 12
        )
    assert called == []
    assert "google traffic unavailable" in caplog.text

    with caplog.at_level(logging.WARNING):
        assert (
            GoogleProvider("K", lambda *_: {"routes": []}).minutes(
                (0, 0), (1, 1), datetime(2030, 1, 1), 18
            )
            == 18
        )

    assert make_provider("google", api_key="").name == "osrm"
    assert make_provider("google", api_key="KEY", http_post=boom).name == "google"
    assert make_provider("sim", sim_windows=[]).name == "sim"
    assert make_provider("osrm").name == "osrm"
    with pytest.raises(ValueError):
        make_provider("invalid")


def test_retime_chain():
    legs = [
        {"from_poi_id": "a", "to_poi_id": "b", "minutes": 10, "km": 5},
        {"from_poi_id": "b", "to_poi_id": "c", "minutes": 10, "km": 5},
    ]
    p = SimProvider([(datetime(2026, 1, 1, 9, 0), datetime(2026, 1, 1, 9, 10), 2.0)])
    r = retime_legs(legs, {"a": (0, 0), "b": (0, 0), "c": (0, 0)}, datetime(2026, 1, 1, 9, 0), p)
    assert [x["minutes"] for x in r] == [20, 10]
    assert [x["base_minutes"] for x in r] == [10, 10]
    assert [x["traffic_factor"] for x in r] == [2.0, 1.0]
    assert all(isinstance(x["minutes"], int) for x in r)


def test_learned_provider_threshold_buckets_and_factory():
    stats = InMemoryLegStats()
    a, b = (10.0, 77.0), (10.1, 77.1)
    # 2026-12-18 is Friday (weekday); 09:30 -> hour_bucket 8
    stats.put(a, b, 8, "weekday", {"ratio": 1.5, "samples": 4})
    # 2026-12-19 is Saturday (weekend); 10:15 -> hour_bucket 10
    stats.put(a, b, 10, "weekend", {"ratio": 1.5, "samples": 5})

    p = LearnedProvider(stats, OsrmProvider(), min_samples=5)
    assert p.name == "learned"

    # Fewer than 5 samples falls back to OSRM
    assert p.minutes(a, b, datetime(2026, 12, 18, 9, 30), 20.0) == 20.0
    assert p.last_samples is None

    # 5 samples at ratio 1.5 returns base * 1.5
    assert p.minutes(a, b, datetime(2026, 12, 19, 10, 15), 20.0) == 30.0
    assert p.last_samples == 5

    # Factory works with osrm as fallback
    empty_factory = make_provider("learned")
    assert empty_factory.name == "learned"
    assert empty_factory.minutes(a, b, datetime(2026, 12, 19, 10, 15), 14.0) == 14.0

    seeded_factory = make_provider("learned", stats=stats)
    assert seeded_factory.minutes(a, b, datetime(2026, 12, 19, 10, 15), 20.0) == 30.0
    assert seeded_factory.last_samples == 5
