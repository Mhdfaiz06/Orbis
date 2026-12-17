"""GET /api/monitor/targets: what the n8n weather flow fetches, and the rain it sends back to the agent."""

from backend.app.conditions.models import point_key
from backend.app.conditions.weather import HOURLY_FIELDS, TIMEZONE
from tests.backend.test_edit_api import PREFS
from tests.monitor.conftest import MORNING, TOKEN, rain_over_two

URL = "/api/monitor/targets"
AUTH = {"X-Monitor-Token": TOKEN}


def test_targets_need_the_monitor_token(client, trip):
    assert client.get(URL).status_code == 401
    assert client.get(URL, headers={"X-Monitor-Token": "wrong"}).status_code == 401


def test_targets_list_the_planned_trip_and_one_fetch_per_place(client, trip):
    response = client.get(URL, headers=AUTH)
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["now"].startswith(MORNING.date().isoformat())
    target = next(t for t in body["targets"] if t["itinerary_id"] == trip["itinerary_id"])
    assert target["dates"][0] == MORNING.date().isoformat()
    assert target["start_date"] == target["dates"][0] and target["end_date"] == target["dates"][-1]

    points = target["points"]
    assert points and points[0]["role"] == "start"
    assert all(p["role"] == "stop" for p in points[1:])
    keys = [point_key(p["lat"], p["lon"]) for p in points]
    assert len(keys) == len(set(keys))

    rows = [f for f in body["fetches"] if f["itinerary_id"] == trip["itinerary_id"]]
    assert len(rows) == len(points)
    for row, point in zip(rows, points):
        assert (row["lat"], row["lon"], row["role"]) == (point["lat"], point["lon"], point["role"])
        assert row["start_date"] == target["start_date"] and row["end_date"] == target["end_date"]
        assert row["hourly"] == HOURLY_FIELDS and row["timezone"] == TIMEZONE
        assert row["dates"] == target["dates"] and row["version"] == target["version"]


def test_targets_filter_by_itinerary_and_404_for_unknown(client, trip):
    other = client.post("/api/plan", json={"preferences": PREFS, "region": "munnar"})
    assert other.status_code == 200, other.text
    assert len(client.get(URL, headers=AUTH).json()["targets"]) == 2

    body = client.get(URL, params={"itinerary_id": trip["itinerary_id"]}, headers=AUTH).json()
    assert [t["itinerary_id"] for t in body["targets"]] == [trip["itinerary_id"]]
    assert {f["itinerary_id"] for f in body["fetches"]} == {trip["itinerary_id"]}

    missing = client.get(URL, params={"itinerary_id": "no-such-trip"}, headers=AUTH)
    assert missing.status_code == 404, missing.text


def test_rain_sent_like_n8n_is_detected_by_the_agent(client, monitor, trip):
    iid = trip["itinerary_id"]
    (start, end), _ = rain_over_two(monitor, iid)
    monitor.mock_rain = {}

    response = client.post("/api/agent/environmental-update", headers=AUTH, json={
        "trip_id": iid,
        "environmental_data": {"weather": {"rain": {start.date().isoformat(): [[start.strftime("%H:%M"),
                                                                                  end.strftime("%H:%M")]]}}},
    })
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["impact_detected"] is True
    assert body["status"] in ("proposed", "already_proposed"), body
