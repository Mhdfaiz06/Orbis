from __future__ import annotations

from datetime import time

import pytest

from backend.app.scheduling.edit_ops import EditContext, apply_edit, stay_bounds, try_insert_in_day
from backend.app.scheduling.models import VisitStatus
from tests.v1_scheduler_fixtures import itinerary, matrix_for, poi, request, serialise, town_pois


@pytest.fixture
def setup():
    pois = town_pois()
    req = request()
    matrix = matrix_for(pois.values())
    itin = itinerary({1: ["a", "b", "c"], 2: ["d", "e"]}, pois, req, matrix)
    return pois, req, matrix, itin


def ctx_for(itin, pois, req, matrix) -> EditContext:
    return EditContext(itinerary=itin, pois=dict(pois), request=req, travel_matrix=matrix, seed=1)


def ids(outcome, day):
    return [v.poi.id for v in outcome.itinerary.daily_routes[day].visits]


def codes(outcome):
    return [v["code"] for v in outcome.violations]


# remove_stop

def test_remove_stop_closes_up_the_day(setup):
    pois, req, matrix, itin = setup
    out = apply_edit(ctx_for(itin, pois, req, matrix), {"op": "remove_stop", "day": 1, "poi_id": "b"})

    assert out.feasible and "b" not in ids(out, 1)
    assert {"action": "removed", "poi_id": "b"}.items() <= out.changes[0].items()
    assert out.delta["visits"] == -1
    assert [v.poi.id for v in itin.daily_routes[1].visits] == ["a", "b", "c"]


def test_remove_locked_stop_is_an_anchor_conflict(setup):
    pois, req, matrix, itin = setup
    itin.daily_routes[1].visits[1].locked = True
    out = apply_edit(ctx_for(itin, pois, req, matrix), {"op": "remove_stop", "day": 1, "poi_id": "b"})

    assert not out.feasible and codes(out) == ["anchor_conflict"]
    assert out.itinerary is itin


def test_remove_unknown_stop(setup):
    pois, req, matrix, itin = setup
    out = apply_edit(ctx_for(itin, pois, req, matrix), {"op": "remove_stop", "day": 1, "poi_id": "zz"})

    assert codes(out) == ["unknown_poi"]


# insert_stop

def test_insert_at_best_position_is_feasible_and_user_placed(setup):
    pois, req, matrix, itin = setup
    out = apply_edit(ctx_for(itin, pois, req, matrix), {"op": "insert_stop", "day": 1, "poi_id": "f", "position": "best"})

    assert out.feasible and "f" in ids(out, 1)
    added = next(v for v in out.itinerary.daily_routes[1].visits if v.poi.id == "f")
    assert added.added_by == "user"
    assert any(c["action"] == "added" and c["poi_id"] == "f" for c in out.changes)


def test_insert_after_closing_reports_minutes_over(setup):
    pois, req, matrix, itin = setup
    pois["early"] = poi("early", 10.10, 77.06, opens=time(9, 0), closes=time(9, 30), duration=60)
    matrix = matrix_for(pois.values())
    itin = itinerary({1: ["a", "b", "c"], 2: ["d", "e"]}, pois, req, matrix)

    out = apply_edit(ctx_for(itin, pois, req, matrix), {"op": "insert_stop", "day": 1, "poi_id": "early", "position": "best"})

    assert not out.feasible
    assert out.violations[0]["code"] == "closes_before_arrival"
    assert out.violations[0]["minutes_over"] > 0
    assert "Closes 09:30" in out.violations[0]["message"]


def test_insert_duplicate_and_unknown(setup):
    pois, req, matrix, itin = setup
    ctx = ctx_for(itin, pois, req, matrix)

    assert codes(apply_edit(ctx, {"op": "insert_stop", "day": 2, "poi_id": "a"})) == ["duplicate_poi"]
    assert codes(apply_edit(ctx, {"op": "insert_stop", "day": 2, "poi_id": "nope"})) == ["unknown_poi"]


