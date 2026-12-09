"""Live traffic (spec 6, phase 3): TomTomProvider with a fake HTTP client, the shared daily cap, /api/mode's
`traffic_provider_degraded`, and the monitor re-checking legs ahead in Live mode. No network."""

from datetime import datetime, timedelta

import pytest

from backend.app.places.caps import DailyCap
from backend.app.places.store import InMemoryPlaceStore
from backend.app.traffic.providers import GoogleProvider, OsrmProvider, TomTomProvider, make_provider
from tests.monitor.conftest import MORNING, TOKEN, client, monitor, trip  # noqa: F401 (fixtures)

A, B = (10.0889, 77.0595), (10.0270, 77.0590)
NOW = datetime(2026, 12, 10, 8, 0)


def tomtom_answer(live: int, free: int) -> dict:
    return {"routes": [{"summary": {"travelTimeInSeconds": live, "noTrafficTravelTimeInSeconds": free,
                                    "historicTrafficTravelTimeInSeconds": free, "lengthInMeters": 9000}}]}


class FakeGet:
    def __init__(self, answer=None, error=None):
        self.answer, self.error, self.calls = answer, error, []

    def __call__(self, url, params):
        self.calls.append((url, params))
        if self.error:
            raise self.error
        return self.answer


def test_tomtom_factor_is_live_over_free_flow_and_cached_per_15_minutes():
    get = FakeGet(tomtom_answer(900, 600))
    p = TomTomProvider("k", http_get=get, clock=lambda: NOW)
    assert p.minutes(A, B, NOW + timedelta(hours=2), 20.0) == pytest.approx(30.0)
    assert p.minutes(A, B, NOW + timedelta(hours=2, minutes=10), 20.0) == pytest.approx(30.0)  # same bucket
    assert len(get.calls) == 1
    url, params = get.calls[0]
    assert url.startswith("https://api.tomtom.com/routing/1/calculateRoute/10.0889,77.0595:10.027,77.059/json")
    assert params["traffic"] == "true" and params["computeTravelTimeFor"] == "all"
    assert params["departAt"] == "2026-12-10T10:00:00"


def test_tomtom_departure_in_the_past_is_moved_to_now():
    get = FakeGet(tomtom_answer(600, 600))
    TomTomProvider("k", http_get=get, clock=lambda: NOW).minutes(A, B, NOW - timedelta(hours=1), 10.0)
    assert get.calls[0][1]["departAt"] == "2026-12-10T08:01:00"


def test_tomtom_error_or_bad_answer_gives_the_planned_time(caplog):
    p = TomTomProvider("k", http_get=FakeGet(error=ConnectionError("down")), clock=lambda: NOW)
    assert p.minutes(A, B, NOW, 25.0) == 25.0
    assert "tomtom traffic unavailable" in caplog.text and "k" not in caplog.text.split("tomtom")[0][-3:]
    assert TomTomProvider("k", http_get=FakeGet({"routes": []}), clock=lambda: NOW).minutes(A, B, NOW, 25.0) == 25.0
    zero = TomTomProvider("k", http_get=FakeGet(tomtom_answer(600, 0)), clock=lambda: NOW)
    assert zero.minutes(A, B, NOW, 25.0) == 25.0


def test_tomtom_over_the_daily_cap_falls_back_and_says_degraded():
    store = InMemoryPlaceStore()
    cap = DailyCap(store, "traffic", 1, lambda: NOW.date())
    get = FakeGet(tomtom_answer(1200, 600))
    p = TomTomProvider("k", http_get=get, allow=cap.take, clock=lambda: NOW)
    assert p.minutes(A, B, NOW + timedelta(hours=1), 10.0) == pytest.approx(20.0)
    assert p.minutes(B, A, NOW + timedelta(hours=1), 10.0) == 10.0  # second leg: cap used up
    assert p.degraded is True and len(get.calls) == 1 and cap.used() == 1


def test_google_shares_the_cap():
    posts = []
    g = GoogleProvider("k", http_post=lambda *a: posts.append(a) or {}, allow=lambda: False)
    assert g.minutes(A, B, NOW, 12.0) == 12.0 and g.degraded is True and posts == []


