"""Environmental-update agent: closures by name or id, rain, delay, consent, idempotency, validation, spans."""

from datetime import datetime

from agentic_ai.app.validator import validate_itinerary
from tests.monitor.conftest import TOKEN, rain_over_two

URL = "/api/agent/environmental-update"
AUTH = {"X-Monitor-Token": TOKEN}


def update(client, trip_id, **data):
    response = client.post(URL, headers=AUTH, json={"trip_id": trip_id, "environmental_data": data})
    assert response.status_code == 200, response.text
    return response.json()


def stops(itinerary):
    return [a["id"] for a in itinerary["activities"]]


def test_closure_by_location_name_proposes_a_replan_without_that_stop(client, trip):
    iid = trip["itinerary_id"]
    stop = trip["days"][0]["visits"][1]

    body = update(client, iid, closures=[{"location": stop["name"].upper(), "status": "closed", "reason": "Landslide"}])

    assert body["status"] == "proposed", body
    assert body["impact_detected"] and body["replanning_required"]
    assert body["affected_activities"] == [stop["poi_id"]]
    assert [c["type"] for c in body["constraints"]] == ["remove_activity"]
    assert body["validation_result"]["valid"] is True
    assert stop["poi_id"] in stops(body["itinerary"])
    assert stop["poi_id"] not in stops(body["updated_itinerary"])
    assert body["proposal"]["source"] == "monitor_closure" and body["proposal"]["status"] == "pending"

    # consent: nothing changes until the proposal is accepted
    assert client.get(f"/api/itineraries/{iid}/head").json()["version"] == 1
    pending = client.get("/api/proposals", params={"itinerary_id": iid, "status": "pending"}).json()
    assert [p["id"] for p in pending] == [body["proposal"]["id"]]

    accepted = client.post(f"/api/proposals/{body['proposal']['id']}/accept", json={"base_version": 1})
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["version"] == 2
    assert stop["poi_id"] not in [v["poi_id"] for d in accepted.json()["days"] for v in d["visits"]]


def test_every_stop_of_the_replan_is_a_verified_place(client, monitor, trip):
    stop = trip["days"][0]["visits"][0]
    body = update(client, trip["itinerary_id"], closures=[{"poi_id": stop["poi_id"]}])
    verified = {row["poi_id"] for row in monitor.planner._load_pois("munnar")}

    assert body["status"] == "proposed", body
    assert set(stops(body["updated_itinerary"])) <= verified


def test_the_same_update_twice_gives_the_same_proposal_and_one_closure(client, trip):
    iid = trip["itinerary_id"]
    stop = trip["days"][0]["visits"][1]
    closure = [{"poi_id": stop["poi_id"], "reason": "Road blocked"}]

    first = update(client, iid, closures=closure)
    second = update(client, iid, closures=closure)

    assert second["status"] == "already_proposed", second
    assert second["proposal"]["id"] == first["proposal"]["id"]
    assert len(first["applied"]["closures_added"]) == 1 and second["applied"]["closures_added"] == []
    assert len(client.get("/api/conditions/closures", params={"region": "munnar"}).json()) == 1


def test_unknown_place_is_refused_and_nothing_is_registered(client, trip):
    response = client.post(URL, headers=AUTH, json={"trip_id": trip["itinerary_id"],
                                      "environmental_data": {"closures": [{"location": "Tea Garden Visit"}]}})

    assert response.status_code == 422
    assert "not a verified place" in response.json()["error"]["message"]
    assert client.get("/api/conditions/closures").json() == []


def test_unknown_trip_is_404(client):
    response = client.post(URL, headers=AUTH, json={"trip_id": "nope", "environmental_data": {}})
    assert response.status_code == 404


def test_closing_a_place_off_the_trip_registers_it_without_a_proposal(client, monitor, trip):
    on_trip = {v["poi_id"] for d in trip["days"] for v in d["visits"]}
    other = next(row for row in monitor.planner._load_pois("munnar") if row["poi_id"] not in on_trip)

    body = update(client, trip["itinerary_id"], closures=[{"poi_id": other["poi_id"]}])

    assert body["status"] == "no_impact" and body["proposal"] is None
    assert body["constraints"][0]["type"] == "avoid_place"
    assert [c["poi_id"] for c in client.get("/api/conditions/closures").json()] == [other["poi_id"]]


def test_reopening_lifts_the_agents_closure(client, trip):
    iid = trip["itinerary_id"]
    stop = trip["days"][0]["visits"][1]
    update(client, iid, closures=[{"poi_id": stop["poi_id"]}])

    body = update(client, iid, closures=[{"poi_id": stop["poi_id"], "status": "open"}])

    assert len(body["applied"]["closures_lifted"]) == 1
    assert client.get("/api/conditions/closures").json() == []


