from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime, time, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.app.conditions.data import (
    ConditionDataError,
    load_calendar,
    load_climate,
    load_defaults,
    poi_meta,
)
from backend.app.conditions.evaluate import evaluate_stop, scoring_multiplier, time_multiplier, weather_windows
from backend.app.conditions.itinerary import build_itinerary_conditions, fetch_forecast
from backend.app.conditions.models import Calendar, Forecast, HourForecast
from backend.app.conditions.schemas import ConditionsOut
from backend.app.conditions.weather import get_forecast, mock_hours
from backend.app.scheduling.models import Route
from backend.app.scheduling.scheduler import schedule_trip
from backend.app.scheduling.scoring import ScoringConfig, calculate_route_score
from backend.app.services.poi_repository import apply_overrides, load_region_pois
from recommender.shortlist import build_shortlist, fits_trip_days, trip_day_fit
from tests.v1_scheduler_fixtures import (
    day_route,
    itinerary,
    matrix_for,
    poi as sched_poi,
    request,
    town_pois,
)

ROOT = Path(__file__).resolve().parents[2]
TUESDAY = date(2026, 11, 3)
SATURDAY = date(2026, 11, 7)
DEFAULTS = load_defaults()
CALENDAR = load_calendar(DEFAULTS)
EMPTY_CALENDAR = Calendar()


def place(**extra) -> dict:
    row = {
        "poi_id": "p1", "name": "Test view", "category": "viewpoint", "indoor": False, "outdoor": True,
        "opening_windows": [["09:00", "17:00"]],
    }
    row.update(extra)
    return row


def at(day: date, hhmm: str) -> datetime:
    return datetime.combine(day, datetime.strptime(hhmm, "%H:%M").time())


def dry(day: date = TUESDAY) -> Forecast:
    return Forecast(hours=mock_hours(day), source_by_date={day: "mock"})


def hours_with(day: date, **values) -> Forecast:
    hours = [HourForecast(at=at(day, f"{h:02d}:00"), pop=10, mm=0.0, visibility_m=10000) for h in range(24)]
    hours = [HourForecast(**{**h.__dict__, **values}) if 10 <= h.at.hour < 12 else h for h in hours]
    return Forecast(hours=hours, source_by_date={day: "open-meteo"})


def stop(meta, start, minutes=60, forecast=None, calendar=EMPTY_CALENDAR, day=TUESDAY):
    begin = at(day, start)
    return evaluate_stop(meta, begin, begin + timedelta(minutes=minutes), forecast or dry(day), calendar)


# opening and closing edges

@pytest.mark.parametrize(
    "start, minutes, status",
    [
        ("15:00", 89, "open"),
        ("15:00", 91, "closes_soon"),
        ("16:00", 59, "closes_soon"),
        ("16:00", 60, "closes_soon"),
        ("16:00", 61, "closed"),
        ("08:59", 30, "closed"),
        ("09:00", 30, "open"),
    ],
)
def test_open_closes_soon_and_closed_edges(start, minutes, status):
    meta = poi_meta(place(category="historical"), {"categories": {}})
    result = stop(meta, start, minutes)

    assert result.status == status
    assert (result.opens, result.closes) == ("09:00", "17:00")
    assert result.fit == (0.0 if status == "closed" else result.fit)


def test_weekday_closing_and_per_weekday_hours():
    meta = poi_meta(place(category="museum", closed_weekdays=[1]), {"categories": {}})
    assert stop(meta, "10:00").status == "closed"

    per_day = poi_meta(place(opening_hours={"sat": [["06:00", "10:00"]]}), {"categories": {}})
    assert stop(per_day, "07:00", day=SATURDAY).status == "open"
    assert stop(per_day, "07:00").status == "closed"


def test_seasonal_closure_across_the_year_boundary():
    closure = {"from": "12-20", "to": "01-10", "reason": "Calving season", "source": "curated",
               "source_url": "https://example.org/notice"}
    meta = poi_meta(place(seasonal_closures=[closure], override_source="estimate"), {"categories": {}})

    for day, status in [(date(2026, 12, 19), "open"), (date(2026, 12, 20), "seasonal_closure"),
                        (date(2027, 1, 5), "seasonal_closure"), (date(2027, 1, 10), "seasonal_closure"),
                        (date(2027, 1, 11), "open")]:
        result = stop(meta, "10:00", day=day)
        assert result.status == status, day

    flag = stop(meta, "10:00", day=date(2027, 1, 5)).flags[0]
    assert flag["code"] == "seasonal_closure" and flag["source"] == "curated"


