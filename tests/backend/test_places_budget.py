"""Spec 11 phase 1: field policy (fields.py), the persisted ledger and monthly caps (budget.py), /api/places/budget.
A fake Google transport only: no real calls."""

from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from backend.app.main import create_app
from backend.app.places import sources
from backend.app.places.budget import (BUDGET_PAUSED, BUDGET_TIGHT, DAILY_CAP, HIGH, Budget, MemoryLedger,
                                       SqliteLedger)
from backend.app.places.fields import (ATMOSPHERE, ENTERPRISE, FORBIDDEN, G1, G2, G3, G4, IDS_ONLY, PRO,
                                       SEARCH_FIELDS, build_mask, search_tier_of, tier_of)
from backend.app.places.sources import GooglePlaces

SECRET = "test-places-key-123"


class Transport:
    """Records every request the client sends; answers like Google would for one place."""

    def __init__(self):
        self.sent = []

    def post(self, url, headers, body):
        self.sent.append(("POST", url, headers["X-Goog-FieldMask"], body))
        return {"places": [{"id": "ChIJtest"}]}

    def get(self, url, headers):
        self.sent.append(("GET", url, headers["X-Goog-FieldMask"], None))
        return {"id": "ChIJtest", "displayName": {"text": "Test"}}


def test_masks_never_ask_for_reviews_photos_or_atmosphere():
    for groups in ([G1], [G2], [G3], [G4], [G1, G2, G3, G4]):
        fields, _ = build_mask(groups, current_hours=True)
        assert not FORBIDDEN.intersection(fields), groups
    assert "reservable" not in sources.DETAIL_FIELDS and "reviews" not in sources.DETAIL_FIELDS
    with pytest.raises(KeyError):
        build_mask(["G9"])  # no such group: nothing is sent


def test_the_tier_counted_is_the_highest_field_in_the_mask():
    assert build_mask([G1])[1] == PRO, "status group: Pro"
    assert build_mask([G2])[1] == build_mask([G3])[1] == build_mask([G4])[1] == ENTERPRISE
    assert build_mask([G1, G2, G3, G4])[1] == ENTERPRISE, "one Enterprise field bills the whole call at Enterprise"
    assert tier_of(["id", "reservable"]) == ATMOSPHERE and tier_of(["id", "location"]) == "essentials"
    assert search_tier_of(SEARCH_FIELDS) == IDS_ONLY, "the place-id search is the free IDs Only SKU"
    assert search_tier_of(["places.id", "places.location"]) == PRO and search_tier_of(["places.displayName"]) == PRO


def test_the_client_sends_the_ids_only_search_and_the_requested_mask():
    t = Transport()
    g = GooglePlaces(SECRET, get=t.get, post=t.post)
    assert g.find_id("Test", 10.0, 77.0) == "ChIJtest"
    fields, tier = build_mask([G2])
    g.details("ChIJtest", fields)
    (m1, _, mask1, body), (m2, url2, mask2, _) = t.sent
    assert m1 == "POST" and mask1 == "places.id" and "rectangle" in body["locationRestriction"]
    assert m2 == "GET" and url2.endswith("/ChIJtest") and mask2 == "id,regularOpeningHours" and tier == ENTERPRISE


class Clock:
    def __init__(self, at):
        self.now = at

    def __call__(self):
        return self.now


def test_monthly_cap_blocks_and_the_month_rolls_over_in_kerala_time():
    clock = Clock(datetime(2026, 12, 30, 10, 0))
    b = Budget(MemoryLedger(), clock=clock, caps={"high": 2, "mid": 10, "low": 10}, tight_pct=100)
    assert b.take(ENTERPRISE, "plan_commit") is None  # day cap is 1 at this size: one a day
    clock.now = datetime(2026, 12, 31, 23, 50)
    assert b.take(ENTERPRISE, "plan_commit") is None
    assert b.take(ENTERPRISE, "plan_commit") == BUDGET_PAUSED and b.status()["paused"] is True
    assert b.take(IDS_ONLY, "sheet_open") is None, "the free IDs-only SKU is never capped"
    clock.now = datetime(2027, 1, 1, 0, 5)  # Kerala midnight passed: a new month
    assert b.take(ENTERPRISE, "plan_commit") is None and b.status()["tiers"][0]["used"] == 1
    assert b.status()["month"] == "2027-01" and b.status()["days_left"] == 31


