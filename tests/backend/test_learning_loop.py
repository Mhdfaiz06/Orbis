"""The self-learning loop end to end: edits become trip events, the learning job turns them into place statistics, and
the next plan leans towards places travellers kept visiting (learning/affinity.py). Offline: fixture POIs, canned
recommender, in-memory stores, no network."""

from __future__ import annotations

import logging
from datetime import datetime

import pytest

from backend.app.events.from_edits import events_for_edit
from learning import aggregate
from learning.affinity import LearnedPreferences, place_affinity

from .conftest import plan

NOW = datetime(2026, 12, 16, 12, 0)


def _row(poi, visits=0.0, adds=0.0, removes=0.0, skips=0.0, month="2026-12-01"):
    return {"poi_key": poi, "month": month, "visits": visits, "adds": adds, "removes": removes, "skips": skips}


def ids(body):
    return [v["poi_id"] for d in body["itinerary"]["days"] for v in d["visits"]]


# affinity


def test_affinity_rewards_visits_punishes_removals_and_stays_bounded():
    bonus = place_affinity([_row("liked", visits=8, adds=4), _row("liked", visits=2, month="2026-11-01"),
                            _row("dropped", removes=6, skips=2), _row("huge", visits=10_000)],
                           max_bonus=2.0, scale=10.0, min_evidence=3.0)

    assert 0 < bonus["liked"] < 2.0           # 10 visits + 0.5 * 4 adds over two months
    assert -2.0 < bonus["dropped"] < 0
    assert bonus["huge"] == 2.0               # tanh caps it: never more than max_bonus on the 0-10 scale
    assert bonus["liked"] == round(2.0 * __import__("math").tanh(12 / 10), 3)


def test_affinity_ignores_places_with_too_little_evidence():
    assert place_affinity([_row("once", visits=1), _row("twice", visits=1, adds=1)], min_evidence=3.0) == {}


def test_a_visit_reported_twice_in_one_trip_counts_once():
    e = {"install_id": "i", "type": "stop_visited", "itinerary_id": "t1", "poi_key": "a", "ts": "2026-12-10T10:00:00"}
    other_trip = {**e, "itinerary_id": "t2"}
    rows = aggregate.place_stats([e, dict(e), other_trip], NOW)

    assert [r["visits"] for r in rows] == [round(2 * aggregate.weight(datetime(2026, 12, 10), NOW), 4)]


# events from edits


@pytest.mark.parametrize("op, kind", [
    ({"op": "mark_status", "day": 1, "poi_id": "p", "status": "completed"}, "stop_visited"),
    ({"op": "mark_status", "day": 1, "poi_id": "p", "status": "skipped"}, "stop_skipped"),
    ({"op": "insert_stop", "day": 2, "poi_id": "p"}, "stop_added"),
    ({"op": "remove_stop", "day": 1, "poi_id": "p", "reason": "not_interested"}, "stop_removed"),
])
def test_edits_that_say_something_about_a_place_become_events(op, kind):
    [event] = events_for_edit(op, "trip1", NOW, simulated=True)

    assert (event["type"], event["poi_key"], event["itinerary_id"], event["simulated"]) == (kind, "p", "trip1", True)
    assert event["install_id"] == "trip:trip1" and event["ts"] == "2026-12-16T12:00:00"


@pytest.mark.parametrize("op", [
    {"op": "mark_status", "day": 1, "poi_id": "p", "status": "planned"},
    {"op": "reorder_day", "day": 1, "order": ["a", "b"]},
    {"op": "set_duration", "day": 1, "poi_id": "p", "minutes": 30},
])
def test_other_edits_record_nothing(op):
    assert events_for_edit(op, "trip1", NOW, simulated=False) == []


# refresh


class _Store:
    def __init__(self, rows=None, fail=False, ran=False):
        self.rows, self.fail, self.runs, self.ran = rows or [], fail, 0, ran

    def last_run(self):
        return {"ran_at": "2026-12-16T02:30:00"} if self.ran else None

    def stats(self):
        if self.fail:
            raise ConnectionError("database down")
        return {"place_stats": self.rows}


def test_learned_preferences_rerun_the_job_only_when_stale():
    store, t = _Store([_row("a", visits=9)]), [0.0]

    def fake_run(s):
        s.runs += 1

    learned = LearnedPreferences(store, refresh_s=600, clock=lambda: t[0], run=fake_run)
    assert set(learned.bonuses()) == {"a"} and store.runs == 1
    t[0] = 599
    learned.bonuses()
    assert store.runs == 1
    t[0] = 600
    learned.bonuses()
    assert store.runs == 2


def test_a_stored_run_counts_as_fresh_at_start_so_nightly_stats_are_not_recomputed_at_once():
    store, t = _Store([_row("a", visits=9)], ran=True), [0.0]

    def fake_run(s):
        s.runs += 1

    learned = LearnedPreferences(store, refresh_s=600, clock=lambda: t[0], run=fake_run)
    assert set(learned.bonuses()) == {"a"} and store.runs == 0
    t[0] = 600
    learned.bonuses()
    assert store.runs == 1