def test_make_provider_tomtom():
    assert isinstance(make_provider("tomtom"), OsrmProvider)  # no key: osrm with a warning
    assert isinstance(make_provider("tomtom", tomtom_api_key="k", http_get=FakeGet()), TomTomProvider)
    with pytest.raises(ValueError):
        make_provider("waze")


def test_mode_reports_a_degraded_traffic_provider(client):  # noqa: F811
    assert client.get("/api/mode").json()["traffic_provider_degraded"] is False
    p = TomTomProvider("k", http_get=FakeGet(), allow=lambda: False)
    p.degraded = True
    client.app.state.planner.traffic_provider = p
    body = client.get("/api/mode").json()
    assert body["traffic_provider_degraded"] is True and body["traffic"] == "tomtom"


def test_live_mode_monitor_weighs_slow_legs_with_the_decision_score(client, monitor, trip):  # noqa: F811
    """Every leg 6x slower: the re-check finds the delay, and the decision score finds re-planning not worth it."""
    get = FakeGet(tomtom_answer(3600, 600))
    client.app.state.planner.traffic_provider = TomTomProvider("k", http_get=get, clock=lambda: MORNING)
    body = client.post("/api/monitor/tick", json={}, headers={"X-Monitor-Token": TOKEN}).json()
    assert body["proposals_created"] == [] and get.calls
    assert any("not worth it" in s["reason"] for s in body["skipped"]), body["skipped"]


class LegGet(FakeGet):
    """Slow only the leg that ends at `target` (TomTom URLs end with the destination)."""

    def __init__(self, target, factor):
        super().__init__()
        self.target, self.factor = target, factor

    def __call__(self, url, params):
        self.calls.append((url, params))
        slow = url.endswith(f":{self.target[0]},{self.target[1]}/json")
        return tomtom_answer(int(600 * self.factor) if slow else 600, 600)


def test_live_mode_monitor_proposes_when_a_slow_leg_breaks_a_closing_time(client, monitor, trip):  # noqa: F811
    from math import ceil

    from backend.app.monitor.traffic import closing_time

    stored = monitor.repository.get(trip["itinerary_id"])
    _, _, metas, _ = monitor.condition_inputs(stored)
    visits = stored.itinerary.daily_routes[1].visits
    index = next(i for i in range(len(visits) - 1, 0, -1) if closing_time(metas.get(visits[i].poi.id), visits[i].arrival_time))
    previous, last = visits[index - 1], visits[index]
    closes = closing_time(metas[last.poi.id], last.arrival_time)
    base = last.travel_time_from_previous
    factor = float(ceil(((closes - previous.departure_time).total_seconds() / 60 + 30) / base))
    get = LegGet((last.poi.location.latitude, last.poi.location.longitude), factor)
    client.app.state.planner.traffic_provider = TomTomProvider("k", http_get=get, clock=lambda: MORNING)

    body = client.post("/api/monitor/tick", json={}, headers={"X-Monitor-Token": TOKEN}).json()
    assert len(body["proposals_created"]) == 1, body
    (p,) = client.get("/api/proposals", params={"itinerary_id": trip["itinerary_id"], "status": "pending"}).json()
    assert p["reason"].startswith(f"Live traffic x{factor:.1f} (TomTom)") and f"on the way to {last.poi.name}" in p["reason"]
    assert [i["kind"] for i in p["impacts"]] == ["delay"] and p["impacts"][0]["poi_id"] == last.poi.id
    calls = len(get.calls)
    again = client.post("/api/monitor/tick", json={}, headers={"X-Monitor-Token": TOKEN}).json()
    assert again["proposals_created"] == [] and len(get.calls) == calls  # one proposal; the next check uses the cache


def test_live_mode_with_osrm_reads_no_traffic(client, monitor, trip):  # noqa: F811
    stored = monitor.repository.get(trip["itinerary_id"])
    impacts, warnings = monitor.traffic_impacts(stored, monitor.snapshot(stored, MORNING), MORNING)
    assert impacts == [] and warnings == []
