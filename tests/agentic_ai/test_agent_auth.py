"""The agent's outside-report routes need X-Monitor-Token; the traveller's own closure report does not, and is limited
to a stop of that trip; the n8n bridge calls the agent in-process without a header. Offline."""

import logging

import pytest

from tests.monitor.conftest import TOKEN

ROUTES = ("/api/agent/environmental-update", "/environmental-update")


def body(trip):
    return {"trip_id": trip["itinerary_id"], "environmental_data": {}}


@pytest.mark.parametrize("url", ROUTES)
def test_outside_reports_need_the_monitor_token(client, trip, url, caplog):
    caplog.set_level(logging.DEBUG)

    missing = client.post(url, json=body(trip))
    wrong = client.post(url, json=body(trip), headers={"X-Monitor-Token": "not-the-token"})
    right = client.post(url, json=body(trip), headers={"X-Monitor-Token": TOKEN})

    assert missing.status_code == 401 and wrong.status_code == 401
    assert right.status_code == 200, right.text
    assert "not-the-token" not in wrong.text and TOKEN not in right.text
    assert TOKEN not in caplog.text and "not-the-token" not in caplog.text


@pytest.mark.parametrize("url", ROUTES)
def test_no_token_on_the_server_is_503(client, trip, url, monkeypatch):
    monkeypatch.delenv("MONITOR_TOKEN")
    response = client.post(url, json=body(trip), headers={"X-Monitor-Token": TOKEN})
    assert response.status_code == 503 and "MONITOR_TOKEN is not set" in response.json()["error"]["message"]


def test_the_traveller_reports_one_of_their_stops_closed_without_a_token(client, trip):
    stop = trip["days"][0]["visits"][1]
    iid = trip["itinerary_id"]

    response = client.post(f"/api/itineraries/{iid}/report-closure", json={"poi_id": stop["poi_id"], "reason": "Gate shut"})

    assert response.status_code == 200, response.text
    out = response.json()
    assert out["impact_detected"] is True and stop["poi_id"] in out["affected_activities"]
    assert out["status"] in ("proposed", "rejected")
    assert out["environmental_data"]["closures"] == [{"poi_id": stop["poi_id"], "status": "closed", "reason": "Gate shut"}]
    assert client.get(f"/api/itineraries/{iid}").json()["version"] == trip["version"]  # nothing changes until accepted


def test_the_traveller_route_only_takes_stops_of_that_trip(client, trip):
    response = client.post(f"/api/itineraries/{trip['itinerary_id']}/report-closure", json={"poi_id": "not_a_stop"})
    assert response.status_code == 422 and "not a stop of this trip" in response.json()["error"]["message"]

    missing = client.post("/api/itineraries/no-such-trip/report-closure", json={"poi_id": "x"})
    assert missing.status_code == 404
