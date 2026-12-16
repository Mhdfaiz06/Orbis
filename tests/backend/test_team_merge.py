"""Spec 13 reconciliation: one Google budget for every Places call, scripts dry-run by default, insights and facts
agree, learned visits counted once per stage. Offline: fake transports, temp ledgers."""

from __future__ import annotations

from datetime import datetime

import pytest

from backend.app.places.budget import BUDGET_PAUSED, BUDGET_TIGHT, HIGH, KERALA, MID, Budget, MemoryLedger
from backend.app.places.fields import ENTERPRISE, PRO
from fetch_engine.sources.places_cap import DAILY_CAP_REFUSAL, make_places_daily_cap

NOW = datetime(2026, 12, 16, 10, 0, tzinfo=KERALA)


def _budget(**caps):
    return Budget(MemoryLedger(), clock=lambda: NOW, caps={HIGH: 700, MID: 3500, "low": 8000, **caps})


def _client(budget, calls):
    from backend.app.services.places_v3 import GooglePlaceSearchAndDetailsClient

    def get(url, headers):
        calls.append(("details", headers["X-Goog-FieldMask"]))
        return {"id": "ChIJ_1", "displayName": {"text": "Tea Park"}, "location": {"latitude": 10.1, "longitude": 77.1}}

    def post(url, headers, body):
        calls.append(("search", headers["X-Goog-FieldMask"]))
        return {"places": [{"id": "ChIJ_1", "displayName": {"text": "Tea Park"}, "location": {"latitude": 10.1, "longitude": 77.1}}]}

    return GooglePlaceSearchAndDetailsClient("test-key", get=get, post=post,
                                             daily_cap=make_places_daily_cap(budget=budget, limit=50))


def test_place_search_and_import_are_counted_in_the_shared_ledger_at_their_tier():
    budget, calls = _budget(), []
    client = _client(budget, calls)

    client.search_text("Tea Park", lat=10.1, lon=77.1)
    client.details("ChIJ_1")

    used = {t["tier"]: t["used"] for t in budget.status()["tiers"]}
    assert used == {HIGH: 1, MID: 1, "low": 0}  # search = Text Search Pro, import = Place Details Enterprise
    assert "rating" not in calls[0][1] and "userRatingCount" not in calls[0][1]  # the cheapest search mask
    logged = [(c["tier"], c["trigger"], c["status"]) for c in budget.ledger.calls()]
    assert (PRO, "user_add", "called") in logged and (ENTERPRISE, "user_add", "called") in logged


def test_a_paused_month_refuses_search_and_import_without_calling_google():
    from backend.app.services.places_v3 import PlaceQuotaExceededError

    budget, calls = _budget(**{HIGH: 0, MID: 0}), []
    client = _client(budget, calls)

    with pytest.raises(PlaceQuotaExceededError, match="monthly budget") as e:
        client.search_text("Tea Park")
    assert e.value.details["reason"] == BUDGET_PAUSED

    with pytest.raises(PlaceQuotaExceededError):
        client.details("ChIJ_1")
    assert calls == []


def test_scripts_stop_when_the_month_is_tight_but_active_trips_still_get_details():
    day = [1]
    budget = Budget(MemoryLedger(), clock=lambda: NOW.replace(day=day[0]), caps={HIGH: 10, MID: 3500, "low": 8000},
                    tight_pct=80)
    for d in range(1, 9):  # 8 of 10 used, one a day (the daily soft cap of a 10-call month is 1)
        day[0] = d
        assert budget.take(ENTERPRISE, "plan_commit") is None
    day[0] = 16

    script = make_places_daily_cap(budget=budget, tier=ENTERPRISE, limit=50)
    assert script.take() is False and script.last_refusal == BUDGET_TIGHT
    assert budget.take(ENTERPRISE, "day_of_travel") is None


def test_the_daily_cap_counts_every_google_call_of_the_day_not_only_the_scripts():
    budget = _budget()
    budget.take(ENTERPRISE, "plan_commit")  # a Place Details call from the app
    cap = make_places_daily_cap(budget=budget, limit=2)

    assert cap.used() == 1
    assert cap.take() is True
    assert cap.take() is False and cap.last_refusal == DAILY_CAP_REFUSAL
    assert cap.status() == {"counter": "google_places", "used": 2, "limit": 2, "left": 0}


def test_fetch_signals_is_a_dry_run_unless_asked_to_fetch(monkeypatch, tmp_path):
    import scripts.fetch_signals as fs

    seen = {}

    def fake_run(region, **kwargs):
        seen.update(kwargs)
        return {"dry_run": kwargs["dry_run"], "region": region, "total_pois": 0, "eligible_with_google_place_id": 0,
                "selected_for_fetch": 0, "skipped_no_google_place_id": 0, "written": 0, "errors": 0, "plan": []}

    monkeypatch.setattr(fs, "run_fetch_signals", fake_run)
    fs.main(["--region", "munnar", "--snapshot", str(tmp_path / "s.json")])
    assert seen["dry_run"] is True
    fs.main(["--region", "munnar", "--snapshot", str(tmp_path / "s.json"), "--fetch"])
    assert seen["dry_run"] is False


def test_match_google_places_is_a_dry_run_by_default():
    import inspect

    from scripts.match_google_places import run_match_cli

    assert inspect.signature(run_match_cli).parameters["dry_run"].default is True
