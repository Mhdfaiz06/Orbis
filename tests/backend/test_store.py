import json
from dataclasses import replace
from datetime import date, time

import pytest

from backend.app.scheduling.models import VisitStatus, WeatherCondition
from backend.app.services.itinerary_store import (
    InMemoryItineraryRepository,
    ItineraryNotFound,
    VersionConflict,
    from_dict,
    to_dict,
)
from backend.app.services.routing import START_ID, Point, Router

from .conftest import plan
from .test_routing import FakeOSRM, router


def stored_plan(client, **overrides):
    body = plan(client, **overrides)
    return client.app.state.planner.repository.get(body["itinerary"]["itinerary_id"])


def enrich(stored):
    """Exercise every awkward type: sets of dates and enums, time tuples, notes, rejections, locks."""

    request = stored.itinerary.trip_request
    stored.itinerary.trip_request = replace(
        request, weather_windows=[(time(14), time(17), WeatherCondition.RAIN)], lunch_start=time(13)
    )
    first = stored.itinerary.daily_routes[1].visits[0]
    first.locked = True
    first.status = VisitStatus.COMPLETED
    first.added_by = "user"
    first.poi.closed_dates = {date(2026, 12, 25), date(2026, 1, 1)}
    stored.notes = {first.poi.id: "Book tickets online"}
    stored.rejected = {"munnar_x", "munnar_y"}
    stored.session_prefs = {"category_weights": {"religious": 0.5}, "excluded_subcategories": ["temple"]}
    return stored


def test_stored_itinerary_round_trips_exactly(client):
    stored = enrich(stored_plan(client))

    data = to_dict(stored)
    text = json.dumps(data)
    back = from_dict(json.loads(text))

    assert back == stored
    assert to_dict(back) == data
    assert back.selection["shortlist_ids"] and back.candidates and back.points
    assert back.itinerary.trip_request.weather_windows == [(time(14), time(17), WeatherCondition.RAIN)]
    first = back.itinerary.daily_routes[1].visits[0]
    assert first.poi.closed_dates == {date(2026, 12, 25), date(2026, 1, 1)}
    assert first.status is VisitStatus.COMPLETED and first.locked and first.added_by == "user"
    assert isinstance(back.rejected, set) and isinstance(next(iter(first.poi.suitable_weather)), WeatherCondition)


def test_repository_keeps_a_parent_version_chain(client):
    stored = stored_plan(client)
    repo = InMemoryItineraryRepository()
    stored.version = 1
    assert repo.save(stored, source="plan", summary="plan") == 1

    edited = repo.get(stored.itinerary_id)
    edited.notes["x"] = "changed"
    assert repo.save(edited, source="user_edit", summary="edit 1") == 2

    again = repo.get(stored.itinerary_id)
    assert repo.save(again, source="user_edit", summary="edit 2") == 3

    stale = repo.get(stored.itinerary_id, 2)
    with pytest.raises(VersionConflict) as caught:
        repo.save(stale, source="user_edit", summary="stale")

    assert caught.value.head_version == 3
    assert [(v["version"], v["parent_version"], v["source"]) for v in repo.versions(stored.itinerary_id)] == [
        (1, None, "plan"), (2, 1, "user_edit"), (3, 2, "user_edit"),
    ]
    assert repo.head(stored.itinerary_id) == 3
    assert repo.get(stored.itinerary_id, 1).notes == {}
    assert repo.get(stored.itinerary_id, 2).notes == {"x": "changed"}

    with pytest.raises(ItineraryNotFound):
        repo.get(stored.itinerary_id, 9)


def test_repository_reads_are_copies(client):
    stored = stored_plan(client)
    repo = client.app.state.planner.repository

    stored.itinerary.daily_routes[1].visits.clear()
    stored.notes["x"] = "y"

    fresh = repo.get(stored.itinerary_id)
    assert fresh.itinerary.daily_routes[1].visits and fresh.notes == {}


def test_unknown_source_is_rejected(client):
    stored = stored_plan(client)
    repo = client.app.state.planner.repository

    with pytest.raises(ValueError):
        repo.save(stored, source="magic", summary="")


# matrix

KNOWN = [Point(START_ID, 10.0889, 77.0595), Point("a", 10.10, 77.08), Point("b", 10.07, 77.04)]