def test_manual_closure_closes_the_stop():
    meta = poi_meta(place(closures=[{"from_ts": "2026-11-03T08:00:00+05:30", "to_ts": "2026-11-03T12:00:00+05:30",
                                     "reason": "Landslide on the access road", "source": "manual"}]), {"categories": {}})

    assert stop(meta, "10:00").status == "closed"
    assert stop(meta, "13:00").status == "open"


# crowds

def test_weekend_peak_weekday_nothing_early_quiet():
    meta = poi_meta(place(), DEFAULTS)

    peak = stop(meta, "11:00", day=SATURDAY, calendar=CALENDAR)
    assert {"code": "peak", "level": "high", "detail": "Usually busy 10-16 on weekends (estimate)", "source": "estimate"} in peak.flags
    assert peak.queue_minutes == 15
    assert any(f["code"] == "queue" for f in peak.flags)

    assert not stop(meta, "11:00", calendar=CALENDAR).flags
    early = poi_meta(place(opening_windows=[["06:00", "18:00"]]), DEFAULTS)
    assert stop(early, "07:00", calendar=CALENDAR).flags[0]["code"] == "quiet"


def test_holiday_counts_as_a_weekend_and_is_flagged():
    christmas = date(2026, 12, 25)
    meta = poi_meta(place(opening_windows=[["06:00", "18:00"]]), DEFAULTS)
    result = stop(meta, "11:00", day=christmas, calendar=CALENDAR)
    codes = {f["code"] for f in result.flags}

    assert christmas.weekday() == 4
    assert {"peak", "holiday_crowd"} <= codes


def test_school_vacation_weekday_is_busy_like_a_weekend():
    meta = poi_meta(place(), DEFAULTS)
    weekday_in_vacation = date(2027, 4, 14)

    assert weekday_in_vacation.weekday() < 5
    assert any(f["code"] == "peak" for f in stop(meta, "11:00", day=weekday_in_vacation, calendar=CALENDAR).flags)


# weather thresholds

@pytest.mark.parametrize(
    "values, level",
    [({"pop": 59}, None), ({"pop": 60}, "medium"), ({"mm": 0.99}, None), ({"mm": 1.0}, "high")],
)
def test_rain_thresholds(values, level):
    meta = poi_meta(place(category="historical"), {"categories": {}})
    flags = stop(meta, "10:00", forecast=hours_with(TUESDAY, **values)).flags
    rain = [f for f in flags if f["code"] == "rain_risk"]

    assert (rain[0]["level"] if rain else None) == level
    assert all(f["source"] == "forecast" for f in rain)


def test_indoor_and_rain_loving_places_get_no_rain_flag():
    wet = hours_with(TUESDAY, mm=3.0)
    indoor = poi_meta(place(category="museum", indoor=True, outdoor=False), DEFAULTS)
    prefers = poi_meta(place(rain="prefer"), {"categories": {}})

    assert not [f for f in stop(indoor, "10:00", forecast=wet).flags if f["code"] == "rain_risk"]
    assert not [f for f in stop(prefers, "10:00", forecast=wet).flags if f["code"] == "rain_risk"]


@pytest.mark.parametrize("visibility, flagged", [(999, True), (1000, False)])
def test_fog_threshold_for_fog_sensitive_places(visibility, flagged):
    meta = poi_meta(place(), DEFAULTS)
    flags = stop(meta, "10:00", forecast=hours_with(TUESDAY, visibility_m=visibility)).flags

    assert any(f["code"] == "fog_risk" for f in flags) is flagged


def test_climatology_flags_say_typical_not_forecast():
    day = date(2027, 7, 14)
    forecast = get_forecast(10.08, 77.06, [day], today=TUESDAY, mode="live", climate=load_climate("munnar"))
    meta = poi_meta(place(opening_windows=[["06:00", "18:00"]]), DEFAULTS)
    flags = stop(meta, "06:00", 120, forecast=forecast, day=day).flags
    weather = [f for f in flags if f["code"] in ("rain_risk", "fog_risk")]

    assert weather
    assert all(f["source"] == "climatology" and "typical for this month" in f["detail"] for f in weather)
    assert not any("forecast" in f["detail"].lower() for f in flags)


