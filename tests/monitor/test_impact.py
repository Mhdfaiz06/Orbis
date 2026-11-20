"""impact.analyse / to_disruptions and explain, without LangGraph or HTTP (real Munnar plan, synthetic weather)."""

import json
from datetime import datetime, timedelta

import pytest

from backend.app.conditions.models import Forecast, HourForecast
from backend.app.monitor import explain as explain_mod
from backend.app.monitor.impact import (
    ConditionSnapshot,
    actionable,
    analyse,
    group_impacts,
    signature,
    to_disruptions,
)
from backend.app.scheduling.models import VisitStatus, WeatherCondition

from .conftest import MORNING


@pytest.fixture
def stored(monitor, trip):
    return monitor.repository.get(trip["itinerary_id"])


def snapshot_for(monitor, stored, **hourly):
    """Day-1 forecast: dry, except the given hours ({hour: {pop, mm, visibility_m}})."""

    base = monitor.snapshot(stored, MORNING)
    day = stored.itinerary.trip_request.start_date
    hours = []

    for h in range(24):
        values = {"pop": 10, "mm": 0.0, "visibility_m": 10000, **hourly.get(f"h{h}", {})}
        hours.append(HourForecast(at=datetime.combine(day, datetime.min.time()) + timedelta(hours=h), **values))

    base.forecast = Forecast(hours=hours, source_by_date={day: "mock"})
    return base


def outdoor_rain_stop(stored, snap):
    for v in stored.itinerary.daily_routes[1].visits:
        meta = snap.metas[v.poi.id]
        if meta["outdoor"] and not meta["indoor"] and meta["rain"] == "avoid":
            return v
    raise AssertionError("no outdoor stop on day 1")


def hours_of(visit):
    return [f"h{h}" for h in range(visit.arrival_time.hour, visit.departure_time.hour + 1)]


def test_rain_thresholds(monitor, stored):
    probe = snapshot_for(monitor, stored)
    stop = outdoor_rain_stop(stored, probe)

    below = snapshot_for(monitor, stored, **{h: {"pop": 59, "mm": 0.9} for h in hours_of(stop)})
    assert not [i for i in analyse(stored.itinerary, below, MORNING) if i.poi_id == stop.poi.id]

    likely = snapshot_for(monitor, stored, **{h: {"pop": 60, "mm": 0.0} for h in hours_of(stop)})
    hit = [i for i in analyse(stored.itinerary, likely, MORNING) if i.poi_id == stop.poi.id]
    assert [i.kind for i in hit] == ["rain"] and hit[0].severity in ("medium", "high")

    heavy = snapshot_for(monitor, stored, **{h: {"pop": 90, "mm": 6.0} for h in hours_of(stop)})
    hit = [i for i in analyse(stored.itinerary, heavy, MORNING) if i.poi_id == stop.poi.id]
    assert hit[0].severity == "high" and "6.0 mm/h" in hit[0].detail


def test_indoor_and_rain_ok_places_are_not_rain_impacts(monitor, stored):
    wet = snapshot_for(monitor, stored, **{f"h{h}": {"pop": 100, "mm": 8.0} for h in range(24)})
    impacts = analyse(stored.itinerary, wet, MORNING)

    for impact in impacts:
        meta = wet.metas[impact.poi_id]
        assert meta["outdoor"] and not meta["indoor"] and meta["rain"] == "avoid"

    assert all(i.severity == "high" for i in impacts if i.kind == "rain")


def test_fog_on_a_fog_sensitive_stop(monitor, stored):
    probe = snapshot_for(monitor, stored)
    stop = next((v for v in stored.itinerary.daily_routes[1].visits if probe.metas[v.poi.id]["fog_sensitive"]), None)

    if stop is None:
        pytest.skip("no fog-sensitive stop on day 1 of this plan")

    foggy = snapshot_for(monitor, stored, **{h: {"visibility_m": 600} for h in hours_of(stop)})
    hit = [i for i in analyse(stored.itinerary, foggy, MORNING) if i.poi_id == stop.poi.id and i.kind == "fog"]
    assert hit and hit[0].severity == "medium" and "600 m" in hit[0].detail


def test_completed_and_past_stops_are_ignored(monitor, stored):
    wet = snapshot_for(monitor, stored, **{f"h{h}": {"pop": 100, "mm": 8.0} for h in range(24)})
    stop = outdoor_rain_stop(stored, wet)
    stop.status = VisitStatus.COMPLETED

    assert stop.poi.id not in {i.poi_id for i in analyse(stored.itinerary, wet, MORNING)}
    late = datetime.combine(MORNING.date(), datetime.max.time())
    assert not [i for i in analyse(stored.itinerary, wet, late) if i.day == 1]