def test_insert_over_budget(setup):
    pois, req, matrix, _ = setup
    pois["dear"] = poi("dear", 10.09, 77.062, cost=1200)  # trip budget = 500 per day x 2 days
    matrix = matrix_for(pois.values())
    req = request(budget=500, group_size=1)
    itin = itinerary({1: ["a"], 2: ["d"]}, pois, req, matrix)

    out = apply_edit(ctx_for(itin, pois, req, matrix), {"op": "insert_stop", "day": 1, "poi_id": "dear"})

    assert codes(out) == ["budget_exceeded"]


def test_insert_at_index_keeps_the_given_position(setup):
    pois, req, matrix, itin = setup
    out = apply_edit(ctx_for(itin, pois, req, matrix),
                     {"op": "insert_stop", "day": 1, "poi_id": "k", "position": "index", "index": 0})

    assert out.feasible and ids(out, 1)[0] == "k"


def test_try_insert_in_day_does_not_change_the_itinerary(setup):
    pois, req, matrix, itin = setup
    before = serialise(itin)
    result = try_insert_in_day(ctx_for(itin, pois, req, matrix), 2, pois["f"])

    assert result is not None and result.extra_minutes >= 0 and result.route.visits[result.index].poi.id == "f"
    assert serialise(itin) == before


# move_stop

def test_move_stop_to_another_day(setup):
    pois, req, matrix, itin = setup
    out = apply_edit(ctx_for(itin, pois, req, matrix), {"op": "move_stop", "day": 1, "poi_id": "c", "to_day": 2})

    assert out.feasible and "c" not in ids(out, 1) and "c" in ids(out, 2)
    assert any(c["action"] == "moved" and c["poi_id"] == "c" for c in out.changes)


def test_move_to_index_and_move_locked(setup):
    pois, req, matrix, itin = setup
    ctx = ctx_for(itin, pois, req, matrix)
    out = apply_edit(ctx, {"op": "move_stop", "day": 1, "poi_id": "c", "to_day": 2, "to_index": 0})

    assert out.feasible and ids(out, 2)[0] == "c"

    itin.daily_routes[1].visits[0].locked = True
    out = apply_edit(ctx, {"op": "move_stop", "day": 1, "poi_id": "a", "to_day": 2})
    assert codes(out) == ["anchor_conflict"]


# reorder_day

def test_reorder_day_follows_the_given_order(setup):
    pois, req, matrix, itin = setup
    out = apply_edit(ctx_for(itin, pois, req, matrix), {"op": "reorder_day", "day": 1, "order": ["c", "a", "b"]})

    assert out.feasible and ids(out, 1) == ["c", "a", "b"]


def test_reorder_day_rejects_a_wrong_list_and_moving_a_lock(setup):
    pois, req, matrix, itin = setup
    ctx = ctx_for(itin, pois, req, matrix)

    assert codes(apply_edit(ctx, {"op": "reorder_day", "day": 1, "order": ["a", "b"]})) == ["unknown_poi"]

    itin.daily_routes[1].visits[0].locked = True
    assert codes(apply_edit(ctx, {"op": "reorder_day", "day": 1, "order": ["b", "a", "c"]})) == ["anchor_conflict"]


# set_duration

def test_set_duration_within_bounds(setup):
    pois, req, matrix, itin = setup
    out = apply_edit(ctx_for(itin, pois, req, matrix), {"op": "set_duration", "day": 1, "poi_id": "a", "minutes": 90})

    stay = next(v for v in out.itinerary.daily_routes[1].visits if v.poi.id == "a")
    assert out.feasible and stay.visit_duration() == 90
    assert any(c["action"] == "resized" for c in out.changes)
    assert stay_bounds(60) == (30, 180)


