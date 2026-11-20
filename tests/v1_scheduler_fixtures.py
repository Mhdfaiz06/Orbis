"""Shared builders for the v1 scheduler tests (reorder, edit ops, weather windows, delay)."""

from __future__ import annotations

from datetime import date, datetime, time

from backend.app.scheduling.models import (
    Itinerary,
    Location,
    POI,
    Route,
    TimeWindow,
    TripRequest,
    Visit,
    WeatherCondition,
)
from backend.app.scheduling.timeline import retime_day
from backend.app.scheduling.travel import build_travel_matrix

START_DATE = date(2026, 11, 3)
START_ID = "__start__"
OUTDOOR_WEATHER = {WeatherCondition.CLEAR, WeatherCondition.CLOUDY, WeatherCondition.HOT, WeatherCondition.UNKNOWN}


def poi(
    poi_id: str,
    lat: float,
    lon: float,
    *,
    duration: int = 60,
    preference: float = 1.0,
    cost: float = 0.0,
    opens: time = time(8, 0),
    closes: time = time(18, 0),
    indoor: bool = False,
    locked: bool = False,
) -> POI:
    return POI(
        id=poi_id,
        name=f"Place {poi_id}",
        location=Location(lat, lon),
        visit_duration_minutes=duration,
        preference_score=preference,
        entry_cost=cost,
        opening_windows=[TimeWindow(opens, closes)],
        indoor=indoor,
        outdoor=not indoor,
        is_locked=locked,
        suitable_weather=(set(WeatherCondition) if indoor else set(OUTDOOR_WEATHER)),
    )


def start_poi() -> POI:
    return POI(id=START_ID, name="Start", location=Location(10.0889, 77.0595), visit_duration_minutes=0)


def request(**overrides) -> TripRequest:
    values = dict(
        destination="Munnar",
        start_date=START_DATE,
        number_of_days=2,
        daily_start_time=time(9, 0),
        daily_end_time=time(18, 0),
        start_location_id=START_ID,
        lunch_start=time(13, 0),
        lunch_minutes=45,
    )
    values.update(overrides)
    return TripRequest(**values)


def town_pois() -> dict[str, POI]:
    """Ten places within ~12 km of Munnar town (about 2 min/km at 30 km/h)."""

    coords = {
        "a": (10.0950, 77.0600), "b": (10.1050, 77.0700), "c": (10.0800, 77.0450),
        "d": (10.1200, 77.0500), "e": (10.0700, 77.0800), "f": (10.1100, 77.0900),
        "g": (10.0600, 77.0550), "h": (10.1300, 77.0750), "i": (10.0850, 77.1000),
        "k": (10.0990, 77.0350),
    }
    pois = {pid: poi(pid, lat, lon, preference=1.0 + i * 0.1) for i, (pid, (lat, lon)) in enumerate(coords.items())}
    pois["m"] = poi("m", 10.0905, 77.0640, indoor=True, preference=0.5)
    return pois


def matrix_for(pois) -> dict:
    return build_travel_matrix(list(pois) + [start_poi()])


def visit(p: POI, **flags) -> Visit:
    moment = datetime.combine(START_DATE, time(9, 0))
    return Visit(poi=p, arrival_time=moment, departure_time=moment, **flags)


def day_route(pois: list[POI], req: TripRequest, matrix, day: int = 1, **flags) -> Route:
    from backend.app.scheduling.edit_ops import day_request

    route, failure = retime_day([visit(p, **flags) for p in pois], day_request(req, day), matrix)
    assert route is not None, failure
    return route


def itinerary(day_plans: dict[int, list[str]], pois: dict[str, POI], req: TripRequest, matrix) -> Itinerary:
    return Itinerary(
        trip_request=req,
        daily_routes={day: day_route([pois[i] for i in ids], req, matrix, day) for day, ids in day_plans.items()},
    )


def serialise(itin: Itinerary) -> list:
    return [
        (day, v.poi.id, v.arrival_time.isoformat(), v.departure_time.isoformat(), v.locked, v.status.value, v.added_by)
        for day, route in sorted(itin.daily_routes.items())
        for v in route.visits
    ]
