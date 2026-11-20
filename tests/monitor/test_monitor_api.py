"""F3 acceptance and section 3 routes: proposals, consent, dedup, closures, delay, conditions, tick, spans."""

import json
from datetime import datetime, timedelta

from .conftest import MORNING, TOKEN, rain_over_two, spans


def check(client, iid):
    response = client.post(f"/api/itineraries/{iid}/check")
    assert response.status_code == 200, response.text
    return response.json()


def tick(client, ids=(), token=TOKEN):
    headers = {"X-Monitor-Token": token} if token is not None else {}
    return client.post("/api/monitor/tick", json={"itinerary_ids": list(ids)}, headers=headers)


def visits_of(itinerary, day=1):
    return {v["poi_id"]: v for v in itinerary["days"][day - 1]["visits"]}


def overlaps(visit, window, day_date):
    start = datetime.fromisoformat(f"{day_date}T{visit['arrival']}")
    end = datetime.fromisoformat(f"{day_date}T{visit['departure']}")
    return start < window[1] and window[0] < end


def test_rain_over_two_outdoor_stops_gives_exactly_one_proposal(client, monitor, trip):
    iid = trip["itinerary_id"]
    window, pair = rain_over_two(monitor, iid)

    body = check(client, iid)
    proposal = body["proposal"]

    assert proposal is not None, body["warnings"]
    assert sorted(i["poi_id"] for i in proposal["impacts"]) == sorted(pair)
    assert {i["kind"] for i in proposal["impacts"]} == {"rain"}
    assert proposal["status"] == "pending" and proposal["source"] == "monitor_rain"
    assert proposal["severity"] == "high"  # two stops in the rain
    assert proposal["base_version"] == 1 and proposal["preview_itinerary"]["version"] == 2
    assert proposal["explanation"] and proposal["explanation_source"] == "deterministic"
    pending = client.get("/api/proposals", params={"itinerary_id": iid, "status": "pending"}).json()
    assert [p["id"] for p in pending] == [proposal["id"]]

    # No change is applied without accept (rule C5).
    assert client.get(f"/api/itineraries/{iid}/head").json()["version"] == 1
    assert [v["source"] for v in client.get(f"/api/itineraries/{iid}/versions").json()] == ["plan"]

    # The same impact is not proposed again.
    assert check(client, iid)["skipped"] == "already proposed"
    assert len(client.get("/api/proposals", params={"itinerary_id": iid}).json()) == 1


def test_accept_applies_a_feasible_version_without_those_stops_in_the_rain(client, monitor, trip):
    iid = trip["itinerary_id"]
    window, pair = rain_over_two(monitor, iid)
    proposal = check(client, iid)["proposal"]

    response = client.post(f"/api/proposals/{proposal['id']}/accept", json={"base_version": 1})

    assert response.status_code == 200, response.text
    accepted = response.json()
    assert accepted["version"] == 2 and accepted["source"] == "monitor"
    assert accepted["feasible"], accepted["violations"]
    assert accepted["days"] == proposal["preview_itinerary"]["days"]
    day = next(d for d in trip["days"] if d["date"] == window[0].date().isoformat())
    day_date = day["date"]

    for poi_id in pair:
        visit = visits_of(accepted, day["day"]).get(poi_id)
        assert visit is None or not overlaps(visit, window, day_date), f"{poi_id} still in the rain"

    assert client.get("/api/proposals", params={"itinerary_id": iid}).json()[0]["status"] == "accepted"
    planned = {v["poi_id"] for d in trip["days"] for v in d["visits"]}
    for d in accepted["days"]:
        for v in d["visits"]:
            assert v["added_by"] == ("planner" if v["poi_id"] in planned else "monitor"), v["name"]
    assert check(client, iid)["skipped"] == "no impact"
    # Accepting twice is refused.
    again = client.post(f"/api/proposals/{proposal['id']}/accept", json={"base_version": 2})
    assert again.status_code == 409 and again.json()["error"]["details"]["proposal_status"] == "accepted"


def test_decline_then_tick_creates_no_new_proposal(client, monitor, trip):
    iid = trip["itinerary_id"]
    rain_over_two(monitor, iid)
    proposal = check(client, iid)["proposal"]

    declined = client.post(f"/api/proposals/{proposal['id']}/decline", json={"note": "We like the rain"})
    assert declined.status_code == 200 and declined.json()["status"] == "declined"

    response = tick(client, [iid])
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["checked"] == 1 and body["proposals_created"] == []
    assert body["skipped"] == [{"itinerary_id": iid, "reason": "declined"}]
    assert client.get(f"/api/itineraries/{iid}/head").json()["version"] == 1


