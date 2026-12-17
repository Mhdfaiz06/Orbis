"""Backend -> n8n Cloud webhook sync: the places go out, the rain windows come back to the agent. No network."""

import httpx
import pytest

from backend.app.monitor import n8n_bridge
from tests.monitor.conftest import TOKEN, rain_over_two, spans

URL = "/api/monitor/n8n-sync"
AUTH = {"X-Monitor-Token": TOKEN}
WEBHOOK = "https://example.app.n8n.cloud/webhook/orbis-weather"


@pytest.fixture(autouse=True)
def no_sync_thread(monkeypatch):
    # unset before the app starts, so the lifespan never starts the sync thread; tests set it afterwards
    monkeypatch.delenv("N8N_WEBHOOK_URL", raising=False)


class FakeWebhook:
    def __init__(self, reply=None, status=200, raises=None):
        self.reply, self.status, self.raises = reply, status, raises
        self.calls = []

    def __call__(self, url, json=None, headers=None, timeout=None):
        self.calls.append({"url": url, "json": json, "headers": headers, "timeout": timeout})
        if self.raises is not None:
            raise self.raises
        return httpx.Response(self.status, json=self.reply, request=httpx.Request("POST", url))


def use(monkeypatch, fake):
    monkeypatch.setenv("N8N_WEBHOOK_URL", WEBHOOK)
    monkeypatch.setattr(n8n_bridge.httpx, "post", fake)
    return fake


def rain_result(trip_id, start, end):
    return {"trip_id": trip_id, "environmental_data": {"weather": {"rain": {
        start.date().isoformat(): [[start.strftime("%H:%M"), end.strftime("%H:%M")]]}}}}


def test_manual_sync_needs_the_monitor_token(client, monkeypatch):
    fake = use(monkeypatch, FakeWebhook({"results": []}))
    assert client.post(URL).status_code == 401
    assert client.post(URL, headers={"X-Monitor-Token": "wrong"}).status_code == 401
    assert client.get(URL + "/last").status_code == 401
    assert fake.calls == []


def test_no_trips_skips_without_calling_n8n(client, monkeypatch):
    fake = use(monkeypatch, FakeWebhook({"results": []}))
    body = client.post(URL, headers=AUTH).json()
    assert body == {"sent": 0, "results": 0, "skipped": "no trips to watch"}
    assert fake.calls == []


def test_rain_over_an_outdoor_stop_reaches_the_agent_and_is_proposed(client, monitor, trip, monkeypatch):
    iid = trip["itinerary_id"]
    (start, end), _ = rain_over_two(monitor, iid)
    monitor.mock_rain = {}
    fake = use(monkeypatch, FakeWebhook({"results": [rain_result(iid, start, end)]}))

    response = client.post(URL, headers=AUTH)
    assert response.status_code == 200, response.text
    body = response.json()

    call = fake.calls[0]
    assert call["url"] == WEBHOOK and call["headers"] == {"X-Monitor-Token": TOKEN} and call["timeout"] == 90
    assert call["json"]["now"] and call["json"]["fetches"]
    assert {f["itinerary_id"] for f in call["json"]["fetches"]} == {iid}
    assert body["sent"] == len(call["json"]["fetches"])
    assert body["results"] == 1 and body["error"] is None
    assert body["agent"] == [{"trip_id": iid, "status": "proposed"}]

    # the agent ran inside the n8n.sync span (the console pipeline shows them as one trace)
    sync_span = spans(client, "n8n.sync")[-1]
    agent_span = spans(client, "agent.update")[-1]
    assert agent_span["parent_id"] == sync_span["span_id"] and agent_span["trace_id"] == sync_span["trace_id"]

    last = client.get(URL + "/last", headers=AUTH).json()
    assert last["result"] == body and last["last_run_at"] and last["configured"] is True

    again = client.post(URL, headers=AUTH).json()
    assert again["agent"] == [{"trip_id": iid, "status": "already_proposed"}]


def test_empty_results_mean_no_agent_call(client, trip, monkeypatch):
    use(monkeypatch, FakeWebhook({"results": []}))
    monkeypatch.setattr(n8n_bridge, "_agent_update", lambda *a: pytest.fail("the agent must not run"))
    body = client.post(URL, headers=AUTH).json()
    assert body["sent"] > 0 and body["results"] == 0 and body["agent"] == [] and body["error"] is None


@pytest.mark.parametrize("fake, expected", [
    (FakeWebhook({"message": "boom"}, status=500), "HTTP 500"),
    (FakeWebhook(raises=httpx.ReadTimeout("timed out")), "unreachable"),
    (FakeWebhook(raises=httpx.ConnectError("no route")), "unreachable"),
    (FakeWebhook(["not", "an", "object"]), "reply"),
])
def test_webhook_failures_come_back_as_error(client, trip, monkeypatch, fake, expected):
    use(monkeypatch, fake)
    monkeypatch.setattr(n8n_bridge, "_agent_update", lambda *a: pytest.fail("the agent must not run"))
    response = client.post(URL, headers=AUTH)
    assert response.status_code == 200, response.text
    body = response.json()
    assert expected in body["error"] and body["agent"] == [] and body["results"] == 0


def test_unknown_trip_from_n8n_is_an_agent_error_not_an_exception(client, trip, monkeypatch):
    use(monkeypatch, FakeWebhook({"results": [{"trip_id": "no-such-trip", "environmental_data": {}}]}))
    body = client.post(URL, headers=AUTH).json()
    assert body["agent"][0]["trip_id"] == "no-such-trip" and body["agent"][0]["status"] == "error"


def test_sync_thread_starts_only_with_a_webhook_url(client, monkeypatch):
    syncer = client.app.state.n8n_sync
    assert syncer.running is False and syncer.start() is False

    monkeypatch.setenv("N8N_WEBHOOK_URL", WEBHOOK)
    monkeypatch.setattr(n8n_bridge, "FIRST_RUN_DELAY_S", 3600)
    assert syncer.start() is True and syncer.running
    syncer.stop()
    assert not syncer.running


def test_live_weather_mode_skips_the_sync_without_calling_n8n(client, trip, monkeypatch):
    fake = use(monkeypatch, FakeWebhook({"results": []}))
    monkeypatch.setenv("WEATHER_MODE", "live")

    body = client.post(URL, headers=AUTH).json()

    assert body == {"sent": 0, "results": 0, "skipped": n8n_bridge.LIVE_SKIP}
    assert fake.calls == []
    assert n8n_bridge.N8nSync(None, None, lambda: None).start() is False  # no thread in live mode
