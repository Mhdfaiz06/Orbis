"""Endpoints the traveller app calls that no teammate branch had (docs/webapp/4_CLAUDE_CODE_PROMPT.md step 1.4):
GET /api/notifications, GET /api/itineraries/{id}/checkup, GET /api/push/key, POST /api/push/subscribe, and the monitor
loop dispatching reminders by itself. Offline: canned ranking, mock weather, haversine routing, no simulator."""

from datetime import timedelta

import pytest

from backend.app.push.service import NOT_SET_UP, PushService, make_push_service
from tests.monitor.conftest import TOKEN, client, monitor, trip  # noqa: F401 (fixtures)


def _leave_now_time(monitor, itinerary_id):  # noqa: F811
    """A moment inside the leave-now window of day 1's first stop."""
    first = monitor.repository.get(itinerary_id).itinerary.daily_routes[1].visits[0]
    return first.arrival_time - timedelta(minutes=int(first.travel_time_from_previous or 0) + 5)


def _dispatch(client, **body):  # noqa: F811
    return client.post("/api/reminders/dispatch", json=body or None, headers={"X-Monitor-Token": TOKEN})


# -- notifications --------------------------------------------------------------------------------------------


def test_dispatch_needs_no_body_and_each_reminder_becomes_one_notification(client, monitor, trip):  # noqa: F811
    iid = trip["itinerary_id"]
    monitor.clock = lambda: _leave_now_time(monitor, iid)

    r = client.post("/api/reminders/dispatch", headers={"X-Monitor-Token": TOKEN})  # no body at all (contract)
    assert r.status_code == 200, r.text
    assert r.json()["count"] == 1

    notes = client.get("/api/notifications", params={"itinerary_id": iid}).json()
    assert len(notes) == 1
    (n,) = notes
    assert set(n) == {"id", "at", "kind", "title", "body", "severity", "poi_id", "sim"}
    assert n["kind"] == "leave_now" and n["title"].startswith("Time to leave for ") and n["severity"] == "info"
    assert n["sim"] == 0 and n["body"].startswith("Leave ")

    assert _dispatch(client).json()["count"] == 0  # sent once, so no second notification
    assert len(client.get("/api/notifications", params={"itinerary_id": iid}).json()) == 1
    assert client.get("/api/notifications", params={"itinerary_id": iid, "since": n["id"]}).json() == []
    assert client.get("/api/notifications", params={"itinerary_id": "other"}).json() == []


def test_notifications_need_an_itinerary_id(client):  # noqa: F811
    assert client.get("/api/notifications").status_code == 422


def test_monitor_loop_dispatches_reminders_without_n8n(client, monitor, trip):  # noqa: F811
    iid = trip["itinerary_id"]
    at = _leave_now_time(monitor, iid)
    monitor.clock = lambda: at

    result = client.app.state.monitor_loop.step(now=at)
    assert result["error"] is None
    kinds = [n["kind"] for n in client.get("/api/notifications", params={"itinerary_id": iid}).json()]
    assert kinds == ["leave_now"]


def test_a_failing_reminder_hook_is_reported_not_raised(client, monitor, trip):  # noqa: F811
    loop = client.app.state.monitor_loop

    def boom(now):
        raise RuntimeError("dispatcher down")

    loop.after_step = boom
    result = loop.step(now=_leave_now_time(monitor, trip["itinerary_id"]))
    assert any(w.startswith("reminders: RuntimeError") for w in result["warnings"])


# -- check-up -------------------------------------------------------------------------------------------------


def test_checkup_is_a_list_of_plain_checks(client, trip):  # noqa: F811
    r = client.get(f"/api/itineraries/{trip['itinerary_id']}/checkup")
    assert r.status_code == 200, r.text
    assert isinstance(r.json(), list)
    for item in r.json():
        assert set(item) == {"id", "severity", "text", "day"}
        assert item["severity"] in ("info", "warn") and item["text"]


