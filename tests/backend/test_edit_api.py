"""Edit / versions / suggestions API (V1_API_AND_DATA.md section 2) on the real Munnar data, offline."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.main import create_app
from backend.app.observability import get_trace_store
from recommender.suggest import validate_suggestions

ROOT = Path(__file__).resolve().parents[2]

PREFS = {
    "destination": "Munnar",
    "start_date": "2026-11-03",
    "number_of_days": 2,
    "budget": 5000,
    "currency": "INR",
    "daily_start_time": "09:00",
    "daily_end_time": "18:00",
    "travel_mode": "driving",
    "interests": ["temple", "nature", "tea"],
    "preferred_categories": ["religious", "nature", "museum"],
    "must_visit": [],
    "group_size": 2,
    "accessibility_required": False,
    "weather_condition": "clear",
}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("RECOMMENDER_MODE", "canned")
    monkeypatch.setenv("WEATHER_MODE", "mock")
    monkeypatch.setenv("ORBIS_DATA_DIR", str(ROOT / "data"))
    monkeypatch.delenv("POI_DATA_FILE", raising=False)
    monkeypatch.setenv("ALNS_ITERATIONS", "30")
    get_trace_store().clear()

    with TestClient(create_app()) as test_client:
        yield test_client


@pytest.fixture
def trip(client):
    response = client.post("/api/plan", json={"preferences": PREFS, "region": "munnar"})
    assert response.status_code == 200, response.text
    return response.json()["itinerary"]


def edit(client, itinerary_id, **body):
    response = client.post(f"/api/itineraries/{itinerary_id}/edit", json=body)
    assert response.status_code == 200, response.text
    return response.json()


def visits(itinerary):
    return [[(v["poi_id"], v["arrival"], v["departure"], v["locked"], v["status"]) for v in d["visits"]]
            for d in itinerary["days"]]


def all_ids(itinerary):
    return {v["poi_id"] for d in itinerary["days"] for v in d["visits"]}


def removable(itinerary, day=1):
    return next(v for v in itinerary["days"][day - 1]["visits"] if not v["locked"] and v["status"] == "planned")


def versions(client, itinerary_id):
    return client.get(f"/api/itineraries/{itinerary_id}/versions").json()


def test_plan_is_version_one_with_v1_fields(trip):
    assert trip["version"] == 1 and trip["head_version"] == 1 and trip["parent_version"] is None
    assert trip["source"] == "plan"
    assert all(v["added_by"] == "planner" and v["notes"] is None for d in trip["days"] for v in d["visits"])


def test_remove_stop_applies_and_returns_feasible_suggestions(client, trip):
    victim = removable(trip)
    body = edit(client, trip["itinerary_id"], base_version=1, op="remove_stop", day=1,
                poi_id=victim["poi_id"], reason="other")

    assert body["status"] == "applied" and body["version"] == 2
    assert body["itinerary"]["head_version"] == 2 and body["itinerary"]["parent_version"] == 1
    assert victim["poi_id"] not in all_ids(body["itinerary"])
    assert body["changes"][0]["action"] == "removed" and body["delta"]["visits"] == -1
    assert 3 <= len(body["suggestions"]) <= 5
    validate_suggestions(body["suggestions"])
    suggested = [s["poi_id"] for s in body["suggestions"]]
    assert len(set(suggested)) == len(suggested)
    assert not set(suggested) & (all_ids(body["itinerary"]) | {victim["poi_id"]})

    head = 2

    for suggestion in body["suggestions"]:
        added = edit(client, trip["itinerary_id"], base_version=head, op="insert_stop", day=1,
                     poi_id=suggestion["poi_id"])
        assert added["status"] == "applied", (suggestion["name"], added["violations"])
        assert any(v["poi_id"] == suggestion["poi_id"] and v["added_by"] == "user"
                   for v in added["itinerary"]["days"][0]["visits"])
        undone = client.post(f"/api/itineraries/{trip['itinerary_id']}/undo", json={"base_version": added["version"]})
        assert undone.status_code == 200, undone.text
        head = undone.json()["version"]
        assert visits(undone.json()["itinerary"]) == visits(body["itinerary"])


def test_preview_and_commit_give_identical_results(client, trip):
    victim = removable(trip)
    op = {"op": "remove_stop", "day": 1, "poi_id": victim["poi_id"], "reason": "not_interested"}

    preview = edit(client, trip["itinerary_id"], base_version=1, commit=False, **op)
    assert preview["status"] == "preview"
    assert client.get(f"/api/itineraries/{trip['itinerary_id']}/head").json()["version"] == 1

    commit = edit(client, trip["itinerary_id"], base_version=1, commit=True, **op)
    assert commit["status"] == "applied"

    for key in ("version", "changes", "delta", "violations", "warnings", "suggestions"):
        assert preview[key] == commit[key], key

    assert preview["itinerary"]["days"] == commit["itinerary"]["days"]
    assert preview["itinerary"]["totals"] == commit["itinerary"]["totals"]


def test_stale_base_version_is_a_409_with_the_head(client, trip):
    victim = removable(trip)
    edit(client, trip["itinerary_id"], base_version=1, op="remove_stop", day=1, poi_id=victim["poi_id"])

    response = client.post(f"/api/itineraries/{trip['itinerary_id']}/edit",
                           json={"base_version": 1, "op": "optimise_day", "day": 2})

    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "conflict" and error["details"]["head_version"] == 2
    assert len(versions(client, trip["itinerary_id"])) == 2

    for path, body in (("restore", {"version": 1, "base_version": 1}), ("undo", {"base_version": 1})):
        stale = client.post(f"/api/itineraries/{trip['itinerary_id']}/{path}", json=body)
        assert stale.status_code == 409 and stale.json()["error"]["details"]["head_version"] == 2


def test_restore_v2_equals_v2(client, trip):
    iid = trip["itinerary_id"]
    first, second = trip["days"][0]["visits"][0], trip["days"][1]["visits"][0]
    edit(client, iid, base_version=1, op="set_lock", day=1, poi_id=first["poi_id"], locked=True)
    edit(client, iid, base_version=2, op="remove_stop", day=2, poi_id=second["poi_id"])

    restored = client.post(f"/api/itineraries/{iid}/restore", json={"version": 2, "base_version": 3})
    assert restored.status_code == 200, restored.text
    body = restored.json()
    v2 = client.get(f"/api/itineraries/{iid}", params={"version": 2}).json()

    assert body["version"] == 4
    assert body["itinerary"]["days"] == v2["days"]
    assert body["itinerary"]["totals"] == v2["totals"]
    assert v2["version"] == 2 and v2["head_version"] == 4
    assert [(v["version"], v["parent_version"], v["source"]) for v in versions(client, iid)] == [
        (1, None, "plan"), (2, 1, "user_edit"), (3, 2, "user_edit"), (4, 3, "restore"),
    ]


def test_undo_twice_after_two_edits_returns_the_original(client, trip):
    iid = trip["itinerary_id"]
    removed = edit(client, iid, base_version=1, op="remove_stop", day=1, poi_id=removable(trip)["poi_id"])
    pick = removed["suggestions"][0]["poi_id"]
    edit(client, iid, base_version=2, op="insert_stop", day=1, poi_id=pick)

    first = client.post(f"/api/itineraries/{iid}/undo", json={"base_version": 3}).json()
    second = client.post(f"/api/itineraries/{iid}/undo", json={"base_version": 4}).json()

    assert visits(first["itinerary"]) == visits(removed["itinerary"])
    assert visits(second["itinerary"]) == visits(trip)
    assert second["itinerary"]["totals"] == trip["totals"]
    assert [v["source"] for v in versions(client, iid)] == ["plan", "user_edit", "user_edit", "undo", "undo"]

    nothing = client.post(f"/api/itineraries/{iid}/undo", json={"base_version": 5})
    assert nothing.status_code == 422 and nothing.json()["error"]["code"] == "validation"


def test_infeasible_edit_stores_nothing(client, trip):
    iid = trip["itinerary_id"]
    stop = trip["days"][0]["visits"][0]

    body = edit(client, iid, base_version=1, op="set_duration", day=1, poi_id=stop["poi_id"], minutes=600)

    assert body["status"] == "infeasible"
    assert body["violations"] and {"code", "poi_id", "day", "minutes_over", "message", "fixes"} <= set(body["violations"][0])
    assert body["version"] == 1 and body["changes"] == [] and body["suggestions"] == []
    assert visits(body["itinerary"]) == visits(trip)
    assert len(versions(client, iid)) == 1

    duplicate = edit(client, iid, base_version=1, op="insert_stop", day=2, poi_id=stop["poi_id"])
    assert duplicate["status"] == "infeasible" and duplicate["violations"][0]["code"] == "duplicate_poi"

    unknown = edit(client, iid, base_version=1, op="insert_stop", day=1, poi_id="invented:place")
    assert unknown["status"] == "infeasible" and unknown["violations"][0]["code"] == "unknown_poi"
    assert len(versions(client, iid)) == 1


def test_removal_reason_persists_in_the_lineage(client, trip):
    iid = trip["itinerary_id"]
    victim = removable(trip)
    body = edit(client, iid, base_version=1, op="remove_stop", day=1, poi_id=victim["poi_id"], reason="been_there")

    head = client.app.state.planner.repository.get(iid)
    assert victim["poi_id"] in head.rejected
    assert client.app.state.planner.repository.get(iid, 1).rejected == set()

    later = client.get(f"/api/itineraries/{iid}/suggestions", params={"day": 1, "index": 0, "limit": 8}).json()
    assert victim["poi_id"] not in {s["poi_id"] for s in later["suggestions"]}
    assert body["version"] == later["version"] == 2


def test_get_suggestions_does_not_change_the_itinerary(client, trip):
    iid = trip["itinerary_id"]

    response = client.get(f"/api/itineraries/{iid}/suggestions", params={"day": 1, "index": 1, "reason": "too_far"})

    assert response.status_code == 200, response.text
    body = response.json()
    validate_suggestions(body["suggestions"])
    assert not {s["poi_id"] for s in body["suggestions"]} & all_ids(trip)
    assert len(versions(client, iid)) == 1
    assert client.app.state.planner.repository.get(iid).session_prefs == {}

    bad = client.get(f"/api/itineraries/{iid}/suggestions", params={"day": 1, "index": 99})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "validation"


def test_set_note_and_versions_summary(client, trip):
    iid = trip["itinerary_id"]
    stop = trip["days"][0]["visits"][0]

    body = edit(client, iid, base_version=1, op="set_note", day=1, poi_id=stop["poi_id"], note="Book tickets online")

    assert body["status"] == "applied" and body["changes"][0]["action"] == "noted"
    assert body["itinerary"]["days"][0]["visits"][0]["notes"] == "Book tickets online"
    assert visits(body["itinerary"]) == visits(trip)
    assert versions(client, iid)[-1]["summary"] == f"Note on {stop['name']}"


def test_shift_dates_moves_the_trip(client, trip):
    monday = edit(client, trip["itinerary_id"], base_version=1, op="shift_dates", start_date="2026-11-09")
    closed = [v for v in monday["violations"] if v["code"] == "closed_on_day"]
    assert monday["status"] == "infeasible" and closed and "Monday" in closed[0]["message"]

    body = edit(client, trip["itinerary_id"], base_version=1, op="shift_dates", start_date="2026-11-10")

    assert body["status"] == "applied"
    assert [d["date"] for d in body["itinerary"]["days"]] == ["2026-11-10", "2026-11-11"]
    assert [[(v["poi_id"], v["arrival"]) for v in d["visits"]] for d in body["itinerary"]["days"]] == \
        [[(v["poi_id"], v["arrival"]) for v in d["visits"]] for d in trip["days"]]


def test_set_start_recomputes_first_legs(client, trip):
    body = edit(client, trip["itinerary_id"], base_version=1, op="set_start",
                start={"lat": 10.0600, "lon": 77.0400, "name": "Hotel"})

    assert body["status"] == "applied", body["violations"]
    assert body["itinerary"]["start"]["lat"] == 10.06
    assert body["itinerary"]["days"][0]["visits"][0]["travel_minutes"] != trip["days"][0]["visits"][0]["travel_minutes"] \
        or body["itinerary"]["days"][0]["route"]["legs"][0] != trip["days"][0]["route"]["legs"][0]


def test_edit_emits_spans(client, trip):
    body = edit(client, trip["itinerary_id"], base_version=1, op="remove_stop", day=1,
                poi_id=removable(trip)["poi_id"])
    stages = [s["stage"] for s in client.get("/api/traces", params={"trace_id": body["trace_id"]}).json()]

    for stage in ("edit.request", "edit.apply", "edit.rebuild_day", "edit.validate", "edit.suggest", "store.save"):
        assert stage in stages, stages


def test_unknown_itinerary_and_bad_body(client):
    missing = client.post("/api/itineraries/nope/edit", json={"base_version": 1, "op": "optimise_day", "day": 1})
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "not_found"

    assert client.get("/api/itineraries/nope/versions").status_code == 404
    assert client.get("/api/itineraries/nope/head").status_code == 404
    assert client.post("/api/itineraries/nope/edit", json={"base_version": 1, "op": "fly"}).status_code == 422
