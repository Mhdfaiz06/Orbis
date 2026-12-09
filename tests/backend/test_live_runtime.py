"""Live tracking follows the runtime (decision C2): in sim mode GET /live reads the simulator's traveller and clock,
POST /position is refused (409); switching back to live accepts phone positions again. backend/app/runtime/live_ports.py"""

from datetime import timedelta

from tests.backend.test_runtime import FakeSim
from tests.monitor.conftest import client, monitor, trip  # noqa: F401 (fixtures)


def _first_stop(monitor, trip):  # noqa: F811
    return monitor.repository.get(trip["itinerary_id"]).itinerary.daily_routes[1].visits[0]


def test_sim_mode_reads_the_simulated_traveller_and_refuses_phone_posts(client, monitor, trip):  # noqa: F811
    iid = trip["itinerary_id"]
    stop = _first_stop(monitor, trip)
    lat, lon = stop.poi.location.latitude, stop.poi.location.longitude
    during = stop.arrival_time + timedelta(minutes=5)

    fake = FakeSim()
    fake.now = during
    fake.position = {"itinerary_id": iid, "at": during.isoformat(), "lat": lat, "lon": lon, "status": "at_stop",
                     "poi_id": stop.poi.id, "simulated": True}
    client.app.state.runtime.client = fake
    assert client.post("/api/mode", json={"mode": "sim"}).json()["mode"] == "sim"

    state = client.get(f"/api/itineraries/{iid}/live").json()
    assert state["status"] == "at_stop" and state["current_poi_id"] == stop.poi.id, state
    assert "/sim/position" in fake.calls

    r = client.post(f"/api/itineraries/{iid}/position", json={"lat": lat, "lon": lon})
    assert r.status_code == 409, r.text

    assert client.post("/api/mode", json={"mode": "live"}).json()["mode"] == "live"
    r = client.post(f"/api/itineraries/{iid}/position", json={"lat": lat, "lon": lon})
    assert r.status_code == 200, r.text


def test_sim_mode_without_a_simulated_traveller_is_not_an_error(client, monitor, trip):  # noqa: F811
    fake = FakeSim()
    fake.now = _first_stop(monitor, trip).arrival_time - timedelta(hours=3)
    fake.position = None  # the simulator answers 404: nobody follows this trip
    client.app.state.runtime.client = fake
    client.post("/api/mode", json={"mode": "sim"})
    r = client.get(f"/api/itineraries/{trip['itinerary_id']}/live")
    assert r.status_code == 200, r.text
    assert set(r.json()) == {"itinerary_id", "day", "status", "current_poi_id", "next_poi_id", "minutes_behind", "eta_next",
                             "pending_proposal_id"}


def test_sim_mode_with_the_simulator_down_is_a_plain_503(client, trip):  # noqa: F811
    down = FakeSim()
    down.down = True
    client.app.state.runtime.client = down
    client.post("/api/mode", json={"mode": "sim"})
    r = client.get(f"/api/itineraries/{trip['itinerary_id']}/live")
    assert r.status_code == 503 and r.json()["error"]["code"] == "unavailable", r.text