def test_daily_soft_cap_stops_a_burst():
    clock = Clock(datetime(2026, 12, 10, 9, 0))
    b = Budget(MemoryLedger(), clock=clock, caps={"high": 30, "mid": 10, "low": 10}, tight_pct=100)
    assert b.day_cap(HIGH) == 2, "30 / 30 x 2"
    assert [b.take(ENTERPRISE, "sheet_open") for _ in range(3)] == [None, None, DAILY_CAP]
    clock.now = datetime(2026, 12, 11, 9, 0)
    assert b.take(ENTERPRISE, "sheet_open") is None


def test_a_tight_budget_keeps_calls_for_the_active_trip():
    b = Budget(MemoryLedger(), clock=Clock(datetime(2026, 12, 10, 9)), caps={"high": 300, "mid": 10, "low": 10}, tight_pct=1)
    assert [b.take(ENTERPRISE, "sheet_open") for _ in range(3)] == [None, None, None]
    assert b.take(ENTERPRISE, "sheet_open") == BUDGET_TIGHT, "1 % used: browsing stops"
    assert b.take(ENTERPRISE, "plan_commit") is None and b.take(ENTERPRISE, "day_of_travel") is None


def test_the_ledger_survives_a_restart(tmp_path):
    path = tmp_path / "ledger.sqlite3"
    clock = Clock(datetime(2026, 12, 10, 9, 0))
    first = Budget(SqliteLedger(path), clock=clock, caps={"high": 3, "mid": 10, "low": 10}, tight_pct=100)
    assert first.take(ENTERPRISE, "plan_commit") is None and first.take(PRO, "plan_commit") is None
    first.log("ChIJx", "G1,G2", ENTERPRISE, "plan_commit", "ok", 120)
    again = Budget(SqliteLedger(path), clock=clock, caps={"high": 3, "mid": 10, "low": 10}, tight_pct=100)
    tiers = {t["tier"]: t["used"] for t in again.status()["tiers"]}
    assert tiers == {"high": 1, "mid": 1, "low": 0}
    assert again.ledger.calls()[0] == {"ts": "2026-12-10T09:00:00", "place_id": "ChIJx", "groups": "G1,G2",
                                       "tier": ENTERPRISE, "trigger": "plan_commit", "status": "ok", "ms": 120}


def test_budget_route_is_accurate_after_a_restart(tmp_path, monkeypatch):
    monkeypatch.setenv("RECOMMENDER_MODE", "canned")
    monkeypatch.setenv("WEATHER_MODE", "mock")
    monkeypatch.setenv("PLACES_LEDGER_PATH", str(tmp_path / "ledger.sqlite3"))
    monkeypatch.setenv("PLACES_MONTHLY_CAP_HIGH", "5")
    monkeypatch.delenv("GOOGLE_PLACES_API_KEY", raising=False)
    monkeypatch.delenv("ITINERARY_STORE", raising=False)
    with TestClient(create_app()) as c:
        c.app.state.places.budget.take(ENTERPRISE, "plan_commit")
        first = c.get("/api/places/budget").json()
    with TestClient(create_app()) as c:
        body = c.get("/api/places/budget").json()
        providers = {p["id"]: p for p in c.get("/api/providers").json()["providers"]}
    assert first["tiers"][0]["used"] == body["tiers"][0]["used"] == 1 and body["tiers"][0]["cap"] == 5
    assert body["paused"] is False and body["days_left"] >= 1
    g = providers["google_places"]
    assert g["status"] == "warning" and "1 / 5" in g["note"] and "No key" in g["note"]
