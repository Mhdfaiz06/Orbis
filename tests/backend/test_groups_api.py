"""Trips and groups API (V1_API_AND_DATA.md section 4, F4 acceptance), offline on the Munnar data."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.groups.service import hash_token
from backend.app.main import create_app

ROOT = Path(__file__).resolve().parents[2]
NATURE = {"interests": ["nature", "viewpoint"], "starred": ["nature"], "pace": "packed", "budget_per_person": 3000}
FAITH = {"interests": ["religious", "heritage"], "starred": ["religious"], "pace": "relaxed", "budget_per_person": 2000}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("RECOMMENDER_MODE", "canned")
    monkeypatch.setenv("WEATHER_MODE", "mock")
    monkeypatch.setenv("ORBIS_DATA_DIR", str(ROOT / "data"))
    monkeypatch.delenv("POI_DATA_FILE", raising=False)
    monkeypatch.setenv("ALNS_ITERATIONS", "30")

    with TestClient(create_app()) as c:
        yield c


def create(client, prefs=NATURE, name="Anna", days=2):
    r = client.post("/api/trips", json={"name": "Munnar Dec", "region": "munnar", "start_date": "2026-12-20",
                                        "days": days, "creator": {"display_name": name, "preferences": prefs}})
    assert r.status_code == 200, r.text
    return r.json()


def join(client, code, name="Ravi", prefs=FAITH):
    r = client.post(f"/api/trips/{code}/join", json={"display_name": name, "preferences": prefs})
    assert r.status_code == 200, r.text
    return r.json()


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def test_create_gives_a_readable_code_and_a_token(client):
    body = create(client)

    assert len(body["trip_code"]) == 6 and not set(body["trip_code"]) & set("01OIL")
    assert body["member_token"] and body["member_id"].startswith("m_")
    assert [m["display_name"] for m in body["trip"]["members"]] == ["Anna"]


def test_tokens_never_appear_in_a_get_and_are_stored_hashed(client):
    body = create(client)
    joined = join(client, body["trip_code"])
    text = client.get(f"/api/trips/{body['trip_code']}").text

    for token in (body["member_token"], joined["member_token"]):
        assert token not in text and hash_token(token) not in text

    stored = client.app.state.groups.store.members(body["trip_code"])
    assert {m["token_hash"] for m in stored} == {hash_token(body["member_token"]), hash_token(joined["member_token"])}
    assert all(body["member_token"] not in str(m) for m in stored)


def test_wrong_code_is_a_plain_404(client):
    r = client.get("/api/trips/ZZZZZZ")
    assert r.status_code == 404 and "No trip has the code ZZZZZZ" in r.json()["error"]["message"]
    assert client.post("/api/trips/ZZZZZZ/join", json={"display_name": "X", "preferences": NATURE}).status_code == 404


def test_plan_needs_a_member_token(client):
    code = create(client)["trip_code"]

    assert client.post(f"/api/trips/{code}/plan").status_code == 401
    assert client.post(f"/api/trips/{code}/plan", headers=bearer("not-a-token")).status_code == 401


def test_opposite_interests_both_get_a_matching_stop_each_day_or_a_warning(client):
    body = create(client)
    code = body["trip_code"]
    join(client, code)

    r = client.post(f"/api/trips/{code}/plan", headers=bearer(body["member_token"]))
    assert r.status_code == 200, r.text
    plan = r.json()
    group = plan["group"]

    assert group["party_size"] == 2
    for s in group["member_satisfaction"]:
        assert s["served"] or any(s["name"] in w for w in group["warnings"]), group

    assert plan["itinerary"]["trip_code"] == code
    assert all("fits" in v for d in plan["itinerary"]["days"] for v in d["visits"])
    assert client.get(f"/api/trips/{code}").json()["head_itinerary_id"] == plan["itinerary"]["itinerary_id"]


def test_budget_per_person_times_party_and_slowest_pace(client):
    body = create(client)
    join(client, body["trip_code"])

    plan = client.post(f"/api/trips/{body['trip_code']}/plan", headers=bearer(body["member_token"])).json()
    merged = plan["group"]["merged_preferences"]

    assert merged["budget"] == 4000 and merged["group_size"] == 2 and merged["pace"] == "relaxed"
    assert plan["itinerary"]["budget"] == 4000
    assert plan["itinerary"]["totals"]["cost"] <= 4000
    for day in plan["itinerary"]["days"]:
        assert day["visits"][0]["arrival"] >= "10:00"


def test_avoid_is_a_hard_exclusion(client, monkeypatch):
    body = create(client)
    code = body["trip_code"]
    first = client.post(f"/api/trips/{code}/plan", headers=bearer(body["member_token"])).json()
    avoided = first["itinerary"]["days"][0]["visits"][0]["poi_id"]

    r = client.put(f"/api/trips/{code}/members/{body['member_id']}/preferences",
                   json={**NATURE, "avoid": [avoided]}, headers=bearer(body["member_token"]))
    assert r.status_code == 200, r.text
    assert r.json()["avoid"] == [avoided]

    again = client.post(f"/api/trips/{code}/plan", headers=bearer(body["member_token"])).json()
    assert avoided not in [v["poi_id"] for d in again["itinerary"]["days"] for v in d["visits"]]


def test_a_member_can_only_change_their_own_preferences(client):
    body = create(client)
    ravi = join(client, body["trip_code"])

    r = client.put(f"/api/trips/{body['trip_code']}/members/{body['member_id']}/preferences",
                   json=FAITH, headers=bearer(ravi["member_token"]))
    assert r.status_code == 401


def test_bad_preferences_and_duplicate_names_are_refused(client):
    code = create(client)["trip_code"]

    bad = client.post(f"/api/trips/{code}/join", json={"display_name": "Mia",
                                                      "preferences": {**NATURE, "starred": ["nature", "viewpoint", "x"]}})
    assert bad.status_code == 422

    dup = client.post(f"/api/trips/{code}/join", json={"display_name": "anna", "preferences": NATURE})
    assert dup.status_code == 422 and "already" in dup.json()["error"]["message"]

    unknown = client.post(f"/api/trips/{code}/join", json={"display_name": "Mia", "preferences": {**NATURE, "avoid": ["x"]}})
    assert unknown.status_code == 422


def test_group_spans_are_in_the_plan_trace(client):
    body = create(client)
    join(client, body["trip_code"])
    plan = client.post(f"/api/trips/{body['trip_code']}/plan", headers=bearer(body["member_token"])).json()

    rows = client.get("/api/traces", params={"trace_id": plan["trace_id"], "limit": 2000}).json()
    stages = {r["stage"] for r in rows}
    assert {"http.request", "group.merge", "group.fairness", "store.save", "schedule.alns"} <= stages


def test_trip_view_after_an_edit_shows_satisfaction_of_the_head(client):
    body = create(client)
    code = body["trip_code"]
    plan = client.post(f"/api/trips/{code}/plan", headers=bearer(body["member_token"])).json()
    iid = plan["itinerary"]["itinerary_id"]
    visit = plan["itinerary"]["days"][0]["visits"][0]

    edit = client.post(f"/api/itineraries/{iid}/edit", json={
        "base_version": 1, "commit": True, "op": "remove_stop", "day": 1, "poi_id": visit["poi_id"],
        "reason": "not_interested"})
    assert edit.status_code == 200, edit.text

    view = client.get(f"/api/trips/{code}").json()
    assert view["head_version"] == 2
    assert visit["poi_id"] not in view["fits"]
