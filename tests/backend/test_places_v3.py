"""Tests for M4 endpoints: GET /api/places/search, POST /api/places/import, GET /api/places/{poi_key}/insights."""

from __future__ import annotations

from pathlib import Path

from backend.app.config import get_settings
from backend.app.events.store import InMemoryEventStore
from backend.app.services.places_v3 import (
    LocalFetchedPoiStore,
    PlacesV3Service,
    PostgresFetchedPoiStore,
)
from backend.app.signals.store import JsonSignalStore


class FakeGoogleClient:
    def __init__(self, search_results=None, details_by_id=None) -> None:
        self.search_results = list(search_results or [])
        self.details_by_id = dict(details_by_id or {})
        self.search_calls: list[dict] = []
        self.detail_calls: list[str] = []

    def search_text(self, query: str, *, lat=None, lon=None, limit: int = 8):
        self.search_calls.append({"query": query, "lat": lat, "lon": lon, "limit": limit})
        return self.search_results[:limit]

    def details(self, place_id: str) -> dict:
        self.detail_calls.append(place_id)
        return dict(self.details_by_id[place_id])


def _make_service(tmp_path: Path, *, google_client=None, seed_pois=True):
    settings = get_settings()
    fetched_store = LocalFetchedPoiStore(data_dir=settings.data_dir, seed_from_data_dir=seed_pois)
    signal_store = JsonSignalStore(tmp_path / "signals_snapshot.json")
    event_store = InMemoryEventStore()
    service = PlacesV3Service(
        data_dir=settings.data_dir,
        fetched_store=fetched_store,
        signal_store=signal_store,
        event_store=event_store,
        google_client=google_client,
    )
    return service, fetched_store, signal_store, event_store


def test_places_search_uses_google_client_and_caps_at_eight(client, tmp_path, monkeypatch):
    monkeypatch.delenv("GOOGLE_PLACES_API_KEY", raising=False)
    fake_places = [
        {
            "id": f"gp_{i}",
            "displayName": {"text": f"Tea Spot {i}"},
            "location": {"latitude": 10.08 + i * 0.001, "longitude": 77.06},
            "rating": 4.5,
            "userRatingCount": 120 + i,
            "types": ["tourist_attraction", "park"],
        }
        for i in range(10)
    ]
    fake = FakeGoogleClient(search_results=fake_places)
    service, *_ = _make_service(tmp_path, google_client=fake, seed_pois=False)
    client.app.state.places_v3 = service

    resp = client.get("/api/places/search?q=tea&lat=10.08&lon=77.06")
    assert resp.status_code == 200
    body = resp.json()
    assert body["source"] == "google"
    assert len(body["results"]) == 8
    first = body["results"][0]
    assert set(first.keys()) == {"google_place_id", "name", "lat", "lon", "rating", "rating_count", "types"}
    assert first["google_place_id"] == "gp_0"
    assert first["rating"] == 4.5
    assert first["rating_count"] == 120
    assert fake.search_calls == [{"query": "tea", "lat": 10.08, "lon": 77.06, "limit": 8}]


def test_places_search_without_google_key_falls_back_to_local_trigram(client, tmp_path, monkeypatch):
    monkeypatch.delenv("GOOGLE_PLACES_API_KEY", raising=False)
    service, fetched_store, *_ = _make_service(tmp_path, google_client=None, seed_pois=False)
    for i in range(10):
        fetched_store.upsert_poi(
            {
                "poi_key": f"osm:{100 + i}",
                "region": "munnar",
                "name": f"Kanan Devan Tea Museum {i}",
                "category": "museum",
                "latitude": 10.09 + i * 0.001,
                "longitude": 77.05,
                "sources": ["osm"],
            }
        )
    client.app.state.places_v3 = service

    resp = client.get("/api/places/search?q=Tea%20Musuem")  # slight typo tests trigram matching
    assert resp.status_code == 200
    body = resp.json()
    assert body["source"] == "local"
    assert len(body["results"]) == 8
    assert all("Tea Museum" in item["name"] for item in body["results"])
    assert {"google_place_id", "name", "lat", "lon", "rating", "rating_count", "types"} <= set(body["results"][0].keys())


def test_places_search_empty_query_returns_validation_envelope(client):
    resp = client.get("/api/places/search?q=   ")
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "validation"


def test_postgres_fetched_poi_store_uses_trgm_query():
    executed: list[tuple[str, tuple]] = []

    class FakeResult:
        def fetchall(self):
            return [
                ("osm:1", "munnar", "KDHP Tea Museum", "museum", None, 10.09, 77.05, "1", None, None, None, ["osm"], [], "curated", [])
            ]

    class FakeConn:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def execute(self, sql, params):
            executed.append((sql, params))
            return FakeResult()

    store = PostgresFetchedPoiStore("postgresql://fake", connect=lambda _dsn: FakeConn())
    rows = store.search_trgm("Tea", limit=8)
    assert len(rows) == 1
    assert rows[0]["name"] == "KDHP Tea Museum"
    sql, params = executed[0]
    assert "fetched_pois" in sql
    assert "similarity(name, %s)" in sql
    assert "name %% %s" in sql
    assert params == ("Tea", "%Tea%", "Tea", 8)


def test_places_import_without_google_key_returns_503_unavailable(client, tmp_path, monkeypatch):
    monkeypatch.delenv("GOOGLE_PLACES_API_KEY", raising=False)
    service, *_ = _make_service(tmp_path, google_client=None, seed_pois=False)
    client.app.state.places_v3 = service

    resp = client.post("/api/places/import", json={"google_place_id": "ChIJ_test_1", "region": "munnar"})
    assert resp.status_code == 503
    assert resp.json() == {
        "error": {
            "code": "unavailable",
            "message": "Place import is not set up on this server.",
            "details": {},
        }
    }