def test_set_duration_out_of_bounds_and_breaking_the_day(setup):
    pois, req, matrix, itin = setup
    ctx = ctx_for(itin, pois, req, matrix)

    assert codes(apply_edit(ctx, {"op": "set_duration", "day": 1, "poi_id": "a", "minutes": 10})) == ["duration_out_of_range"]

    long_day = itinerary({1: ["a", "b", "c", "d", "e", "f"], 2: ["g"]}, pois, request(), matrix)
    out = apply_edit(ctx_for(long_day, pois, req, matrix), {"op": "set_duration", "day": 1, "poi_id": "a", "minutes": 180})
    assert not out.feasible
    assert out.violations[0]["minutes_over"] > 0
    assert "remove_stop" in out.violations[0]["fixes"]


# set_lock, mark_status, optimise_day

def test_lock_survives_optimise_day(setup):
    pois, req, matrix, itin = setup
    ctx = ctx_for(itin, pois, req, matrix)
    locked = apply_edit(ctx, {"op": "set_lock", "day": 1, "poi_id": "b", "locked": True})
    assert locked.feasible

    pinned = next(v for v in locked.itinerary.daily_routes[1].visits if v.poi.id == "b")
    out = apply_edit(ctx_for(locked.itinerary, pois, req, matrix), {"op": "optimise_day", "day": 1})
    after = next(v for v in out.itinerary.daily_routes[1].visits if v.poi.id == "b")

    assert out.feasible
    assert ids(out, 1).index("b") == ids(locked, 1).index("b")
    assert after.arrival_time == pinned.arrival_time


def test_optimise_day_never_increases_drive_time(setup):
    pois, req, matrix, _ = setup
    itin = itinerary({1: ["h", "g", "f", "c"], 2: ["d"]}, pois, req, matrix)
    out = apply_edit(ctx_for(itin, pois, req, matrix), {"op": "optimise_day", "day": 1})

    assert out.feasible and out.delta["travel_minutes"] <= 0
    assert out.warnings and ("Saves" in out.warnings[0] or "Already" in out.warnings[0])


def test_completed_stops_are_never_changed_by_later_edits(setup):
    pois, req, matrix, itin = setup
    done = apply_edit(ctx_for(itin, pois, req, matrix), {"op": "mark_status", "day": 1, "poi_id": "a", "status": "completed"})
    first = done.itinerary.daily_routes[1].visits[0]
    assert first.status == VisitStatus.COMPLETED

    for op in ({"op": "optimise_day", "day": 1}, {"op": "remove_stop", "day": 1, "poi_id": "c"},
               {"op": "insert_stop", "day": 1, "poi_id": "k"}):
        out = apply_edit(ctx_for(done.itinerary, pois, req, matrix), op)
        kept = out.itinerary.daily_routes[1].visits[0]
        assert (kept.poi.id, kept.arrival_time, kept.departure_time) == (first.poi.id, first.arrival_time, first.departure_time)

    out = apply_edit(ctx_for(done.itinerary, pois, req, matrix), {"op": "remove_stop", "day": 1, "poi_id": "a"})
    assert codes(out) == ["anchor_conflict"]


def test_mark_status_skip_and_bad_status(setup):
    pois, req, matrix, itin = setup
    ctx = ctx_for(itin, pois, req, matrix)

    assert "b" not in ids(apply_edit(ctx, {"op": "mark_status", "day": 1, "poi_id": "b", "status": "skipped"}), 1)
    assert not apply_edit(ctx, {"op": "mark_status", "day": 1, "poi_id": "b", "status": "maybe"}).feasible


# swap_days, set_pace, regenerate_day

def test_swap_days(setup):
    pois, req, matrix, itin = setup
    out = apply_edit(ctx_for(itin, pois, req, matrix), {"op": "swap_days", "day": 1, "other_day": 2})

    assert out.feasible
    assert sorted(ids(out, 1)) == ["d", "e"] and sorted(ids(out, 2)) == ["a", "b", "c"]
    assert out.itinerary.daily_routes[2].visits[0].arrival_time.date() == req.start_date.replace(day=4)


def test_swap_days_flags_a_place_closed_on_the_new_date(setup):
    pois, req, matrix, itin = setup
    pois["a"].operating_days = {1}
    itin = itinerary({1: ["a", "b"], 2: ["d"]}, pois, req, matrix)

    out = apply_edit(ctx_for(itin, pois, req, matrix), {"op": "swap_days", "day": 1, "other_day": 2})

    assert not out.feasible and codes(out) == ["closed_on_day"]


