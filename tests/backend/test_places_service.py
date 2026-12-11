"""PlaceDetailsService and /api/places: cache (P5), daily cap (P6), 3 s budget, TTL, review queue, token, rate limit.
Fakes only: no Google, no Wikidata, no LLM."""

import json
import threading
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.main import create_app
from backend.app.places.budget import Budget, MemoryLedger
from backend.app.places.caps import DailyCap
from backend.app.places.service import PlaceDetailsService
from backend.app.places.store import InMemoryPlaceStore
from tests.monitor.conftest import TOKEN

FIX = Path(__file__).resolve().parents[1] / "fixtures" / "places"
GOOGLE = json.loads((FIX / "athirappilly_google.json").read_text(encoding="utf-8"))
STORED = {"poi_id": "thrissur_007", "name": "Athirappilly Waterfalls", "category": "nature",
          "latitude": 10.28500, "longitude": 76.56940}
SECRET = "test-places-key-123"


class FakeGoogle:
    def __init__(self, delay: float = 0.0):
        self.calls = 0
        self.delay = delay
        self.release = threading.Event()

    def find_id(self, name, lat, lon):
        self.calls += 1
        if self.delay:
            self.release.wait(self.delay)
        return GOOGLE["id"]

    def details(self, place_id, fields=None):
        self.calls += 1
        return GOOGLE


class Clock:
    def __init__(self):
        self.now = datetime(2026, 12, 10, 9, 0)

    def __call__(self):
        return self.now


def lookup(poi_id):
    if poi_id != "thrissur_007":
        raise KeyError(poi_id)
    return dict(STORED)


def service(google=None, cap=200, budget=3.0, clock=None):
    store = InMemoryPlaceStore()
    clock = clock or Clock()
    return PlaceDetailsService(lookup, store, google=google, budget=_budget(cap, clock),
                               clock=clock, budget_s=budget), store, clock


def _budget(cap, clock):
    return Budget(MemoryLedger(), clock=clock, caps={"high": cap, "mid": 3500, "low": 8000}, tight_pct=100)


def test_first_open_runs_the_stages_second_open_hits_the_cache():
    g = FakeGoogle()
    svc, store, _ = service(g)
    first = svc.get("thrissur_007")
    assert first["cache"] == "miss" and first["enrichment"] == "done" and first["stale"] is False
    place = first["place"]
    assert place["phone"] == "+914802769888" and place["provenance"]["phone"]["source"] == "google"
    assert place["rating"] == 4.6 and place["opening_hours"]["periods"]
    calls = g.calls
    second = svc.get("thrissur_007")
    assert second["cache"] == "hit" and g.calls == calls  # P5: no API call
    assert [r["source"] for r in store.raw("thrissur_007")] == ["google"]  # raw payload kept for audit


def test_over_the_daily_cap_the_cache_still_serves():
    g = FakeGoogle()
    clock = Clock()
    svc, store, _ = service(g, cap=1, clock=clock)
    assert svc.get("thrissur_007")["place"]["rating"] == 4.6
    clock.now += timedelta(days=8)  # hours TTL passed: wants a refresh, but the cap is used up today? (new day)
    svc.budget = _budget(0, clock)  # nothing left this month
    again = svc.get("thrissur_007")
    assert again["place"]["rating"] == 4.6  # P6: the cached Google fields are kept, not replaced by base only
    assert again["enrichment"] == "budget_paused" and g.calls == 2


def test_no_cache_and_no_cap_left_gives_the_base_record():
    svc, _, _ = service(FakeGoogle(), cap=0)
    out = svc.get("thrissur_007")
    assert out["enrichment"] == "budget_paused" and out["place"]["name"] == "Athirappilly Waterfalls"
    assert out["place"]["phone"] is None and out["place"]["rating"] is None  # unknown stays None


def test_without_a_key_it_is_base_only():
    out = service(None)[0].get("thrissur_007")
    assert out["enrichment"] == "base_only" and out["place"]["category"] == "natural_landscape"


def test_slow_enrichment_answers_within_the_budget_then_finishes_in_the_background():
    g = FakeGoogle(delay=5.0)
    svc, store, _ = service(g, budget=0.2)
    out = svc.get("thrissur_007")
    assert out["enrichment"] == "pending" and out["cache"] == "none"
    assert out["place"]["name"] == "Athirappilly Waterfalls" and out["place"]["phone"] is None
    g.release.set()
    svc.wait_idle()
    done = svc.get("thrissur_007")
    assert done["cache"] == "hit" and done["place"]["phone"] == "+914802769888"


def test_ttl_hours_seven_days():
    clock = Clock()
    svc, _, _ = service(FakeGoogle(), clock=clock)
    first = svc.get("thrissur_007")
    assert datetime.fromisoformat(first["expires_at"]) - datetime.fromisoformat(first["fetched_at"]) == timedelta(days=7)
    clock.now += timedelta(days=7, minutes=1)
    assert svc.get("thrissur_007")["cache"] == "miss"  # expired: re-run