def test_extend_matrix_adds_new_pairs_with_one_call_then_caches(tmp_path):
    fake = FakeOSRM()
    r = router(tmp_path, fake)
    base = r.matrix(KNOWN).matrix
    calls = len(fake.calls)

    result = r.extend_matrix(base, [Point("c", 10.12, 77.12)], known=KNOWN)

    assert len(fake.calls) == calls + 1
    assert result.source == "osrm"
    assert {("c", p.id) for p in KNOWN} | {(p.id, "c") for p in KNOWN} | {("c", "c")} <= set(result.matrix)
    assert all(result.matrix[k] == v for k, v in base.items())
    assert "c" not in {a for a, _ in base}

    again = r.extend_matrix(base, [Point("c", 10.12, 77.12)], known=KNOWN)
    assert len(fake.calls) == calls + 1
    assert again.source == "cache" and again.matrix == result.matrix


def test_extend_matrix_with_known_points_only_makes_no_call(tmp_path):
    fake = FakeOSRM()
    r = router(tmp_path, fake)
    base = r.matrix(KNOWN).matrix
    calls = len(fake.calls)

    assert r.extend_matrix(base, [KNOWN[1]], known=KNOWN).matrix == base
    assert len(fake.calls) == calls


def test_extend_matrix_falls_back_with_a_warning(tmp_path):
    fake = FakeOSRM()
    r = router(tmp_path, fake)
    base = r.matrix(KNOWN).matrix
    fake.fail = 10

    result = r.extend_matrix(base, [Point("c", 10.12, 77.12)], known=KNOWN)

    assert result.source == "haversine_fallback"
    assert "straight-line" in result.warning
    assert result.matrix[("a", "c")].is_estimated


def test_extend_matrix_haversine_mode_makes_no_call(tmp_path):
    r = Router(mode="haversine", cache_dir=tmp_path)
    base = r.matrix(KNOWN).matrix

    result = r.extend_matrix(base, [Point("c", 10.12, 77.12)], known=KNOWN)

    assert (START_ID, "c") in result.matrix and result.source == "haversine"


def _table_calls(fake):
    return sum("/table/" in url for url, _ in fake.calls)


def test_plan_matrix_covers_the_whole_shortlist_in_one_call(client, tmp_path):
    fake = FakeOSRM()
    client.app.state.planner.router = router(tmp_path, fake)
    stored = stored_plan(client)

    ids = set(stored.selection["shortlist_ids"]) | set(stored.selection["reserve_ids"])
    assert _table_calls(fake) == 1
    assert ids <= {p.id for p in stored.candidates}
    assert all((START_ID, poi_id) in stored.travel_matrix for poi_id in ids)
    assert len(stored.points) == len(stored.candidates) + 1


def test_adding_a_shortlisted_place_makes_no_matrix_call(client, tmp_path):
    fake = FakeOSRM()
    client.app.state.planner.router = router(tmp_path, fake)
    stored = stored_plan(client, number_of_days=1)
    scheduled = {v.poi.id for r in stored.itinerary.daily_routes.values() for v in r.visits}
    spare = [p.id for p in stored.candidates if p.id not in scheduled]
    assert spare, "the fixture shortlist should leave places unscheduled"
    calls = len(fake.calls)

    previews = [
        client.post(f"/api/itineraries/{stored.itinerary_id}/edit", json={
            "base_version": 1, "commit": False, "op": "insert_stop", "day": 1, "poi_id": poi_id,
        }) for poi_id in spare
    ]

    assert all(r.status_code == 200 for r in previews)
    assert len(fake.calls) == calls
    assert _table_calls(fake) == 1


def test_a_place_outside_the_shortlist_costs_one_matrix_call(client, tmp_path, poi_rows):
    fake = FakeOSRM()
    client.app.state.planner.router = router(tmp_path, fake)
    stored = stored_plan(client, number_of_days=1)
    outside = [p["poi_id"] for p in poi_rows if p["poi_id"] not in {c.id for c in stored.candidates}]
    assert outside, "the fixture should have places outside the shortlist"

    def preview(poi_id):
        response = client.post(f"/api/itineraries/{stored.itinerary_id}/edit", json={
            "base_version": 1, "commit": False, "op": "insert_stop", "day": 1, "poi_id": poi_id,
        })
        assert response.status_code == 200, response.text
        return response.json()

    outcomes = {poi_id: preview(poi_id)["status"] for poi_id in outside}
    assert _table_calls(fake) == 1 + len(outside)

    head = client.app.state.planner.repository.get(stored.itinerary_id)

    for poi_id, status in outcomes.items():
        # A feasible preview keeps the extended matrix; an infeasible one stores nothing at all.
        assert ((START_ID, poi_id) in head.travel_matrix) == (status == "preview")

    for poi_id in outside:
        preview(poi_id)

    assert _table_calls(fake) == 1 + len(outside)