def test_set_pace_lighter_and_busier(setup):
    pois, req, matrix, itin = setup
    ctx = ctx_for(itin, pois, req, matrix)

    lighter = apply_edit(ctx, {"op": "set_pace", "day": 1, "stops_per_day": 2})
    assert lighter.feasible and len(ids(lighter, 1)) == 2

    busier = apply_edit(ctx, {"op": "set_pace", "day": 2, "stops_per_day": 4})
    assert busier.feasible and len(ids(busier, 2)) == 4
    assert set(ids(busier, 2)).isdisjoint(ids(busier, 1))


def test_regenerate_day_keeps_locked_stops(setup):
    pois, req, matrix, itin = setup
    itin.daily_routes[1].visits[2].locked = True
    out = apply_edit(ctx_for(itin, pois, req, matrix), {"op": "regenerate_day", "day": 1})

    assert out.feasible and "c" in ids(out, 1)
    assert len(ids(out, 1)) >= 3


# cross-cutting

def test_unknown_op(setup):
    pois, req, matrix, itin = setup
    out = apply_edit(ctx_for(itin, pois, req, matrix), {"op": "teleport", "day": 1})

    assert codes(out) == ["unknown_op"]


def test_edits_are_deterministic(setup):
    pois, req, matrix, itin = setup

    for op in ({"op": "remove_stop", "day": 1, "poi_id": "b"}, {"op": "insert_stop", "day": 2, "poi_id": "f"},
               {"op": "set_pace", "day": 2, "stops_per_day": 4}, {"op": "regenerate_day", "day": 1}):
        first = apply_edit(ctx_for(itin, pois, req, matrix), op)
        second = apply_edit(ctx_for(itin, pois, req, matrix), op)
        assert serialise(first.itinerary) == serialise(second.itinerary)
        assert first.changes == second.changes


def test_locked_stop_never_moves_in_any_op(setup):
    pois, req, matrix, itin = setup
    itin.daily_routes[1].visits[1].locked = True
    pinned = itin.daily_routes[1].visits[1]
    ops = [
        {"op": "remove_stop", "day": 1, "poi_id": "a"},
        {"op": "insert_stop", "day": 1, "poi_id": "f"},
        {"op": "insert_stop", "day": 1, "poi_id": "f", "position": "index", "index": 0},
        {"op": "move_stop", "day": 1, "poi_id": "c", "to_day": 2},
        {"op": "move_stop", "day": 2, "poi_id": "d", "to_day": 1},
        {"op": "reorder_day", "day": 1, "order": ["c", "b", "a"]},
        {"op": "set_duration", "day": 1, "poi_id": "a", "minutes": 45},
        {"op": "optimise_day", "day": 1},
        {"op": "set_pace", "day": 1, "stops_per_day": 1},
        {"op": "set_pace", "day": 1, "stops_per_day": 5},
        {"op": "regenerate_day", "day": 1},
        {"op": "mark_status", "day": 1, "poi_id": "c", "status": "completed"},
    ]

    for op in ops:
        out = apply_edit(ctx_for(itin, pois, req, matrix), op)
        after = [v for v in out.itinerary.daily_routes[1].visits if v.poi.id == "b"]

        assert after, op
        assert (after[0].arrival_time, after[0].locked) == (pinned.arrival_time, True), op


def test_spans_are_emitted_through_the_stage_hook(setup):
    from contextlib import contextmanager

    pois, req, matrix, itin = setup
    seen = []

    @contextmanager
    def hook(name):
        seen.append(name)
        yield {}

    ctx = ctx_for(itin, pois, req, matrix)
    ctx.stage_hook = hook
    apply_edit(ctx, {"op": "remove_stop", "day": 1, "poi_id": "b"})

    assert seen[0] == "edit.apply" and "edit.rebuild_day" in seen and "edit.validate" in seen