def test_tick_with_no_ids_checks_every_itinerary(client, monitor, trip):
    rain_over_two(monitor, trip["itinerary_id"])

    body = tick(client).json()

    assert body["checked"] == 1 and len(body["proposals_created"]) == 1


def test_tick_needs_the_token(client, trip, monkeypatch):
    assert tick(client, token=None).status_code == 401
    assert tick(client, token="wrong").status_code == 401
    monkeypatch.delenv("MONITOR_TOKEN")
    response = tick(client)
    assert response.status_code == 503 and "MONITOR_TOKEN" in response.json()["error"]["message"]


def test_stale_accept_is_409_and_an_edit_supersedes_the_proposal(client, monitor, trip):
    iid = trip["itinerary_id"]
    rain_over_two(monitor, iid)
    proposal = check(client, iid)["proposal"]
    stop = trip["days"][1]["visits"][0]["poi_id"]

    edited = client.post(f"/api/itineraries/{iid}/edit",
                         json={"base_version": 1, "op": "set_note", "day": 2, "poi_id": stop, "note": "hi"})
    assert edited.json()["status"] == "applied"

    stale = client.post(f"/api/proposals/{proposal['id']}/accept", json={"base_version": 1})
    assert stale.status_code == 409 and stale.json()["error"]["details"]["head_version"] == 2

    current = client.post(f"/api/proposals/{proposal['id']}/accept", json={"base_version": 2})
    assert current.status_code == 409 and current.json()["error"]["details"]["proposal_status"] == "superseded"
    assert client.get(f"/api/itineraries/{iid}/head").json()["version"] == 2


def test_proposal_expires_when_the_first_affected_stop_starts(client, monitor, trip):
    iid = trip["itinerary_id"]
    rain_over_two(monitor, iid)
    proposal = check(client, iid)["proposal"]
    expires = datetime.fromisoformat(proposal["expires_at"])

    monitor.clock = lambda: expires + timedelta(minutes=1)
    listed = client.get("/api/proposals", params={"itinerary_id": iid}).json()

    assert listed[0]["status"] == "expired"
    assert client.post(f"/api/proposals/{proposal['id']}/accept", json={"base_version": 1}).status_code == 409


def test_llm_off_still_explains_and_bad_llm_wording_is_rejected(client, monitor, trip, monkeypatch):
    iid = trip["itinerary_id"]
    rain_over_two(monitor, iid)
    monkeypatch.setenv("MONITOR_EXPLAIN", "llm")
    in_trip = {v["name"] for d in trip["days"] for v in d["visits"]}
    stranger = next(p["name"] for p in monitor.planner._load_pois("munnar")
                    if p["category"] == "adventure" and p["name"] not in in_trip)  # rain-avoid: never added in rain
    monitor.llm = lambda prompt: json.dumps({"explanation": f"Rain is coming, so visit {stranger} instead."})

    proposal = check(client, iid)["proposal"]

    assert proposal["explanation_source"] == "deterministic"
    assert proposal["explanation"].startswith("Rain is forecast")
    assert stranger not in proposal["explanation"]


def test_validator_failing_twice_gives_no_change_and_a_warning(client, monitor, trip):
    iid = trip["itinerary_id"]
    rain_over_two(monitor, iid)
    calls = []

    def always_bad(candidate, snapshot, groups, now):
        calls.append(1)
        return ["test validator says no"]

    monitor.validator = always_bad
    body = check(client, iid)

    assert body["proposal"] is None and len(calls) == 2
    assert any("No change proposed" in w and "2 attempt" in w for w in body["warnings"])
    assert client.get("/api/proposals", params={"itinerary_id": iid}).json() == []
    assert client.get(f"/api/itineraries/{iid}/head").json()["version"] == 1
    assert [s["stage"] for s in spans(client)].count("monitor.propose") == 2


def test_monitor_spans_in_order(client, monitor, trip):
    rain_over_two(monitor, trip["itinerary_id"])
    tick(client, [trip["itinerary_id"]])

    stages = [s["stage"] for s in spans(client)]

    assert stages == ["monitor.tick", "monitor.ingest", "monitor.impact", "monitor.decide", "monitor.propose",
                      "monitor.validate", "monitor.notify"]


def test_no_impact_without_weather(client, trip):
    body = check(client, trip["itinerary_id"])
    assert body["proposal"] is None and body["skipped"] == "no impact"