def test_every_flag_has_a_source():
    closure = {"from": "11-01", "to": "11-02", "reason": "x"}
    meta = poi_meta(place(avoid_months=[11], seasonal_closures=[closure], override_source="estimate",
                          opening_windows=[["06:00", "18:00"]]), DEFAULTS)
    flags = []

    for day in (TUESDAY, SATURDAY, date(2026, 12, 25), date(2026, 11, 1)):
        for start in ("06:00", "10:00", "14:00"):
            flags += stop(meta, start, forecast=hours_with(day, mm=2.0, visibility_m=500), calendar=CALENDAR, day=day).flags

    assert {"off_season", "peak", "quiet", "rain_risk", "fog_risk", "holiday_crowd", "seasonal_closure", "queue"} <= {f["code"] for f in flags}
    assert all(f["source"] for f in flags)


# time multiplier

def test_time_multiplier_is_one_without_a_profile():
    meta = poi_meta(place(category="historical"), {"categories": {}})

    assert time_multiplier(meta, at(SATURDAY, "11:00"), CALENDAR) == 1.0


def test_time_multiplier_follows_crowds_and_season():
    meta = poi_meta(place(opening_windows=[["06:00", "18:00"]]), DEFAULTS)

    assert time_multiplier(meta, at(SATURDAY, "11:00"), CALENDAR) == 0.75
    assert time_multiplier(meta, at(TUESDAY, "07:00"), CALENDAR) == 1.1
    assert time_multiplier(meta, at(TUESDAY, "11:00"), CALENDAR) == 1.0

    off = poi_meta(place(avoid_months=[11]), {"categories": {}})
    assert time_multiplier(off, at(TUESDAY, "11:00"), CALENDAR) == 0.8


def test_peak_weighting_changes_the_order_of_two_tied_stops():
    a = sched_poi("a", 10.0950, 77.0600, preference=5.0)
    b = sched_poi("b", 10.0950, 77.0601, preference=5.0)
    matrix = matrix_for([a, b])
    req = request(start_date=SATURDAY, lunch_start=None, lunch_minutes=0, daily_start_time=time(9, 0))
    first_a = day_route([a, b], req, matrix)
    first_b = day_route([b, a], req, matrix)
    metas = {
        "a": poi_meta(place(poi_id="a", crowd_profile=[{"days": "weekend", "from": "09:00", "to": "10:00", "level": "high"}],
                            override_source="estimate"), {"categories": {}}),
        "b": poi_meta(place(poi_id="b", category="historical"), {"categories": {}}),
    }
    config = ScoringConfig(time_multiplier=scoring_multiplier(metas, CALENDAR))

    assert calculate_route_score(first_a) == pytest.approx(calculate_route_score(first_b), abs=0.05)
    assert calculate_route_score(first_b, config=config) > calculate_route_score(first_a, config=config)


# scheduler windows from a forecast

def test_rain_window_keeps_outdoor_stops_out_when_scheduling():
    day = TUESDAY
    forecast = Forecast(hours=mock_hours(day, [(time(14), time(17))]), source_by_date={day: "mock"})
    windows = weather_windows(forecast, day)
    pois = town_pois()
    req = request(number_of_days=1, weather_windows=windows)

    result = schedule_trip(list(pois.values()), req, travel_matrix=matrix_for(pois.values()))

    assert windows == [(time(14), time(17), windows[0][2])]
    assert result.feasible

    for v in result.itinerary.daily_routes[1].visits:
        if not v.poi.indoor:
            assert v.departure_time.time() <= time(14) or v.arrival_time.time() >= time(17)


# itinerary payload

class Recorder:
    def __init__(self):
        self.spans = []

    @contextmanager
    def __call__(self, name, input=None):
        handle = SimpleNamespace(output=None, meta={})
        yield handle
        self.spans.append((name, handle.output, handle.meta))


