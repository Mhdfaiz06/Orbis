"""GET/POST /api/mode carry the contract's fields (docs/API_V2.md section 3) and sim_public_url (integration-v2, 2.1)."""

from tests.backend.test_runtime import MORNING, FakeSim
from tests.monitor.conftest import client  # noqa: F401 (fixture)

FIELDS = {"mode", "modes", "sim_url", "sim_reachable", "clock", "weather", "traffic", "ai", "ai_wanted", "gps",
          "sim_public_url", "traffic_provider_degraded"}


def test_live_report_has_every_contract_field(client, monkeypatch):  # noqa: F811
    monkeypatch.delenv("SIM_PUBLIC_URL", raising=False)
    body = client.get("/api/mode").json()
    assert set(body) == FIELDS
    assert body["mode"] == "live" and body["gps"] == "device" and body["weather"] == "mock"  # WEATHER_MODE=mock
    assert body["traffic"] == "osrm" and body["ai"] == "offline" and body["ai_wanted"] == "offline"  # canned
    assert body["clock"] and body["clock"][10] == "T"
    assert body["sim_public_url"] == body["sim_url"]


def test_sim_report_uses_the_simulator_clock_and_public_url(client, monkeypatch):  # noqa: F811
    monkeypatch.setenv("SIM_PUBLIC_URL", "https://sim.example.org/")
    client.app.state.runtime.client = FakeSim()
    body = client.post("/api/mode", json={"mode": "sim"}).json()
    assert body["mode"] == "sim" and body["sim_reachable"] is True and "warning" not in body
    assert body["clock"] == MORNING.isoformat()
    assert (body["weather"], body["traffic"], body["gps"]) == ("mock", "sim", "simulator")
    assert body["sim_public_url"] == "https://sim.example.org"


def test_unreachable_simulator_still_switches_with_a_warning_and_no_clock(client):  # noqa: F811
    down = FakeSim()
    down.down = True
    client.app.state.runtime.client = down
    body = client.post("/api/mode", json={"mode": "sim"}).json()
    assert body["mode"] == "sim" and body["sim_reachable"] is False and body["clock"] is None
    assert body["warning"].startswith("The simulator is not reachable at")
    assert down.calls == ["/sim/clock"]  # one probe, no second wait for the clock
    assert client.post("/api/mode", json={"mode": "live"}).json()["mode"] == "live"