def test_manual_closure_gives_a_high_closure_proposal(client, monitor, trip):
    iid = trip["itinerary_id"]
    stop = trip["days"][0]["visits"][1]
    day = trip["days"][0]["date"]
    created = client.post("/api/conditions/closures", json={
        "poi_id": stop["poi_id"], "from": f"{day}T00:00", "to": f"{day}T23:59", "reason": "Road blocked"})
    assert created.status_code == 200, created.text
    closure = created.json()
    assert [c["id"] for c in client.get("/api/conditions/closures", params={"region": "munnar"}).json()] == [closure["id"]]

    conditions = client.get(f"/api/itineraries/{iid}/conditions").json()
    assert next(s for s in conditions["stops"] if s["poi_id"] == stop["poi_id"])["status"] == "closed"

    proposal = check(client, iid)["proposal"]
    assert proposal["source"] == "monitor_closure" and proposal["severity"] == "high"
    assert [i["poi_id"] for i in proposal["impacts"]] == [stop["poi_id"]]
    assert stop["poi_id"] not in visits_of(proposal["preview_itinerary"])

    assert client.delete(f"/api/conditions/closures/{closure['id']}").status_code == 204
    assert client.delete(f"/api/conditions/closures/{closure['id']}").status_code == 404


def test_closure_for_an_unknown_place_is_refused(client):
    response = client.post("/api/conditions/closures", json={
        "poi_id": "munnar_999999", "from": "2026-11-03T00:00", "to": "2026-11-03T23:59", "reason": "x"})
    assert response.status_code == 422


def test_delay_proposal_and_commit(client, monitor, trip):
    iid = trip["itinerary_id"]
    first = trip["days"][0]["visits"][0]
    monitor.clock = lambda: datetime.fromisoformat(f"{trip['days'][0]['date']}T{first['arrival']}")

    proposed = client.post(f"/api/itineraries/{iid}/delay", json={"minutes": 40, "from_time": first["arrival"], "day": 1})
    assert proposed.status_code == 200, proposed.text
    body = proposed.json()
    assert body["status"] == "proposal" and body["proposal"]["source"] == "user_delay"
    assert client.get(f"/api/itineraries/{iid}/head").json()["version"] == 1

    applied = client.post(f"/api/itineraries/{iid}/delay",
                          json={"minutes": 40, "from_time": first["arrival"], "day": 1, "commit": True}).json()
    assert applied["status"] == "applied" and applied["version"] == 2
    assert client.get(f"/api/itineraries/{iid}/versions").json()[-1]["source"] == "user_edit"
    before = [v["arrival"] for v in trip["days"][0]["visits"][1:]]
    after = {v["poi_id"]: v["arrival"] for v in applied["itinerary"]["days"][0]["visits"]}
    kept = [(b, after[v["poi_id"]]) for b, v in zip(before, trip["days"][0]["visits"][1:]) if v["poi_id"] in after]
    assert kept and all(a > b for b, a in kept), "later stops moved later"


def test_conditions_route_shape(client, trip):
    body = client.get(f"/api/itineraries/{trip['itinerary_id']}/conditions").json()

    assert body["sources"]["weather"] == "mock"
    assert [d["day"] for d in body["days"]] == [1, 2]
    assert {s["poi_id"] for s in body["stops"]} == {v["poi_id"] for d in trip["days"] for v in d["visits"]}
    assert client.get("/api/itineraries/missing/conditions").status_code == 404


def test_mock_weather_only_in_mock_mode(client, monkeypatch):
    assert client.post("/api/monitor/mock-weather", json={"rain": {"2026-11-03": [["10:00", "12:00"]]}}).status_code == 200
    monkeypatch.setenv("WEATHER_MODE", "live")
    assert client.post("/api/monitor/mock-weather", json={"rain": {}}).status_code == 409


def test_unknown_proposal_is_404(client):
    assert client.post("/api/proposals/p_missing/accept", json={"base_version": 1}).status_code == 404
    assert client.post("/api/proposals/p_missing/decline", json={}).status_code == 404


def test_lookahead_ignores_stops_after_the_window(client, monitor, trip, monkeypatch):
    rain_over_two(monitor, trip["itinerary_id"])
    monkeypatch.setenv("MONITOR_LOOKAHEAD_HOURS", "1")  # 07:00-08:00 on day 1: no stop starts before 08:00

    assert check(client, trip["itinerary_id"])["skipped"] == "no impact"
    assert MORNING.hour == 7