def test_a_failing_store_is_logged_and_planning_goes_on(caplog):
    learned = LearnedPreferences(_Store(fail=True), refresh_s=600, run=lambda s: None)

    with caplog.at_level(logging.ERROR, logger="learning.affinity"):
        assert learned.bonuses() == {}

    assert "Learned preferences unavailable" in caplog.text


# end to end through the API


def test_marking_a_stop_completed_records_a_visit(client):
    trip = plan(client)
    itinerary = trip["itinerary"]
    first = itinerary["days"][0]["visits"][0]["poi_id"]
    body = {"base_version": itinerary["version"], "op": "mark_status", "day": 1, "poi_id": first, "status": "completed"}

    preview = client.post(f"/api/itineraries/{itinerary['itinerary_id']}/edit", json={**body, "commit": False})
    assert preview.status_code == 200 and client.get("/api/learning/summary").json()["events"] == 0  # previews teach nothing

    r = client.post(f"/api/itineraries/{itinerary['itinerary_id']}/edit", json=body, headers={"X-Install-Id": "phone-1"})
    assert r.status_code == 200, r.text

    [event] = client.app.state.events.list_events()
    assert (event["type"], event["poi_key"], event["itinerary_id"], event["install_id"]) == (
        "stop_visited", first, itinerary["itinerary_id"], "phone-1")
    assert client.get("/api/learning/summary").json()["trips"] == 1


def test_places_travellers_keep_visiting_enter_the_next_plan(client, monkeypatch):
    """A one-day trip leaves some matching places out. After 25 trips visited one of them, the next plan includes it,
    with no manual learning run: the planner refreshes the statistics itself (LEARN_REFRESH_S=0 here)."""

    monkeypatch.setenv("LEARN_REFRESH_S", "0")
    client.app.state.planner.learned = LearnedPreferences(client.app.state.events)
    before = ids(plan(client, number_of_days=1))
    target = "fx_005"  # Fixture Peak: a viewpoint the traveller asked for, left out of the first plan
    assert target not in before

    events = [{"install_id": f"i{n}", "type": "stop_visited", "itinerary_id": f"t{n}", "poi_key": target,
               "ts": "2026-12-10T11:00:00"} for n in range(25)]
    assert client.post("/api/events", json={"events": events}).json() == {"accepted": 25, "skipped": 0}

    after = ids(plan(client, number_of_days=1))
    assert target in after


def test_places_travellers_keep_removing_lose_their_place(client, monkeypatch):
    monkeypatch.setenv("LEARN_REFRESH_S", "0")
    client.app.state.planner.learned = LearnedPreferences(client.app.state.events)
    before = ids(plan(client, number_of_days=1))

    events = [{"install_id": f"i{n}", "type": t, "itinerary_id": f"t{n}", "poi_key": poi, "ts": "2026-12-10T11:00:00"}
              for n in range(25) for poi in before[:2] for t in ("stop_removed", "stop_skipped")]

    for k in range(0, len(events), 50):
        client.post("/api/events", json={"events": events[k:k + 50]})

    after = ids(plan(client, number_of_days=1))
    assert not set(before[:2]) <= set(after)


# "Popular with travellers"


def test_favoured_stops_are_marked_popular_with_a_reason_and_it_survives_reload_and_edits(client, monkeypatch):
    monkeypatch.setenv("LEARN_REFRESH_S", "0")
    client.app.state.planner.learned = LearnedPreferences(client.app.state.events)
    first = plan(client, number_of_days=1)
    assert not any(v["popular_with_travellers"] for d in first["itinerary"]["days"] for v in d["visits"])

    target = "fx_005"
    events = [{"install_id": f"i{n}", "type": "stop_visited", "itinerary_id": f"t{n}", "poi_key": target,
               "ts": "2026-12-10T11:00:00"} for n in range(25)]
    client.post("/api/events", json={"events": events})
    itinerary = plan(client, number_of_days=1)["itinerary"]
    by_id = {v["poi_id"]: v for d in itinerary["days"] for v in d["visits"]}

    assert by_id[target]["popular_with_travellers"] is True
    assert by_id[target]["reason"]  # the recommender's reason, or the learned one when only learning brought it in
    assert [k for k, v in by_id.items() if v["popular_with_travellers"]] == [target]  # nothing else is called popular

    other = next(k for k in by_id if k != target)
    edited = client.post(f"/api/itineraries/{itinerary['itinerary_id']}/edit", json={
        "base_version": itinerary["version"], "op": "set_duration", "day": 1, "poi_id": other, "minutes": 30})
    assert edited.status_code == 200, edited.text
    reloaded = client.get(f"/api/itineraries/{itinerary['itinerary_id']}").json()
    assert {v["poi_id"] for d in reloaded["days"] for v in d["visits"] if v["popular_with_travellers"]} == {target}