def test_places_import_writes_provisional_row_lists_defaulted_and_is_idempotent(client, tmp_path, monkeypatch):
    monkeypatch.delenv("GOOGLE_PLACES_API_KEY", raising=False)
    fake = FakeGoogleClient(
        details_by_id={
            "ChIJ_new_tea": {
                "id": "ChIJ_new_tea",
                "displayName": {"text": "High Range Tea Park"},
                "location": {"latitude": 10.1234, "longitude": 77.0987},
                "types": ["park", "tourist_attraction"],
                "primaryType": "park",
                "rating": 4.4,
                "userRatingCount": 320,
                "priceLevel": "PRICE_LEVEL_INEXPENSIVE",
            }
        }
    )
    service, fetched_store, signal_store, _ = _make_service(tmp_path, google_client=fake, seed_pois=False)
    client.app.state.places_v3 = service

    first = client.post("/api/places/import", json={"google_place_id": "ChIJ_new_tea", "region": "munnar"})
    assert first.status_code == 200
    body1 = first.json()
    assert body1["confidence"] == "provisional"
    assert body1["poi"]["confidence"] == "provisional"
    assert body1["poi"]["poi_key"] == "gp:ChIJ_new_tea"
    assert body1["poi"]["google_place_id"] == "ChIJ_new_tea"
    assert set(body1["defaulted"]) == {"opening_hours", "visit_duration_minutes", "entry_cost"}
    assert len(fetched_store.list_region("munnar")) == 1

    # Signals written alongside import without breaking offline reads.
    sig = signal_store.get("gp:ChIJ_new_tea")
    assert sig is not None
    assert sig["rating"] == 4.4
    assert sig["rating_count"] == 320

    # Second call returns the existing row idempotently without a second Google API call.
    second = client.post("/api/places/import", json={"google_place_id": "ChIJ_new_tea", "region": "munnar"})
    assert second.status_code == 200
    assert second.json()["poi"]["poi_key"] == "gp:ChIJ_new_tea"
    assert second.json()["confidence"] == "provisional"
    assert fake.detail_calls == ["ChIJ_new_tea"]
    assert len(fetched_store.list_region("munnar")) == 1