def test_itinerary_conditions_flag_rain_exactly_on_overlapping_outdoor_stops():
    pois = town_pois()
    req = request(number_of_days=1, lunch_start=None, lunch_minutes=0)
    matrix = matrix_for(pois.values())
    itin = itinerary({1: ["a", "m", "b", "c", "d", "e"]}, pois, req, matrix)
    stored = SimpleNamespace(itinerary=itin)
    hook = Recorder()
    forecast = fetch_forecast(10.08, 77.06, [TUESDAY], today=TUESDAY, mode="mock",
                              mock_rain={TUESDAY: [(time(14), time(17))]}, stage_hook=hook)

    payload = build_itinerary_conditions(stored, forecast, CALENDAR, defaults=DEFAULTS, stage_hook=hook,
                                         now=datetime(2026, 11, 2, 8, 0))

    ConditionsOut.model_validate(payload)
    assert payload["sources"]["weather"] == "mock"
    assert payload["days"][0]["summary"] == "Rain likely 14:00-17:00"
    assert len(payload["days"][0]["hours"]) == 24

    visits = {v.poi.id: v for v in itin.daily_routes[1].visits}
    rain_start, rain_end = at(TUESDAY, "14:00"), at(TUESDAY, "17:00")

    for s in payload["stops"]:
        v = visits[s["poi_id"]]
        overlaps = v.arrival_time < rain_end and rain_start < v.departure_time
        flagged = any(f["code"] == "rain_risk" for f in s["flags"])
        assert flagged == (overlaps and not v.poi.indoor), s["poi_id"]
        assert all(f["source"] for f in s["flags"])

    assert any(any(f["code"] == "rain_risk" for f in s["flags"]) for s in payload["stops"])
    assert [name for name, _, _ in hook.spans] == ["conditions.fetch", "conditions.evaluate"]


# data loaders and the shortlist hook

def test_defaults_and_climate_load_and_bad_values_fail_loudly(tmp_path):
    assert "viewpoint" in DEFAULTS["categories"]
    assert load_climate("munnar")["source"].startswith("https://")
    assert load_climate("nowhere") is None

    bad = tmp_path / "defaults.json"
    bad.write_text('{"categories": {"viewpoint": {"crowd": [{"days": "all", "from": "10:00", "to": "11:00", "level": "huge"}]}}, "calendar": {}}')

    with pytest.raises(ConditionDataError):
        load_defaults(bad)


def test_meta_keeps_the_source_of_every_value():
    curated = poi_meta(place(rain="ok", override_source="https://example.org/official"), DEFAULTS)
    estimated = poi_meta(place(), DEFAULTS)

    assert curated["sources"]["rain"] == "https://example.org/official" and curated["rain"] == "ok"
    assert estimated["sources"]["rain"] == "estimate" and estimated["rain"] == "avoid"
    assert estimated["sources"]["opening_hours"] == "estimate"


def test_overrides_carry_condition_keys_onto_pois():
    rows = [{"poi_id": "x", "name": "Some Park", "category": "nature", "entry_cost": 0}]
    patched = apply_overrides(rows, [{"match": ["Some Park"], "source": "estimate", "rain": "avoid",
                                      "seasonal_closures": [{"from": "02-01", "to": "03-31", "reason": "calving"}]}])

    assert patched[0]["rain"] == "avoid"
    assert patched[0]["seasonal_closures"][0]["reason"] == "calving"


def test_seasonal_closure_on_trip_dates_drops_the_place_with_a_reason():
    prefs = {"start_date": "2027-02-27", "number_of_days": 3, "daily_start_time": "09:00", "daily_end_time": "18:00"}
    closed = {"poi_id": "x", "name": "Park", "visit_duration_minutes": 60,
              "seasonal_closures": [{"from": "02-01", "to": "03-01", "reason": "calving season"}]}

    assert not fits_trip_days(closed, prefs)
    assert trip_day_fit(closed, prefs) == (False, "Closed 02-01 to 03-01 (calving season), on 2027-02-27")
    assert fits_trip_days(closed, {**prefs, "start_date": "2027-03-02"})


def test_shortlist_leaves_out_a_seasonally_closed_place():
    pois = load_region_pois("munnar", ROOT / "data")
    target = next(p for p in pois if p["name"] == "Eravikulam National Park")
    target["seasonal_closures"] = [{"from": "11-01", "to": "11-30", "reason": "test closure"}]
    prefs = {
        "destination": "Munnar", "start_date": "2026-11-03", "number_of_days": 2, "budget": 5000, "currency": "INR",
        "daily_start_time": "09:00", "daily_end_time": "18:00", "travel_mode": "car",
        "interests": ["nature", "wildlife"], "preferred_categories": ["nature", "wildlife"], "must_visit": [],
        "group_size": 2, "accessibility_required": False, "weather_condition": "clear",
    }

    ids = {p["poi_id"] for p in build_shortlist(prefs, pois).pois}
    assert target["poi_id"] not in ids

    target["seasonal_closures"] = []
    assert target["poi_id"] in {p["poi_id"] for p in build_shortlist(prefs, pois).pois}