def test_reported_rain_proposes_a_weather_replan(client, monitor, trip):
    iid = trip["itinerary_id"]
    (start, end), hit = rain_over_two(monitor, iid)
    monitor.mock_rain = {}

    body = update(client, iid, weather={"rain": {start.date().isoformat(): [[start.strftime("%H:%M"), end.strftime("%H:%M")]]}})

    assert set(hit) <= set(body["affected_activities"])
    assert body["status"] == "proposed", body
    assert body["proposal"]["source"] == "monitor_rain"


def test_delay_proposes_a_shift(client, monitor, trip):
    first = trip["days"][0]["visits"][0]
    monitor.clock = lambda: datetime.fromisoformat(f"{trip['days'][0]['date']}T{first['arrival']}")

    body = update(client, trip["itinerary_id"], delay={"day": 1, "minutes": 40, "from_time": first["arrival"]})

    assert body["status"] == "proposed", body
    assert body["proposal"]["source"] == "user_delay"


def test_bad_delay_day_is_refused(client, trip):
    response = client.post(URL, headers=AUTH, json={"trip_id": trip["itinerary_id"],
                                      "environmental_data": {"delay": {"day": 9, "minutes": 30}}})
    assert response.status_code == 422


def test_the_whole_trip_is_checked_not_only_the_monitor_lookahead(client, monkeypatch, trip):
    monkeypatch.setenv("MONITOR_LOOKAHEAD_HOURS", "1")
    last = trip["days"][-1]["visits"][0]

    body = update(client, trip["itinerary_id"], closures=[{"poi_id": last["poi_id"]}])

    assert body["status"] == "proposed", body
    assert last["poi_id"] not in stops(body["updated_itinerary"])


def test_prototype_path_still_works(client, trip):
    stop = trip["days"][0]["visits"][1]
    response = client.post("/environmental-update", headers=AUTH, json={
        "trip_id": trip["itinerary_id"], "environmental_data": {"closures": [{"location": stop["name"]}]}})

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "proposed"


def test_validator_rejects_a_closed_or_unverified_stop(monitor, trip):
    stop = trip["days"][0]["visits"][0]
    activity = {"id": stop["poi_id"], "name": stop["name"], "date": trip["days"][0]["date"], "day": 1,
                "start_time": stop["arrival"], "end_time": stop["departure"], "type": "indoor", "added_by": "planner"}
    stranger = {**activity, "id": "munnar_tea_garden_visit", "name": "Tea Garden Visit"}
    closure = {"poi_id": stop["poi_id"], "name": stop["name"], "from": datetime(2026, 11, 3), "to": datetime(2026, 11, 4),
               "reason": "x"}
    state = {"updated_itinerary": {"region": "munnar", "activities": [activity, stranger]},
             "itinerary": {"activities": [activity]}, "proposal": None,
             "resolved": {"closures": [closure], "reopen": [], "rain": {}, "delay": None}}

    result = validate_itinerary(monitor, state)["validation_result"]

    assert result["valid"] is False
    assert any("is closed" in e for e in result["errors"])
    assert any("not a verified place" in e for e in result["errors"])


def test_a_plan_the_validator_rejects_is_not_stored(client, monkeypatch, trip):
    import agentic_ai.app.graph as graph

    def failing(monitor, state):
        return {"validation_result": {"valid": False, "errors": ["forced"], "warnings": []}}

    monkeypatch.setattr(graph, "validate_itinerary", failing)
    client.app.state.monitor._agent_graph = None
    stop = trip["days"][0]["visits"][1]

    body = update(client, trip["itinerary_id"], closures=[{"poi_id": stop["poi_id"]}])

    assert body["status"] == "rejected" and body["proposal"] is None
    assert "forced" in body["reason"]
    assert client.get("/api/proposals", params={"itinerary_id": trip["itinerary_id"]}).json() == []


def test_agent_run_is_one_trace_with_agent_and_monitor_spans(client, trip):
    stop = trip["days"][0]["visits"][1]
    body = update(client, trip["itinerary_id"], closures=[{"poi_id": stop["poi_id"]}])

    rows = client.get("/api/traces", params={"trace_id": body["trace_id"], "limit": 1000}).json()
    stages = {r["stage"] for r in rows}

    assert {"http.request", "agent.update", "agent.impact", "agent.constraints", "agent.apply", "agent.replan",
            "agent.validate", "agent.notify", "monitor.ingest", "monitor.propose"} <= stages
    assert {r["trace_id"] for r in rows} == {body["trace_id"]}


def test_graph_endpoint_lists_the_nodes(client):
    body = client.get("/api/agent/graph").json()
    assert [n["id"] for n in body["nodes"]] == ["impact_analyzer", "constraint_generator", "apply_constraints",
                                               "replanner", "validator", "notify"]