def test_checkup_names_a_closed_stop(client, monitor, trip):  # noqa: F811
    stop = monitor.repository.get(trip["itinerary_id"]).itinerary.daily_routes[1].visits[0]
    day1 = stop.arrival_time.date().isoformat()
    r = client.post("/api/conditions/closures", json={"poi_id": stop.poi.id, "from": f"{day1}T00:00:00",
                                                      "to": f"{day1}T23:59:00", "reason": "Landslide"},
                    headers={"X-Monitor-Token": TOKEN})
    assert r.status_code in (200, 201), r.text

    checks = client.get(f"/api/itineraries/{trip['itinerary_id']}/checkup").json()
    closed = [c for c in checks if c["id"] == f"closed_day1_{stop.poi.id}"]
    assert closed == [{"id": f"closed_day1_{stop.poi.id}", "severity": "warn", "day": 1,
                       "text": f"{stop.poi.name} is closed on day 1."}]


def test_checkup_unknown_itinerary_is_404(client):  # noqa: F811
    assert client.get("/api/itineraries/nope/checkup").status_code == 404


def test_checkup_survives_unreadable_conditions(client, monitor, trip, monkeypatch):  # noqa: F811
    from backend.app.reminders import routes as reminder_routes

    def down(*_a, **_k):
        raise RuntimeError("forecast down")

    monkeypatch.setattr(reminder_routes, "compute_conditions", down)
    checks = client.get(f"/api/itineraries/{trip['itinerary_id']}/checkup").json()
    assert {"id": "conditions_unavailable", "severity": "info", "day": None,
            "text": "Opening hours and weather could not be checked just now."} in checks


# -- push -----------------------------------------------------------------------------------------------------


def test_push_is_not_set_up_without_vapid_keys(client):  # noqa: F811
    r = client.get("/api/push/key")
    assert r.status_code == 503 and r.json()["error"]["message"].startswith(NOT_SET_UP)
    assert client.post("/api/push/subscribe", json={"endpoint": "https://push.test/a", "keys": {}}).status_code == 503
    assert client.post("/api/push/subscribe", json={"keys": {}}).status_code == 422


def test_make_push_service_without_keys(monkeypatch):
    monkeypatch.delenv("VAPID_PUBLIC_KEY", raising=False)
    monkeypatch.delenv("VAPID_PRIVATE_KEY", raising=False)
    assert make_push_service() == (None, NOT_SET_UP)


class _Gone(Exception):
    def __init__(self, status):
        super().__init__(f"HTTP {status}")
        self.response = type("R", (), {"status_code": status})()


def test_push_key_subscribe_and_dead_phones_are_removed(client, monitor, trip):  # noqa: F811
    sent = []

    def fake_webpush(subscription_info, data, vapid_private_key, vapid_claims):
        if subscription_info["endpoint"].endswith("/dead"):
            raise _Gone(410)
        sent.append((subscription_info["endpoint"], data))

    service = PushService("PUBLIC", "PRIVATE", "mailto:test@example.invalid", fake_webpush)
    client.app.state.push = service
    client.app.state.reminders.push = service

    assert client.get("/api/push/key").json() == {"key": "PUBLIC"}
    for end in ("https://push.test/dead", "https://push.test/ok"):
        assert client.post("/api/push/subscribe", json={"endpoint": end, "keys": {"p256dh": "x", "auth": "y"}}).json() == {"ok": True}
    assert service.count == 2

    monitor.clock = lambda: _leave_now_time(monitor, trip["itinerary_id"])
    assert _dispatch(client).json()["count"] == 1
    assert [e for e, _ in sent] == ["https://push.test/ok"]  # the dead phone did not stop delivery
    assert '"tag": "leave_now"' in sent[0][1] and '"title": "Time to leave for ' in sent[0][1]
    assert service.count == 1  # 410 removed it


@pytest.mark.parametrize("body", [{"endpoint": "http://insecure.test/x"}, {"endpoint": 5}])
def test_subscribe_needs_an_https_endpoint(client, body):  # noqa: F811
    client.app.state.push = PushService("P", "Q", "mailto:x@example.invalid", lambda **k: None)
    assert client.post("/api/push/subscribe", json=body).status_code == 422
