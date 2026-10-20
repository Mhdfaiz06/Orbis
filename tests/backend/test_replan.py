from datetime import datetime

from .conftest import plan


def _t(hhmm):
    return datetime.strptime(hhmm, "%H:%M")


def _overlaps(visit, start, end):
    return _t(visit["arrival"]) < _t(end) and _t(visit["departure"]) > _t(start)


def one_day_plan(client):
    itinerary = plan(client, number_of_days=1)["itinerary"]
    assert itinerary["feasible"], itinerary["violations"]
    return itinerary


def rain(client, itinerary, **body):
    payload = {"itinerary_id": itinerary["itinerary_id"], "day": 1, "start": "12:00", "end": "17:00"}
    payload.update(body)
    response = client.post("/api/simulate/rain", json=payload)
    assert response.status_code == 200, response.text
    return response.json()


def test_rain_swaps_outdoor_stops_and_keeps_completed_visit(client):
    itinerary = one_day_plan(client)
    before = itinerary["days"][0]["visits"]
    completed = before[0]

    result = rain(client, itinerary, completed_poi_ids=[completed["poi_id"]], consent=True)
    after = result["itinerary"]["days"][0]["visits"]

    assert result["status"] == "applied"
    assert result["itinerary"]["feasible"], result["itinerary"]["violations"]
    assert result["affected_poi_ids"]

    # Completed visit: same place, same times, marked completed.
    assert after[0]["poi_id"] == completed["poi_id"]
    assert (after[0]["arrival"], after[0]["departure"]) == (completed["arrival"], completed["departure"])
    assert after[0]["status"] == "completed"

    # No non-mandatory outdoor-only stop remains inside the rain window.
    for visit in after[1:]:
        if visit["outdoor"] and not visit["indoor"] and not visit["mandatory"]:
            assert not _overlaps(visit, "12:00", "17:00"), visit

    actions = {(c["action"], c["poi_id"]) for c in result["changes"]}
    for poi_id in result["affected_poi_ids"]:
        assert ("removed", poi_id) in actions

    added = [c for c in result["changes"] if c["action"] == "added"]
    assert added, "expected an indoor replacement"
    added_ids = {c["poi_id"] for c in added}
    assert all(v["indoor"] for v in after if v["poi_id"] in added_ids)


def test_locked_visit_is_preserved_through_rain(client):
    itinerary = one_day_plan(client)
    visits = itinerary["days"][0]["visits"]
    outdoor_in_window = [
        v for v in visits if v["outdoor"] and not v["mandatory"] and _overlaps(v, "12:00", "17:00")
    ]
    assert outdoor_in_window
    keep = outdoor_in_window[0]["poi_id"]

    response = client.post(
        "/api/replan",
        json={
            "itinerary_id": itinerary["itinerary_id"],
            "day": 1,
            "consent": True,
            "locked_poi_ids": [keep],
            "disruption": {"type": "weather", "start": "12:00", "end": "17:00", "weather": "rain"},
        },
    )
    body = response.json()

    assert response.status_code == 200, body
    after = {v["poi_id"]: v for v in body["itinerary"]["days"][0]["visits"]}
    assert keep in after and after[keep]["locked"]
    assert keep not in body["affected_poi_ids"]
    assert any("kept despite the disruption" in w for w in body["itinerary"]["warnings"])


def test_consent_false_is_a_proposal_and_not_stored(client):
    itinerary = one_day_plan(client)

    proposal = rain(client, itinerary, consent=False)
    stored = client.get(f"/api/itineraries/{itinerary['itinerary_id']}").json()

    assert proposal["status"] == "proposal"
    assert proposal["itinerary"]["version"] == 2
    assert proposal["changes"]
    assert stored["version"] == 1
    assert stored["days"] == itinerary["days"]

    applied = rain(client, itinerary, consent=True)
    stored = client.get(f"/api/itineraries/{itinerary['itinerary_id']}").json()

    assert applied["status"] == "applied"
    assert stored["version"] == 2
    # Seeded ALNS: accepting gives exactly what was proposed.
    assert applied["itinerary"]["days"] == proposal["itinerary"]["days"]


def test_closure_removes_the_place_and_never_reinserts_it(client):
    itinerary = one_day_plan(client)
    target = next(v for v in itinerary["days"][0]["visits"] if not v["mandatory"])

    response = client.post(
        "/api/replan",
        json={
            "itinerary_id": itinerary["itinerary_id"],
            "day": 1,
            "consent": False,
            "disruption": {"type": "closure", "poi_id": target["poi_id"], "start": "09:00", "end": "18:00"},
        },
    )
    body = response.json()

    assert response.status_code == 200, body
    assert body["affected_poi_ids"] == [target["poi_id"]]
    assert target["poi_id"] not in {v["poi_id"] for v in body["itinerary"]["days"][0]["visits"]}


def test_replan_of_day_two_keeps_day_two_dates(client):
    itinerary = plan(client)["itinerary"]

    result = rain(client, itinerary, day=2, start="09:00", end="18:00")

    # check_itinerary flags any visit dated on the wrong day.
    assert result["itinerary"]["feasible"], result["itinerary"]["violations"]
    assert result["itinerary"]["days"][0] == itinerary["days"][0]


def test_rain_outside_any_visit_is_unchanged(client):
    itinerary = one_day_plan(client)

    result = rain(client, itinerary, start="05:00", end="06:00")

    assert result["status"] == "unchanged"
    assert result["changes"] == []


def test_replan_errors(client):
    itinerary = one_day_plan(client)
    base = {"itinerary_id": itinerary["itinerary_id"], "day": 1, "consent": False}

    missing = client.post("/api/replan", json={**base, "itinerary_id": "nope",
                                               "disruption": {"type": "delay", "start": "10:00", "end": "11:00"}})
    bad_day = client.post("/api/replan", json={**base, "day": 5,
                                               "disruption": {"type": "delay", "start": "10:00", "end": "11:00"}})
    no_poi = client.post("/api/replan", json={**base, "disruption": {"type": "closure", "start": "10:00", "end": "11:00"}})
    bad_time = client.post("/api/replan", json={**base, "disruption": {"type": "delay", "start": "25:00", "end": "11:00"}})

    assert missing.status_code == 404
    assert bad_day.status_code == 422
    assert no_poi.status_code == 422
    assert bad_time.status_code == 422