def test_places_import_merges_with_existing_osm_place_without_doubling(client, tmp_path, monkeypatch):
    monkeypatch.delenv("GOOGLE_PLACES_API_KEY", raising=False)
    fake = FakeGoogleClient(
        details_by_id={
            "ChIJ_mattupetty": {
                "id": "ChIJ_mattupetty",
                "displayName": {"text": "Mattupetty Dam"},
                "location": {"latitude": 10.10655, "longitude": 77.12432},
                "types": ["tourist_attraction", "natural_feature"],
                "primaryType": "natural_feature",
                "regularOpeningHours": {"weekdayDescriptions": ["Monday: 09:30 - 17:00"]},
                "rating": 4.3,
                "userRatingCount": 8900,
            }
        }
    )
    service, fetched_store, *_ = _make_service(tmp_path, google_client=fake, seed_pois=False)
    fetched_store.upsert_poi(
        {
            "poi_key": "osm:987654",
            "region": "munnar",
            "name": "Mattupetty Dam",
            "category": "natural_landscape",
            "latitude": 10.1065,
            "longitude": 77.1243,
            "osm_id": "987654",
            "sources": ["osm"],
        }
    )
    client.app.state.places_v3 = service

    resp = client.post("/api/places/import", json={"google_place_id": "ChIJ_mattupetty", "region": "munnar"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["confidence"] == "provisional"
    # Merged into existing OSM master rather than creating a second row.
    assert body["poi"]["poi_key"] == "osm:987654"
    assert body["poi"]["osm_id"] == "987654"
    assert body["poi"]["google_place_id"] == "ChIJ_mattupetty"
    assert set(body["poi"]["sources"]) == {"osm", "google"}
    assert "opening_hours" not in body["defaulted"]
    assert set(body["defaulted"]) == {"visit_duration_minutes", "entry_cost"}
    assert len(fetched_store.list_region("munnar")) == 1


def test_place_insights_returns_available_fields_and_omits_missing_ones(client, tmp_path):
    service, fetched_store, signal_store, event_store = _make_service(tmp_path, seed_pois=False)
    fetched_store.upsert_poi(
        {
            "poi_key": "munnar_012",
            "poi_id": "munnar_012",
            "region": "munnar",
            "name": "Eravikulam National Park",
            "category": "wildlife",
            "latitude": 10.1912,
            "longitude": 77.0587,
        }
    )
    # Signal without rating/rating_count — those keys must be omitted, never 0.
    signal_store.upsert(
        {
            "poi_key": "munnar_012",
            "source": "web",
            "fetched_at": "2026-12-10T10:00:00+00:00",
            "expires_at": "2027-01-09T10:00:00+00:00",
            "season": [
                {"month": 7, "demand_index": 0.25, "hazard_level": "high"},
                {"month": 12, "demand_index": 0.95, "hazard_level": "low"},
            ],
        }
    )
    client.app.state.places_v3 = service

    no_stats = client.get("/api/places/munnar_012/insights")
    assert no_stats.status_code == 200
    body1 = no_stats.json()
    assert "rating" not in body1
    assert "rating_count" not in body1
    assert "learned_visits" not in body1
    assert "trend" not in body1
    assert "peak_hours" not in body1
    assert body1["source"] == "web"
    assert body1["season"] == [{"month": 7, "demand_index": 0.25}, {"month": 12, "demand_index": 0.95}]
    assert body1["hazard"] == [{"month": 7, "level": "high"}, {"month": 12, "level": "low"}]

    # Now add learned visits, trend across two months, and peak_hours.
    event_store.replace_stats(
        {
            "place_stats": [
                {"poi_key": "munnar_012", "month": "2026-11-01", "adds": 3, "removes": 0, "skips": 0, "visits": 4, "updated_at": "2026-12-01T00:00:00"},
                {"poi_key": "munnar_012", "month": "2026-12-01", "adds": 8, "removes": 0, "skips": 0, "visits": 9, "updated_at": "2026-12-10T00:00:00"},
            ],
            "co_visits": [],
            "leg_stats": [],
            "place_peak": [
                {"poi_key": "munnar_012", "weekday": 6, "hour": 10, "level": "high", "n": 12},
            ],
        },
        {"ran_at": "2026-12-10T00:00:00", "took_ms": 5, "rows": {"place_stats": 2}, "events": 2, "simulated_events": 0},
    )
    with_stats = client.get("/api/places/munnar_012/insights")
    assert with_stats.status_code == 200
    body2 = with_stats.json()
    assert body2["learned_visits"] == 13
    assert body2["trend"] == "rising"
    assert body2["peak_hours"] == [{"weekday": 6, "hour": 10, "level": "high"}]


def test_place_insights_unknown_key_returns_404_envelope(client, tmp_path):
    service, *_ = _make_service(tmp_path, seed_pois=False)
    client.app.state.places_v3 = service

    resp = client.get("/api/places/nonexistent_poi_xyz/insights")
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "not_found"


def test_schema_adds_confidence_and_defaulted_columns_and_results_has_learning_section(client):
    schema = Path("fetch_engine/schema.sql").read_text(encoding="utf-8")
    assert "ADD COLUMN IF NOT EXISTS confidence TEXT DEFAULT 'curated'" in schema
    assert "ADD COLUMN IF NOT EXISTS defaulted TEXT[] NOT NULL DEFAULT '{}'" in schema

    res = client.get("/api/results")
    assert res.status_code == 200
    learning = res.json()["learning"]
    assert learning["dataset_pois"] == 175
    assert learning["july_hard_hazard_excluded"] == 65


def test_real_munnar_local_search_and_insights_and_error_envelopes(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from backend.app.config import REPO_ROOT
    from backend.app.main import create_app

    monkeypatch.delenv("GOOGLE_PLACES_API_KEY", raising=False)
    monkeypatch.setenv("ITINERARY_STORE", "memory")
    monkeypatch.setenv("RECOMMENDER_MODE", "canned")
    monkeypatch.setenv("ORBIS_DATA_DIR", str(REPO_ROOT / "data"))
    monkeypatch.delenv("POI_DATA_FILE", raising=False)
    monkeypatch.setenv("MONITOR_AUTORUN", "false")

    with TestClient(create_app()) as real_client:
        caps = real_client.get("/api/capabilities").json()["features"]
        assert caps["discover"] is True
        assert caps["place_search"] is True

        search = real_client.get("/api/places/search?q=Eravikulam")
        assert search.status_code == 200
        body = search.json()
        assert body["source"] == "local"
        assert any("Eravikulam" in item["name"] for item in body["results"])

        bad_coords = real_client.get("/api/places/search?q=Tea&lat=95")
        assert bad_coords.status_code == 422
        assert bad_coords.json()["error"]["code"] == "validation"

        insights = real_client.get("/api/places/munnar_030/insights")
        assert insights.status_code == 200
        ins_body = insights.json()
        assert ins_body["source"] == "web"
        assert len(ins_body["season"]) == 12
        assert len(ins_body["hazard"]) == 12
        for absent in ("rating", "rating_count", "learned_visits", "trend", "peak_hours"):
            assert absent not in ins_body

    # Upstream Google malformed payload returns standard 502 error envelope.
    bad_google = FakeGoogleClient(details_by_id={"ChIJ_broken": {"id": "ChIJ_broken", "displayName": {"text": "No Coords"}}})
    svc, *_ = _make_service(tmp_path, google_client=bad_google, seed_pois=False)
    with TestClient(create_app()) as err_client:
        err_client.app.state.places_v3 = svc
        resp = err_client.post("/api/places/import", json={"google_place_id": "ChIJ_broken", "region": "munnar"})
        assert resp.status_code == 502
        assert resp.json()["error"]["code"] == "upstream_error"


def test_make_fetched_poi_store_falls_back_on_missing_schema_and_propagates_unrelated_db_errors(tmp_path):
    import pytest
    from backend.app.services.places_v3 import LocalFetchedPoiStore, make_fetched_poi_store_with_status

    class _Res:
        def __init__(self, rows):
            self._rows = rows

        def fetchone(self):
            return self._rows[0] if self._rows else None

        def fetchall(self):
            return self._rows

    def _connect_factory(table_exists: bool, columns: tuple[str, ...], raise_on_check: Exception | None = None):
        class _Conn:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def execute(self, sql, params=()):
                if raise_on_check is not None:
                    raise raise_on_check
                if "to_regclass" in sql.lower():
                    return _Res([("fetched_pois",) if table_exists else (None,)])
                if "information_schema.columns" in sql:
                    return _Res([(c,) for c in columns])
                raise AssertionError(f"Unexpected SQL: {sql}")

        return lambda _dsn: _Conn()

    # 1. Valid table + required columns -> PostgresFetchedPoiStore.
    st_ok, kind_ok, warn_ok = make_fetched_poi_store_with_status(
        "postgres",
        "postgresql://fake",
        data_dir=tmp_path,
        connect=_connect_factory(True, ("confidence", "defaulted")),
    )
    assert isinstance(st_ok, PostgresFetchedPoiStore)
    assert kind_ok == "postgres" and warn_ok is None

    # 2. Missing table -> safe fallback with clear reason.
    st_tbl, kind_tbl, warn_tbl = make_fetched_poi_store_with_status(
        "postgres",
        "postgresql://fake",
        data_dir=tmp_path,
        connect=_connect_factory(False, ()),
    )
    assert isinstance(st_tbl, LocalFetchedPoiStore)
    assert kind_tbl == "memory_fallback"
    assert warn_tbl and "fetched_pois" in warn_tbl

    # 3. Missing required column (`defaulted`) -> safe fallback naming the missing column.
    st_col, kind_col, warn_col = make_fetched_poi_store_with_status(
        "postgres",
        "postgresql://fake",
        data_dir=tmp_path,
        connect=_connect_factory(True, ("confidence",)),
    )
    assert isinstance(st_col, LocalFetchedPoiStore)
    assert kind_col == "memory_fallback"
    assert warn_col and "defaulted" in warn_col

    # 4. Unrelated DB errors (e.g., auth/network failure) are NOT swallowed.
    with pytest.raises(PermissionError, match="password authentication failed"):
        make_fetched_poi_store_with_status(
            "postgres",
            "postgresql://fake",
            data_dir=tmp_path,
            connect=_connect_factory(True, ("confidence", "defaulted"), raise_on_check=PermissionError("password authentication failed")),
        )


def test_postgres_import_persists_defaulted_fields_across_restart(client, tmp_path, monkeypatch):
    monkeypatch.delenv("GOOGLE_PLACES_API_KEY", raising=False)
    settings = get_settings()

    class _FakePgDb:
        def __init__(self):
            self.rows: dict[str, dict] = {}

    db = _FakePgDb()

    class _FakeResult:
        def __init__(self, rows):
            self._rows = rows

        def fetchone(self):
            return self._rows[0] if self._rows else None

        def fetchall(self):
            return self._rows

    def _to_tuple(r: dict) -> tuple:
        return (
            r["poi_key"], r["region"], r["name"], r["category"], r["subcategory"],
            r["latitude"], r["longitude"], r["osm_id"], r["wikidata_id"], r["google_place_id"],
            r["description"], r["sources"], r["hints"], r["confidence"], r["defaulted"],
        )

    class _FakeConn:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def execute(self, sql, params=()):
            q = " ".join(sql.split())
            if "to_regclass" in q.lower():
                return _FakeResult([("fetched_pois",)])
            if "information_schema.columns" in q:
                return _FakeResult([("confidence",), ("defaulted",)])
            if "WHERE google_place_id = %s" in q:
                found = [r for r in db.rows.values() if r.get("google_place_id") == params[0]]
                return _FakeResult([_to_tuple(r) for r in found[:1]])
            if "WHERE region = %s" in q:
                return _FakeResult([_to_tuple(r) for r in db.rows.values() if r.get("region") == params[0]])
            if q.startswith("INSERT INTO fetched_pois"):
                db.rows[params["poi_key"]] = {**params}
                return _FakeResult([])
            raise AssertionError(f"Unexpected SQL: {q}")

    fake = FakeGoogleClient(
        details_by_id={
            "ChIJ_pg_restart": {
                "id": "ChIJ_pg_restart",
                "displayName": {"text": "Top Valley Garden"},
                "location": {"latitude": 10.123, "longitude": 77.098},
                "types": ["park"],
                "primaryType": "park",
                "rating": 4.4,
                "userRatingCount": 210,
            }
        }
    )

    store1 = PostgresFetchedPoiStore("postgresql://fake", connect=lambda _dsn: _FakeConn())
    svc1 = PlacesV3Service(data_dir=settings.data_dir, fetched_store=store1, google_client=fake)
    client.app.state.places_v3 = svc1

    first = client.post("/api/places/import", json={"google_place_id": "ChIJ_pg_restart", "region": "munnar"})
    assert first.status_code == 200
    assert set(first.json()["defaulted"]) == {"opening_hours", "visit_duration_minutes", "entry_cost"}

    # Simulate backend restart: fresh PostgresFetchedPoiStore and PlacesV3Service against same Postgres state.
    store2 = PostgresFetchedPoiStore("postgresql://fake", connect=lambda _dsn: _FakeConn())
    svc2 = PlacesV3Service(data_dir=settings.data_dir, fetched_store=store2, google_client=fake)
    client.app.state.places_v3 = svc2

    second = client.post("/api/places/import", json={"google_place_id": "ChIJ_pg_restart", "region": "munnar"})
    assert second.status_code == 200
    assert second.json()["confidence"] == "provisional"
    assert set(second.json()["defaulted"]) == {"opening_hours", "visit_duration_minutes", "entry_cost"}
    assert fake.detail_calls == ["ChIJ_pg_restart"]


def test_google_place_search_and_details_client_enforces_daily_cap_once_per_call(tmp_path, monkeypatch):
    import pytest
    from backend.app.services.places_v3 import (
        GooglePlaceSearchAndDetailsClient,
        PlaceQuotaExceededError,
    )
    from fetch_engine.sources.places_cap import make_places_daily_cap

    usage_file = tmp_path / "client_quota.json"
    monkeypatch.setenv("PLACES_DAILY_CAP", "2")
    monkeypatch.setenv("PLACES_USAGE_FILE", str(usage_file))

    http_calls: list[tuple[str, str]] = []

    def fake_get(url: str, headers: dict):
        http_calls.append(("GET", url))
        return {"id": "ChIJ_1", "displayName": {"text": "Tea Park"}, "location": {"latitude": 10.1, "longitude": 77.1}}

    def fake_post(url: str, headers: dict, body: dict):
        http_calls.append(("POST", url))
        return {"places": [{"id": "ChIJ_1", "displayName": {"text": "Tea Park"}, "location": {"latitude": 10.1, "longitude": 77.1}}]}

    gp = GooglePlaceSearchAndDetailsClient("test-key", get=fake_get, post=fake_post)

    # Validation failures before API calls never consume quota.
    with pytest.raises(ValueError):
        gp.search_text("   ")
    with pytest.raises(ValueError):
        gp.search_text("Tea", lat=95.0)
    with pytest.raises(ValueError):
        gp.details("   ")
    assert http_calls == []
    assert make_places_daily_cap().used() == 0

    # Exactly 1 quota unit per searchText and 1 per details call.
    res = gp.search_text("Tea Park", lat=10.1, lon=77.1)
    assert len(res) == 1
    assert make_places_daily_cap().used() == 1

    det = gp.details("ChIJ_1")
    assert det["id"] == "ChIJ_1"
    assert make_places_daily_cap().used() == 2

    # Exhausted cap blocks both search and details without hitting transport.
    with pytest.raises(PlaceQuotaExceededError, match="2/2"):
        gp.search_text("Waterfall")
    with pytest.raises(PlaceQuotaExceededError, match="2/2"):
        gp.details("ChIJ_2")
    assert len(http_calls) == 2


def test_m1_and_m4_share_places_daily_cap_and_block_after_exhaustion(client, tmp_path, monkeypatch):
    import json
    from fastapi.testclient import TestClient
    from backend.app.main import create_app
    from backend.app.observability import get_trace_store
    from backend.app.places import sources as places_sources
    from backend.app.services.places_v3 import GooglePlaceSearchAndDetailsClient
    from fetch_engine.sources.places_cap import make_places_daily_cap
    from scripts.fetch_signals import run_fetch_signals
    from scripts.match_google_places import run_match_cli

    usage_file = tmp_path / "shared_m1_m4_usage.json"
    snap_path = tmp_path / "signals_snapshot.json"
    monkeypatch.setenv("PLACES_DAILY_CAP", "4")
    monkeypatch.setenv("PLACES_USAGE_FILE", str(usage_file))

    pois = [
        {"poi_key": "osm:1", "poi_id": "munnar_001", "name": "Eravikulam National Park", "category": "nature", "description": "Park", "latitude": 10.1912, "longitude": 77.0587, "visit_duration_minutes": 90, "entry_cost": 0, "indoor": False, "outdoor": True},
        {"poi_key": "osm:2", "poi_id": "munnar_002", "name": "KDHP Tea Museum", "category": "museum", "description": "Museum", "latitude": 10.0889, "longitude": 77.0595, "visit_duration_minutes": 60, "entry_cost": 0, "indoor": True, "outdoor": False, "google_place_id": "ChIJ_existing_sig"},
    ]
    pois_file = tmp_path / "munnar_pois.json"
    pois_file.write_text(json.dumps(pois, indent=2), encoding="utf-8")

    # Non-consuming checks: validation errors, missing-key import 503, local fallback search, and FakeGoogleClient mock.
    monkeypatch.delenv("GOOGLE_PLACES_API_KEY", raising=False)
    assert client.get("/api/places/search?q=   ").status_code == 422
    assert client.get("/api/places/search?q=Tea&lat=99").status_code == 422
    assert client.post("/api/places/import", json={"google_place_id": "ChIJ_none", "region": "bad-region!"}).status_code == 422
    assert client.post("/api/places/import", json={"google_place_id": "ChIJ_none", "region": "munnar"}).status_code == 503
    assert client.get("/api/places/search?q=Tea").json()["source"] == "local"

    fake_only = FakeGoogleClient(search_results=[{"id": "ChIJ_mock", "displayName": {"text": "Mock Tea"}, "location": {"latitude": 10.09, "longitude": 77.06}}])
    svc_mock, *_ = _make_service(tmp_path, google_client=fake_only, seed_pois=False)
    client.app.state.places_v3 = svc_mock
    assert client.get("/api/places/search?q=Mock").status_code == 200
    assert make_places_daily_cap().used() == 0

    # Wire real M4 GooglePlaceSearchAndDetailsClient path via GOOGLE_PLACES_API_KEY + mocked HTTP transports (no live HTTP).
    google_http_calls: list[tuple[str, str]] = []

    def mock_http_post(url: str, headers: dict, body: dict):
        google_http_calls.append(("POST", url))
        return {
            "places": [
                {
                    "id": "ChIJ_m4_search_1",
                    "displayName": {"text": "Lockhart Tea Factory"},
                    "location": {"latitude": 10.06, "longitude": 77.09},
                    "rating": 4.5,
                    "userRatingCount": 1400,
                    "types": ["museum", "tourist_attraction"],
                }
            ]
        }

    def mock_http_get(url: str, headers: dict):
        google_http_calls.append(("GET", url))
        return {
            "id": "ChIJ_m4_import_1",
            "displayName": {"text": "Lockhart Tea Factory"},
            "location": {"latitude": 10.06, "longitude": 77.09},
            "types": ["museum", "tourist_attraction"],
            "primaryType": "museum",
            "rating": 4.5,
            "userRatingCount": 1400,
        }

    monkeypatch.setattr(GooglePlaceSearchAndDetailsClient, "_default_post", staticmethod(mock_http_post))
    monkeypatch.setattr(places_sources, "_default_get", mock_http_get)
    monkeypatch.setenv("GOOGLE_PLACES_API_KEY", "test-shared-key")
    monkeypatch.setenv("ITINERARY_STORE", "memory")
    monkeypatch.setenv("ORBIS_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("POI_DATA_FILE", raising=False)
    monkeypatch.setenv("MONITOR_AUTORUN", "false")
    get_trace_store().clear()

    # 1/4: M1 matching consumes 1 daily request.
    _, m1_match_report, _ = run_match_cli(
        region="munnar",
        pois_path=pois_file,
        dry_run=False,
        max_queries=1,
        sleep_s=0.0,
        search_fn=lambda p: [{"id": "ChIJ_m1_1", "displayName": {"text": p["name"]}, "location": {"latitude": p["latitude"], "longitude": p["longitude"]}}],
    )
    assert m1_match_report["queries_run"] == 1
    assert make_places_daily_cap().used() == 1

    with TestClient(create_app()) as real_cfg_client:
        # Bad validation before Google call still consumes 0 quota (stays 1/4).
        assert real_cfg_client.get("/api/places/search?q=  ").status_code == 422
        assert real_cfg_client.post("/api/places/import", json={"google_place_id": "ChIJ_x", "region": "invalid-region"}).status_code == 422
        assert make_places_daily_cap().used() == 1
        assert google_http_calls == []

        # 2/4: M4 Google search consumes 1 unit.
        s1 = real_cfg_client.get("/api/places/search?q=Lockhart&lat=10.06&lon=77.09")
        assert s1.status_code == 200
        assert s1.json()["source"] == "google"
        assert make_places_daily_cap().used() == 2
        assert len(google_http_calls) == 1

        # 3/4: M4 Google import consumes 1 unit.
        imp1 = real_cfg_client.post("/api/places/import", json={"google_place_id": "ChIJ_m4_import_1", "region": "munnar"})
        assert imp1.status_code == 200
        assert imp1.json()["confidence"] == "provisional"
        assert make_places_daily_cap().used() == 3
        assert len(google_http_calls) == 2

        # Idempotent repeat M4 import hits store before details() -> 0 quota, 0 HTTP calls.
        imp1_repeat = real_cfg_client.post("/api/places/import", json={"google_place_id": "ChIJ_m4_import_1", "region": "munnar"})
        assert imp1_repeat.status_code == 200
        assert make_places_daily_cap().used() == 3
        assert len(google_http_calls) == 2

        # 4/4: M1 fetch_signals takes the last remaining quota unit.
        m1_fetch = run_fetch_signals(
            "munnar",
            pois_path=pois_file,
            snapshot_path=snap_path,
            places_client=lambda _pid: {"rating": 4.6, "userRatingCount": 3200},
            max_calls=5,
            sleep_s=0.0,
        )
        assert m1_fetch["written"] == 1
        assert m1_fetch["daily_cap_reached"] is True
        assert make_places_daily_cap().status() == {"counter": "google_places", "used": 4, "limit": 4, "left": 0}

        # Exhausted (4/4): both M4 search and new M4 import return HTTP 429 rate_limited with 0 additional HTTP calls.
        calls_before_exhaust = len(google_http_calls)
        s_exhaust = real_cfg_client.get("/api/places/search?q=Top%20Station")
        assert s_exhaust.status_code == 429
        assert s_exhaust.json()["error"]["code"] == "rate_limited"
        assert "4/4" in s_exhaust.json()["error"]["message"]

        imp_exhaust = real_cfg_client.post("/api/places/import", json={"google_place_id": "ChIJ_brand_new", "region": "munnar"})
        assert imp_exhaust.status_code == 429
        assert imp_exhaust.json()["error"]["code"] == "rate_limited"
        assert "4/4" in imp_exhaust.json()["error"]["message"]
        assert len(google_http_calls) == calls_before_exhaust

        # Already-imported POI still works idempotently with 0 Google requests even while exhausted.
        imp_cached_ok = real_cfg_client.post("/api/places/import", json={"google_place_id": "ChIJ_m4_import_1", "region": "munnar"})
        assert imp_cached_ok.status_code == 200
        assert len(google_http_calls) == calls_before_exhaust


def test_imported_provisional_place_becomes_available_to_discover_and_plan_without_duplicates(tmp_path, monkeypatch):
    import json
    from fastapi.testclient import TestClient
    from backend.app.main import create_app
    from backend.app.observability import get_trace_store
    from backend.app.services.places_v3 import GooglePlaceSearchAndDetailsClient

    base_pois = [
        {
            "poi_id": f"munnar_{i:03d}",
            "name": f"Tea Spot {i}",
            "category": "nature" if i % 2 else "viewpoint",
            "description": f"Tea Spot {i}",
            "latitude": 10.08 + i * 0.003,
            "longitude": 77.05 + i * 0.003,
            "visit_duration_minutes": 60,
            "entry_cost": 0,
            "indoor": False,
            "outdoor": True,
        }
        for i in range(1, 7)
    ]
    (tmp_path / "munnar_pois.json").write_text(json.dumps(base_pois), encoding="utf-8")

    monkeypatch.setenv("ITINERARY_STORE", "memory")
    monkeypatch.setenv("RECOMMENDER_MODE", "canned")
    monkeypatch.setenv("WEATHER_MODE", "mock")
    monkeypatch.setenv("ROUTING_MODE", "haversine")
    monkeypatch.setenv("ORBIS_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("POI_DATA_FILE", raising=False)
    monkeypatch.setenv("MONITOR_AUTORUN", "false")
    monkeypatch.setenv("ALNS_ITERATIONS", "15")
    monkeypatch.delenv("GOOGLE_PLACES_API_KEY", raising=False)
    get_trace_store().clear()

    with TestClient(create_app()) as app_client:
        fake = FakeGoogleClient(
            details_by_id={
                "ChIJ_provisional_hill": {
                    "id": "ChIJ_provisional_hill",
                    "displayName": {"text": "Lockhart Scenic Ridge"},
                    "location": {"latitude": 10.068, "longitude": 77.092},
                    "types": ["observation_deck", "tourist_attraction"],
                    "primaryType": "observation_deck",
                    "rating": 4.9,
                    "userRatingCount": 4200,
                }
            }
        )
        svc = PlacesV3Service(
            data_dir=tmp_path,
            fetched_store=app_client.app.state.fetched_pois,
            signal_store=app_client.app.state.signals,
            event_store=app_client.app.state.events,
            google_client=fake,
        )
        app_client.app.state.places_v3 = svc

        imp = app_client.post("/api/places/import", json={"google_place_id": "ChIJ_provisional_hill", "region": "munnar"})
        assert imp.status_code == 200
        poi_key = imp.json()["poi"]["poi_key"]
        assert poi_key == "gp:ChIJ_provisional_hill"

        # 1. Discover includes the imported provisional place with Google rating reason.
        disc = app_client.get("/api/discover?region=munnar&month=12&interests=viewpoint")
        assert disc.status_code == 200, disc.text
        disc_ids = [c["poi_id"] for c in disc.json()]
        assert poi_key in disc_ids
        assert len(disc_ids) == len(set(disc_ids))

        # 2. Planner /api/plan sees and can recommend/schedule the newly imported provisional place.
        plan_resp = app_client.post(
            "/api/plan",
            json={
                "region": "munnar",
                "preferences": {
                    "destination": "Munnar",
                    "start_date": "2026-12-20",
                    "number_of_days": 1,
                    "budget": 2000,
                    "currency": "INR",
                    "daily_start_time": "09:00",
                    "daily_end_time": "17:00",
                    "travel_mode": "driving",
                    "interests": ["viewpoint", "scenic"],
                    "preferred_categories": ["viewpoint"],
                    "must_visit": [poi_key],
                    "group_size": 2,
                    "accessibility_required": False,
                    "weather_condition": "clear",
                },
            },
        )
        assert plan_resp.status_code == 200, plan_resp.text
        plan_body = plan_resp.json()
        assert plan_body["candidates"] == 7  # 6 curated + 1 provisional import, zero duplicates
        rec_ids = [r["poi_id"] for r in plan_body["recommended"]]
        assert poi_key in rec_ids

        # 3. Insights works for the imported provisional place.
        ins = app_client.get(f"/api/places/{poi_key}/insights")
        assert ins.status_code == 200
        assert ins.json()["rating"] == 4.9
        assert ins.json()["rating_count"] == 4200
        assert isinstance(GooglePlaceSearchAndDetailsClient, type)


def test_mocked_postgres_m1_m2_m3_m4_end_to_end_without_live_google_or_gemini(tmp_path, monkeypatch):
    """End-to-end M1-M4 verification using mocked Postgres stores (zero external APIs or live DB writes)."""
    import json
    from datetime import datetime, timezone
    from backend.app.config import get_settings
    from backend.app.events.store import InMemoryEventStore
    from backend.app.services.discover import discover_places
    from backend.app.services.itinerary_store import VersionConflict
    from backend.app.services.planner import PlannerService
    from backend.app.services.routing import get_router
    from backend.app.signals import JsonSignalStore, PgSignalStore, seed_snapshot_to_pg
    from recommender import recommendation as live
    from recommender.models import UserPreferences
    from tests.backend.test_pg_store import FakePG as FakeItinPG
    from backend.app.services.pg_store import PostgresItineraryRepository
    from tests.signals.test_signal_store import _FakePG as FakeSigPG

    monkeypatch.delenv("GOOGLE_PLACES_API_KEY", raising=False)
    monkeypatch.setenv("ORBIS_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("POI_DATA_FILE", raising=False)
    monkeypatch.setenv("RECOMMENDER_MODE", "live")
    monkeypatch.setenv("RECOMMENDER_FALLBACK", "none")
    monkeypatch.setenv("RECOMMENDER_CACHE", "0")
    monkeypatch.setenv("WEATHER_MODE", "mock")
    monkeypatch.setenv("ROUTING_MODE", "haversine")
    monkeypatch.setenv("ALNS_ITERATIONS", "15")

    # 1. Local region catalog + snapshot signals (including 1 hard-hazard POI excluded by M2/M3).
    categories = ["nature", "viewpoint", "museum", "leisure", "shopping", "adventure"]
    base_pois = [
        {
            "poi_id": f"munnar_{i:03d}",
            "name": f"Munnar Spot {i}",
            "category": categories[(i - 1) % len(categories)],
            "description": f"Scenic spot {i}",
            "latitude": 10.08 + i * 0.002,
            "longitude": 77.05 + i * 0.002,
            "visit_duration_minutes": 60,
            "entry_cost": 0,
            "indoor": categories[(i - 1) % len(categories)] in {"museum", "shopping"},
            "outdoor": categories[(i - 1) % len(categories)] not in {"museum", "shopping"},
        }
        for i in range(1, 13)
    ]
    (tmp_path / "munnar_pois.json").write_text(json.dumps(base_pois), encoding="utf-8")

    fixed_now = datetime(2026, 12, 15, 10, 0, tzinfo=timezone.utc)
    snap_path = tmp_path / "signals_snapshot.json"
    snap = JsonSignalStore(snap_path, clock=lambda: fixed_now)
    for i in range(1, 12):
        snap.upsert({
            "poi_key": f"munnar_{i:03d}",
            "source": "google",
            "rating": 4.4 + (i % 3) * 0.1,
            "rating_count": 400 + i * 100,
            "season_note": "Clear winter weather in Dec",
            "season": [{"month": 12, "hazard": 0.08, "hazard_level": "low", "demand_index": 0.9, "source": "web"}],
        })
    # munnar_012 has extreme hazard in Dec (>= 0.85) -> blocked by both M2 shortlist and M3 Discover.
    snap.upsert({
        "poi_key": "munnar_012",
        "source": "google",
        "rating": 4.9,
        "rating_count": 5000,
        "season": [{"month": 12, "hazard": 0.92, "hazard_level": "high", "demand_index": 0.9, "source": "web"}],
    })

    # 2. M1 seed JSON -> mocked PgSignalStore.
    sig_pg = FakeSigPG()
    pg_signals = PgSignalStore("postgresql://fake", connect=sig_pg.connect, clock=lambda: fixed_now)
    seed_summary = seed_snapshot_to_pg(pg_signals, snapshot_path=snap_path, dry_run=False)
    assert seed_summary["signals_inserted"] == 12
    assert seed_summary["season_inserted"] == 12

    # 3. Mocked PostgresFetchedPoiStore holding 1 provisional imported POI + trgm local search.
    fetched_rows: dict[str, dict] = {
        "gp:ChIJ_pg_provisional": {
            "poi_key": "gp:ChIJ_pg_provisional",
            "region": "munnar",
            "name": "Kolukkumalai Crest View",
            "category": "viewpoint",
            "subcategory": None,
            "latitude": 10.075,
            "longitude": 77.22,
            "osm_id": None,
            "wikidata_id": None,
            "google_place_id": "ChIJ_pg_provisional",
            "description": "High sunrise tea ridge.",
            "sources": ["google"],
            "hints": ["viewpoint"],
            "confidence": "provisional",
            "defaulted": ["opening_hours", "visit_duration_minutes", "entry_cost"],
        }
    }
    pg_signals.upsert({
        "poi_key": "gp:ChIJ_pg_provisional",
        "source": "google",
        "rating": 4.8,
        "rating_count": 2100,
        "season_note": "Best in Dec-Feb",
        "season": [{"month": 12, "hazard": 0.1, "hazard_level": "low", "demand_index": 0.95, "source": "web"}],
    })

    class _FakeFetchedResult:
        def __init__(self, rows):
            self._rows = rows

        def fetchone(self):
            return self._rows[0] if self._rows else None

        def fetchall(self):
            return self._rows

    def _row_tuple(r: dict) -> tuple:
        return (
            r["poi_key"], r["region"], r["name"], r["category"], r["subcategory"],
            r["latitude"], r["longitude"], r["osm_id"], r["wikidata_id"], r["google_place_id"],
            r["description"], r["sources"], r["hints"], r["confidence"], r["defaulted"],
        )

    class _FakeFetchedConn:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def execute(self, sql, params=()):
            q = " ".join(sql.split())
            if "WHERE name %% %s OR name ILIKE %s" in q:
                needle = params[0].lower()
                hits = [_row_tuple(r) for r in fetched_rows.values() if needle in r["name"].lower()]
                return _FakeFetchedResult(hits)
            if "WHERE poi_key = %s" in q:
                r = fetched_rows.get(params[0])
                return _FakeFetchedResult([_row_tuple(r)] if r else [])
            if "WHERE region = %s" in q:
                return _FakeFetchedResult([_row_tuple(r) for r in fetched_rows.values() if r["region"] == params[0]])
            raise AssertionError(f"Unexpected fetched_pois SQL: {q}")

    pg_fetched = PostgresFetchedPoiStore("postgresql://fake", connect=lambda _dsn: _FakeFetchedConn())

    # 4. Learned stats + peak hours.
    events = InMemoryEventStore()
    events.replace_stats(
        {
            "place_stats": [
                {"poi_key": "munnar_001", "month": "2026-11-01", "adds": 2, "removes": 0, "skips": 0, "visits": 3, "updated_at": "2026-12-01T00:00:00"},
                {"poi_key": "munnar_001", "month": "2026-12-01", "adds": 6, "removes": 0, "skips": 0, "visits": 8, "updated_at": "2026-12-10T00:00:00"},
            ],
            "co_visits": [{"poi_a": "gp:ChIJ_pg_provisional", "poi_b": "munnar_001", "count": 4, "updated_at": "2026-12-10T00:00:00"}],
            "leg_stats": [],
            "place_peak": [{"poi_key": "munnar_001", "weekday": 5, "hour": 9, "level": "high", "n": 10}],
        },
        {"ran_at": "2026-12-10T00:00:00", "took_ms": 4, "rows": {"place_stats": 2}, "events": 2, "simulated_events": 0},
    )

    # 5. Mocked PostgresItineraryRepository + PlannerService with mocked LLM capturing grounded facts.
    itin_pg = FakeItinPG()
    itin_repo = PostgresItineraryRepository("postgresql://fake", connect=itin_pg.connect)
    settings = get_settings()
    planner = PlannerService(
        settings,
        itin_repo,
        router=get_router("haversine"),
        signal_store=pg_signals,
        place_stats_provider=lambda: events.stats().get("place_stats"),
        fetched_store=pg_fetched,
    )
    planner.clock = lambda: datetime(2026, 10, 1, 6, 0)

    captured_prompts: list[str] = []

    def mocked_llm(prompt: str, stats=None) -> str:
        captured_prompts.append(prompt)
        return json.dumps({
            "recommended_places": [
                {
                    "poi_id": "gp:ChIJ_pg_provisional",
                    "name": "Kolukkumalai Crest View",
                    "score_breakdown": {"interest_match": 3, "category_match": 2, "must_visit": 2, "poi_relevance": 1},
                    "reason": "Top sunrise ridge rated 4.8 with high December suitability",
                    "mandatory": True,
                },
                {
                    "poi_id": "munnar_001",
                    "name": "Munnar Spot 1",
                    "score_breakdown": {"interest_match": 2, "category_match": 2, "must_visit": 0, "poi_relevance": 1},
                    "reason": "Good December weather hazard profile",
                    "mandatory": False,
                },
            ]
        })

    monkeypatch.setattr(live, "call_llm", mocked_llm)

    prefs = UserPreferences(
        destination="Munnar",
        start_date="2026-12-20",
        number_of_days=1,
        budget=5000,
        currency="INR",
        daily_start_time="09:00",
        daily_end_time="17:00",
        travel_mode="driving",
        interests=["nature", "viewpoint"],
        preferred_categories=["viewpoint", "nature"],
        must_visit=["gp:ChIJ_pg_provisional"],
        group_size=2,
        accessibility_required=False,
        weather_condition="clear",
    )
    outcome = planner.plan(prefs, "munnar")

    assert outcome.recommender_mode == "live"
    assert outcome.candidates == 13  # 12 curated + 1 provisional Postgres POI
    assert len(captured_prompts) == 1
    assert "munnar_012" not in captured_prompts[0]  # hazard 0.92 excluded before LLM
    assert "4.8" in captured_prompts[0] and "2100" in captured_prompts[0]  # PgSignalStore facts reached prompt

    # Verify Postgres itinerary & stops persistence and stale-version protection.
    from dataclasses import replace

    reloaded = itin_repo.get(outcome.stored.itinerary_id)
    assert reloaded.version == 1
    assert len(itin_pg.stops) >= 1
    stale = replace(reloaded, version=0)
    try:
        itin_repo.save(stale, source="user_edit", summary="stale")
        raise AssertionError("Expected VersionConflict")
    except VersionConflict:
        pass

    # 6. M3 Discover with mocked Postgres stores: excludes in-trip stops & hard-hazard munnar_012, deterministic.
    cards_a = discover_places(
        region="munnar",
        month=12,
        itinerary_id=outcome.stored.itinerary_id,
        planner=planner,
        signal_store=pg_signals,
        event_store=events,
        fetched_store=pg_fetched,
    )
    cards_b = discover_places(
        region="munnar",
        month=12,
        itinerary_id=outcome.stored.itinerary_id,
        planner=planner,
        signal_store=pg_signals,
        event_store=events,
        fetched_store=pg_fetched,
    )
    assert cards_a == cards_b
    card_ids = {c["poi_id"] for c in cards_a}
    assert "munnar_012" not in card_ids
    assert "gp:ChIJ_pg_provisional" not in card_ids  # already in the persisted itinerary

    # 7. M4 local trgm search & insights reading PgSignalStore + PostgresFetchedPoiStore + event stats.
    places_svc = PlacesV3Service(
        data_dir=tmp_path,
        fetched_store=pg_fetched,
        signal_store=pg_signals,
        event_store=events,
        google_client=None,
    )
    local_hits = places_svc.search("Kolukkumalai")
    assert local_hits["source"] == "local"
    assert local_hits["results"][0]["google_place_id"] == "ChIJ_pg_provisional"
    assert local_hits["results"][0]["rating"] == 4.8

    ins = places_svc.get_insights("munnar_001")
    assert ins["learned_visits"] == 11
    assert ins["trend"] == "rising"
    assert ins["peak_hours"] == [{"weekday": 5, "hour": 9, "level": "high"}]
