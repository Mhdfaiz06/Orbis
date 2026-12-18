"""Explicit JSON-safe conversion of scheduler objects (dates, times, sets, enums, dataclasses).

Used by the itinerary repositories (in-memory copies and the Postgres payload columns). Every
to_* has a matching from_* and the pair must round-trip exactly (tests/backend/test_store.py).
"""

from __future__ import annotations

from datetime import date, datetime, time
from typing import Optional

from ..scheduling.models import (
    POI,
    Itinerary,
    Location,
    POIType,
    Route,
    TimeWindow,
    TravelInfo,
    TravelMode,
    TripRequest,
    Visit,
    VisitStatus,
    WeatherCondition,
)
from .routing import DayRoute, Point


def _t(value: Optional[time]) -> Optional[str]:
    return value.isoformat() if value is not None else None


def _pt(value: Optional[str]) -> Optional[time]:
    return time.fromisoformat(value) if value is not None else None


def _dt(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat() if value is not None else None


def _pdt(value: Optional[str]) -> Optional[datetime]:
    return datetime.fromisoformat(value) if value is not None else None


# POI

def poi_to_dict(poi: POI) -> dict:
    loc = poi.location

    return {
        "id": poi.id,
        "name": poi.name,
        "location": {"latitude": loc.latitude, "longitude": loc.longitude, "address": loc.address,
                     "city": loc.city, "country": loc.country},
        "poi_type": poi.poi_type.value,
        "categories": list(poi.categories),
        "description": poi.description,
        "visit_duration_minutes": poi.visit_duration_minutes,
        "opening_windows": [[_t(w.start), _t(w.end)] for w in poi.opening_windows],
        "operating_days": sorted(poi.operating_days),
        "closed_dates": sorted(d.isoformat() for d in poi.closed_dates),
        "entry_cost": poi.entry_cost,
        "currency": poi.currency,
        "preference_score": poi.preference_score,
        "is_mandatory": poi.is_mandatory,
        "is_locked": poi.is_locked,
        "indoor": poi.indoor,
        "outdoor": poi.outdoor,
        "wheelchair_accessible": poi.wheelchair_accessible,
        "suitable_weather": sorted(w.value for w in poi.suitable_weather),
        "requires_reservation": poi.requires_reservation,
        "reservation_available": poi.reservation_available,
        "capacity": poi.capacity,
        "is_open_now": poi.is_open_now,
        "last_updated": _dt(poi.last_updated),
        "data_confidence": poi.data_confidence,
    }


def poi_from_dict(data: dict) -> POI:
    loc = data["location"]

    return POI(
        id=data["id"],
        name=data["name"],
        location=Location(loc["latitude"], loc["longitude"], loc.get("address"), loc.get("city"), loc.get("country")),
        poi_type=POIType(data["poi_type"]),
        categories=list(data["categories"]),
        description=data.get("description"),
        visit_duration_minutes=data["visit_duration_minutes"],
        opening_windows=[TimeWindow(_pt(a), _pt(b)) for a, b in data["opening_windows"]],
        operating_days=set(data["operating_days"]),
        closed_dates={date.fromisoformat(d) for d in data["closed_dates"]},
        entry_cost=data["entry_cost"],
        currency=data["currency"],
        preference_score=data["preference_score"],
        is_mandatory=data["is_mandatory"],
        is_locked=data["is_locked"],
        indoor=data["indoor"],
        outdoor=data["outdoor"],
        wheelchair_accessible=data.get("wheelchair_accessible"),
        suitable_weather={WeatherCondition(w) for w in data["suitable_weather"]},
        requires_reservation=data["requires_reservation"],
        reservation_available=data.get("reservation_available"),
        capacity=data.get("capacity"),
        is_open_now=data.get("is_open_now"),
        last_updated=_pdt(data.get("last_updated")),
        data_confidence=data["data_confidence"],
    )


# trip request / itinerary

def request_to_dict(request: TripRequest) -> dict:
    return {
        "destination": request.destination,
        "start_date": request.start_date.isoformat(),
        "number_of_days": request.number_of_days,
        "budget": request.budget,
        "currency": request.currency,
        "daily_start_time": _t(request.daily_start_time),
        "daily_end_time": _t(request.daily_end_time),
        "travel_mode": request.travel_mode.value,
        "interests": list(request.interests),
        "preferred_categories": list(request.preferred_categories),
        "must_visit": list(request.must_visit),
        "start_location_id": request.start_location_id,
        "end_location_id": request.end_location_id,
        "lunch_start": _t(request.lunch_start),
        "lunch_minutes": request.lunch_minutes,
        "return_to_start": request.return_to_start,
        "group_size": request.group_size,
        "accessibility_required": request.accessibility_required,
        "weather_condition": request.weather_condition.value,
        "weather_windows": [[_t(a), _t(b), c.value] for a, b, c in request.weather_windows],
        "not_before": request.not_before.isoformat() if request.not_before else None,
        # spec 16 profile (absent in older stored plans)
        "day_windows": {d.isoformat(): [[_t(a), _t(b)] for a, b in ws] for d, ws in request.day_windows.items()},
        "max_visits_per_day": request.max_visits_per_day,
        "buffer_minutes": request.buffer_minutes,
    }


def request_from_dict(data: dict) -> TripRequest:
    return TripRequest(
        destination=data["destination"],
        start_date=date.fromisoformat(data["start_date"]),
        number_of_days=data["number_of_days"],
        budget=data["budget"],
        currency=data["currency"],
        daily_start_time=_pt(data["daily_start_time"]),
        daily_end_time=_pt(data["daily_end_time"]),
        travel_mode=TravelMode(data["travel_mode"]),
        interests=list(data["interests"]),
        preferred_categories=list(data["preferred_categories"]),
        must_visit=list(data["must_visit"]),
        start_location_id=data.get("start_location_id"),
        end_location_id=data.get("end_location_id"),
        lunch_start=_pt(data.get("lunch_start")),
        lunch_minutes=data["lunch_minutes"],
        return_to_start=data["return_to_start"],
        group_size=data["group_size"],
        accessibility_required=data["accessibility_required"],
        weather_condition=WeatherCondition(data["weather_condition"]),
        weather_windows=[(_pt(a), _pt(b), WeatherCondition(c)) for a, b, c in data.get("weather_windows", [])],
        not_before=datetime.fromisoformat(data["not_before"]) if data.get("not_before") else None,
        day_windows={date.fromisoformat(d): [(_pt(a), _pt(b)) for a, b in ws]
                     for d, ws in (data.get("day_windows") or {}).items()},
        max_visits_per_day=data.get("max_visits_per_day"),
        buffer_minutes=data.get("buffer_minutes", 0),
    )


def visit_to_dict(visit: Visit) -> dict:
    return {
        "poi": poi_to_dict(visit.poi),
        "arrival_time": _dt(visit.arrival_time),
        "departure_time": _dt(visit.departure_time),
        "travel_time_from_previous": visit.travel_time_from_previous,
        "travel_distance_from_previous": visit.travel_distance_from_previous,
        "waiting_time_minutes": visit.waiting_time_minutes,
        "status": visit.status.value,
        "locked": visit.locked,
        "added_by": visit.added_by,
    }


def visit_from_dict(data: dict) -> Visit:
    return Visit(
        poi=poi_from_dict(data["poi"]),
        arrival_time=_pdt(data["arrival_time"]),
        departure_time=_pdt(data["departure_time"]),
        travel_time_from_previous=data["travel_time_from_previous"],
        travel_distance_from_previous=data["travel_distance_from_previous"],
        waiting_time_minutes=data["waiting_time_minutes"],
        status=VisitStatus(data["status"]),
        locked=data["locked"],
        added_by=data.get("added_by", "planner"),
    )


def route_to_dict(route: Route) -> dict:
    return {
        "visits": [visit_to_dict(v) for v in route.visits],
        "total_cost": route.total_cost,
        "total_distance_km": route.total_distance_km,
        "total_travel_time_minutes": route.total_travel_time_minutes,
        "total_waiting_time_minutes": route.total_waiting_time_minutes,
        "score": route.score,
    }


def route_from_dict(data: dict) -> Route:
    return Route(
        visits=[visit_from_dict(v) for v in data["visits"]],
        total_cost=data["total_cost"],
        total_distance_km=data["total_distance_km"],
        total_travel_time_minutes=data["total_travel_time_minutes"],
        total_waiting_time_minutes=data["total_waiting_time_minutes"],
        score=data["score"],
    )


def itinerary_to_dict(itinerary: Itinerary) -> dict:
    return {
        "trip_request": request_to_dict(itinerary.trip_request),
        "daily_routes": {str(day): route_to_dict(r) for day, r in sorted(itinerary.daily_routes.items())},
        "total_cost": itinerary.total_cost,
        "total_distance_km": itinerary.total_distance_km,
        "total_travel_time_minutes": itinerary.total_travel_time_minutes,
        "score": itinerary.score,
        "version": itinerary.version,
    }


def itinerary_from_dict(data: dict) -> Itinerary:
    return Itinerary(
        trip_request=request_from_dict(data["trip_request"]),
        daily_routes={int(day): route_from_dict(r) for day, r in data["daily_routes"].items()},
        total_cost=data["total_cost"],
        total_distance_km=data["total_distance_km"],
        total_travel_time_minutes=data["total_travel_time_minutes"],
        score=data["score"],
        version=data["version"],
    )


# routing

def matrix_to_list(matrix: dict) -> list[list]:
    return [
        [a, b, info.distance_km, info.travel_time_minutes, info.travel_mode.value, info.is_estimated, info.traffic_factor]
        for (a, b), info in sorted(matrix.items())
    ]


def matrix_from_list(rows: list[list]) -> dict:
    return {
        (a, b): TravelInfo(a, b, km, minutes, TravelMode(mode), estimated, traffic)
        for a, b, km, minutes, mode, estimated, traffic in rows
    }


def point_to_dict(point: Optional[Point]) -> Optional[dict]:
    return None if point is None else {"id": point.id, "lat": point.lat, "lon": point.lon}


def point_from_dict(data: Optional[dict]) -> Optional[Point]:
    return None if data is None else Point(data["id"], data["lat"], data["lon"])


def day_route_to_dict(route: DayRoute) -> dict:
    return {"geometry": route.geometry, "legs": route.legs, "source": route.source, "warning": route.warning}


def day_route_from_dict(data: dict) -> DayRoute:
    return DayRoute(data["geometry"], data["legs"], data["source"], data.get("warning"))