def test_max_age_forces_a_fresher_record():
    clock = Clock()
    svc, _, _ = service(FakeGoogle(), clock=clock)
    svc.get("thrissur_007")
    clock.now += timedelta(hours=3)
    assert svc.get("thrissur_007", max_age=timedelta(hours=1))["cache"] == "miss"


def test_unknown_place_is_a_key_error():
    with pytest.raises(KeyError):
        service()[0].get("nowhere_001")


def test_review_approve_and_edit_write_audit_rows():
    svc, store, _ = service(None)
    svc.get("thrissur_007")
    payload = store.get("thrissur_007")["payload"]
    payload["requires_verification"] = True
    payload["verification_reasons"] = ["ambiguous_match"]
    store.put("thrissur_007", payload, True, 0.3, "2026-12-10T09:00:00", "2026-12-17T09:00:00")
    assert [r["poi_id"] for r in svc.review_queue()] == ["thrissur_007"]

    edited = svc.review("thrissur_007", "edit", {"phone": "+914802769888"}, note="called them")
    assert edited["place"]["phone"] == "+914802769888"
    assert edited["place"]["provenance"]["phone"] == {"source": "review", "fetched_at": "2026-12-10T09:00:00", "confidence": "verified"}
    assert edited["place"]["requires_verification"] is False and svc.review_queue() == []
    assert [r["action"] for r in store.reviews("thrissur_007")] == ["edit"]
    with pytest.raises(ValueError):
        svc.review("thrissur_007", "edit", {"provenance": {}})


def test_daily_cap_counts_per_day():
    store = InMemoryPlaceStore()
    today = [date(2026, 12, 10)]
    cap = DailyCap(store, "google_places", 2, lambda: today[0])
    assert [cap.take(), cap.take(), cap.take()] == [True, True, False] and cap.status()["left"] == 0
    today[0] = date(2026, 12, 11)
    assert cap.take() is True and cap.used() == 1


# ------------------------------------------------------------------ the API

@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("RECOMMENDER_MODE", "canned")
    monkeypatch.setenv("WEATHER_MODE", "mock")
    monkeypatch.setenv("MONITOR_TOKEN", TOKEN)
    monkeypatch.setenv("PLACES_RATE_PER_MIN", "1000")
    with TestClient(create_app()) as c:
        yield c


def test_api_place_details_and_404(client):
    r = client.get("/api/places/munnar_012")
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == {"place", "stale", "enrichment", "cache", "fetched_at", "expires_at",
                         "refresh", "budget", "attribution"}  # spec 11 added the last three
    assert body["place"]["id"] == "munnar_012" and body["enrichment"] == "base_only"
    assert client.get("/api/places/munnar_012").json()["cache"] == "hit"
    assert client.get("/api/places/nowhere_999").status_code == 404
    assert client.get("/api/places/..%2Fetc_1").status_code == 404


def test_api_review_needs_the_token_refresh_is_the_travellers(client):
    # spec 11: Refresh details is the traveller's button (budgeted, once per place per hour); without a key it says so
    r = client.post("/api/places/munnar_012/refresh")
    assert r.status_code == 200 and r.json()["refused"] == "no_key"
    assert client.post("/api/places/munnar_012/review", json={"action": "approve"}).status_code == 401
    r = client.post("/api/places/munnar_012/review", json={"action": "approve"}, headers={"X-Monitor-Token": TOKEN})
    assert r.status_code == 200 and r.json()["place"]["requires_verification"] is False
    assert client.post("/api/places/munnar_999/review", json={"action": "approve"},
                       headers={"X-Monitor-Token": TOKEN}).status_code == 404
    assert client.get("/api/places/review").status_code == 200
    usage = client.get("/api/places/usage").json()
    assert usage["google_places"]["limit"] == 700 and usage["google_configured"] is False


def test_api_rate_limit(client, monkeypatch):
    monkeypatch.setenv("PLACES_RATE_PER_MIN", "2")
    from backend.app.places import routes
    monkeypatch.setattr(routes, "_limit", routes._RateLimit())
    codes = [client.get("/api/places/munnar_012").status_code for _ in range(3)]
    assert codes == [200, 200, 429]


def test_the_key_never_reaches_a_response(monkeypatch):
    from backend.app.places.sources import GooglePlaces

    seen = {}

    def get(url, headers):
        seen["headers"] = headers
        return GOOGLE

    def post(url, headers, body):
        return {"places": [{"id": GOOGLE["id"], "location": GOOGLE["location"]}]}

    store = InMemoryPlaceStore()
    svc = PlaceDetailsService(lookup, store, google=GooglePlaces(SECRET, get=get, post=post))
    out = svc.get("thrissur_007")
    assert seen["headers"]["X-Goog-Api-Key"] == SECRET  # sent as a header to Google only
    assert "nationalPhoneNumber" in seen["headers"]["X-Goog-FieldMask"]  # the field mask, not "*"
    assert SECRET not in json.dumps(out) and SECRET not in json.dumps(store.raw("thrissur_007"))
