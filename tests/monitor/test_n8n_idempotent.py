"""The n8n weather webhook is stateless: it sends the current rain windows every run. That is only safe because the
agent is idempotent: a repeated identical update never creates a second proposal. No network: fake webhook."""

import pytest

from backend.app.monitor import n8n_bridge
from tests.monitor.conftest import TOKEN, rain_over_two
from tests.monitor.test_n8n_bridge import WEBHOOK, FakeWebhook, rain_result

URL = "/api/monitor/n8n-sync"
AUTH = {"X-Monitor-Token": TOKEN}


@pytest.fixture(autouse=True)
def no_sync_thread(monkeypatch):
    monkeypatch.delenv("N8N_WEBHOOK_URL", raising=False)


def sync(client, monkeypatch, results):
    monkeypatch.setenv("N8N_WEBHOOK_URL", WEBHOOK)
    monkeypatch.setattr(n8n_bridge.httpx, "post", FakeWebhook({"results": results}))
    response = client.post(URL, headers=AUTH)
    assert response.status_code == 200, response.text
    return response.json()


def pending(client, iid):
    return client.get("/api/proposals", params={"itinerary_id": iid, "status": "pending"}).json()


def test_the_same_rain_sent_again_and_again_makes_one_proposal(client, monitor, trip, monkeypatch):
    iid = trip["itinerary_id"]
    (start, end), _ = rain_over_two(monitor, iid)
    monitor.mock_rain = {}
    result = rain_result(iid, start, end)

    statuses = [sync(client, monkeypatch, [result])["agent"][0]["status"] for _ in range(3)]

    assert statuses == ["proposed", "already_proposed", "already_proposed"]
    [proposal] = pending(client, iid)

    accepted = client.post(f"/api/proposals/{proposal['id']}/accept", json={"base_version": trip["version"]})
    assert accepted.status_code == 200, accepted.text

    # after the traveller accepted, the same report again changes nothing and proposes nothing new
    after = sync(client, monkeypatch, [result])["agent"][0]
    assert after["status"] in ("no_change", "no_impact"), after
    assert pending(client, iid) == []


def test_a_dry_day_clears_rain_reported_earlier(client, monitor, trip, monkeypatch):
    iid = trip["itinerary_id"]
    (start, end), _ = rain_over_two(monitor, iid)
    monitor.mock_rain = {}
    day = start.date()

    sync(client, monkeypatch, [rain_result(iid, start, end)])
    assert monitor.mock_rain[day]

    dry = {"trip_id": iid, "environmental_data": {"weather": {"rain": {day.isoformat(): []}}}}
    assert sync(client, monkeypatch, [dry])["agent"][0]["status"] != "error"
    assert monitor.mock_rain[day] == []


def test_a_dry_report_is_accepted_in_live_weather_mode_but_rain_is_not(client, trip, monkeypatch):
    iid = trip["itinerary_id"]
    day = trip["days"][0]["date"]
    monkeypatch.setenv("WEATHER_MODE", "live")

    dry = {"trip_id": iid, "environmental_data": {"weather": {"rain": {day: []}}}}
    assert sync(client, monkeypatch, [dry])["agent"][0]["status"] != "error"

    wet = {"trip_id": iid, "environmental_data": {"weather": {"rain": {day: [["10:00", "12:00"]]}}}}
    out = sync(client, monkeypatch, [wet])["agent"][0]
    assert out["status"] == "error" and "WEATHER_MODE=mock" in out["error"]