def test_manual_closure_wins_over_weather(monitor, stored):
    stop = stored.itinerary.daily_routes[1].visits[0]
    wet = snapshot_for(monitor, stored, **{f"h{h}": {"pop": 100, "mm": 8.0} for h in range(24)})
    wet.closures = [{"id": "c1", "poi_id": stop.poi.id, "from_ts": stop.arrival_time.isoformat(),
                     "to_ts": stop.departure_time.isoformat(), "reason": "Landslide", "source": "manual"}]

    mine = [i for i in analyse(stored.itinerary, wet, MORNING) if i.poi_id == stop.poi.id]

    assert [(i.kind, i.severity) for i in mine] == [("closure", "high")]
    assert "Landslide" in mine[0].detail


def test_peak_is_low_and_only_actionable_when_enabled(monitor, stored):
    snap = snapshot_for(monitor, stored)
    stop = stored.itinerary.daily_routes[1].visits[0]
    meta = snap.metas[stop.poi.id]
    meta["crowd_profile"] = [
        {"days": "all", "from": f"{stop.arrival_time.hour:02d}:00", "to": f"{stop.arrival_time.hour + 1:02d}:00",
         "level": "high", "source": "estimate"},
        {"days": "all", "from": "00:00", "to": f"{stop.arrival_time.hour:02d}:00", "level": "low", "source": "estimate"},
        {"days": "all", "from": f"{stop.arrival_time.hour + 1:02d}:00", "to": "23:59", "level": "low", "source": "estimate"},
    ]
    meta["opening_hours"] = {d: [["06:00", "20:00"]] for d in ("mon", "tue", "wed", "thu", "fri", "sat", "sun")}

    peak = [i for i in analyse(stored.itinerary, snap, MORNING) if i.kind == "peak" and i.poi_id == stop.poi.id]

    assert peak and peak[0].severity == "low" and "estimate" in peak[0].detail
    assert peak[0] not in actionable(peak, include_peak=False)
    assert actionable(peak, include_peak=True) == peak


def test_to_disruptions_and_signature(monitor, stored):
    wet = snapshot_for(monitor, stored, **{f"h{h}": {"pop": 100, "mm": 8.0} for h in range(9, 13)})
    impacts = [i for i in analyse(stored.itinerary, wet, MORNING) if i.kind == "rain" and i.day == 1]
    assert impacts, "fixture: some outdoor stop between 09 and 13"

    [disruption] = to_disruptions(impacts)
    [group] = group_impacts(impacts)

    assert disruption.affected_poi_ids == [i.poi_id for i in impacts]
    assert disruption.new_weather == WeatherCondition.RAIN
    assert disruption.current_time == group.window[0]
    assert disruption.reason.startswith("rain ")
    sig = signature([group])
    assert sig == signature(group_impacts(list(reversed(impacts)))) and sig.startswith("rain:day1:")


# explain

def test_deterministic_text_names_the_facts_only(monitor, stored):
    wet = snapshot_for(monitor, stored, **{f"h{h}": {"pop": 100, "mm": 8.0} for h in range(9, 13)})
    groups = group_impacts([i for i in analyse(stored.itinerary, wet, MORNING) if i.day == 1 and i.kind == "rain"])
    changes = [{"action": "removed", "day": 1, "poi_id": "a", "name": "Place A", "from": "09:00", "to": None},
               {"action": "added", "day": 1, "poi_id": "b", "name": "Place B", "from": None, "to": "09:10"}]

    text = explain_mod.deterministic(groups, changes, {"travel_minutes": 5, "cost": 0})

    assert text.startswith("Rain is forecast") and "drop Place A, add Place B (+5 min driving)" in text


def test_llm_wording_is_used_only_when_it_restates_the_facts(monitor, stored):
    wet = snapshot_for(monitor, stored, **{f"h{h}": {"pop": 100, "mm": 8.0} for h in range(9, 13)})
    groups = group_impacts([i for i in analyse(stored.itinerary, wet, MORNING) if i.day == 1 and i.kind == "rain"])
    names = {i.name for g in groups for i in g.impacts}
    changes = []
    facts = explain_mod.deterministic(groups, changes, {})
    good = json.dumps({"explanation": "Heads up: " + facts})

    text, source, rejected = explain_mod.explain(groups, changes, {}, all_names=names | {"Elsewhere Falls"},
                                                 llm=lambda p: good, mode="llm")
    assert source == "llm" and rejected is None and text.startswith("Heads up")

    for reply, why in (("not json", "not JSON"),
                       (json.dumps({"explanation": facts + " Try Elsewhere Falls."}), "places not in the proposal"),
                       (json.dumps({"explanation": facts + " Only 99 minutes."}), "numbers not in the facts"),
                       (json.dumps({"explanation": "x" * 500}), "longer than")):
        text, source, rejected = explain_mod.explain(groups, changes, {}, all_names=names | {"Elsewhere Falls"},
                                                     llm=lambda p, r=reply: r, mode="llm")
        assert source == "deterministic" and text == facts and why in rejected

    def down(prompt):
        raise RuntimeError("Gemini unavailable")

    text, source, rejected = explain_mod.explain(groups, changes, {}, all_names=names, llm=down, mode="llm")
    assert source == "deterministic" and "Gemini unavailable" in rejected
