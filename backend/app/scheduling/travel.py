from __future__ import annotations

import math
from typing import Dict, Iterable, Tuple

from .models import POI, TravelInfo, TravelMode


# basic geographic calculation

EARTH_RADIUS_KM = 6371.0


def haversine_distance(
    latitude_1: float,
    longitude_1: float,
    latitude_2: float,
    longitude_2: float,
) -> float:
    lat1 = math.radians(latitude_1)
    lon1 = math.radians(longitude_1)

    lat2 = math.radians(latitude_2)
    lon2 = math.radians(longitude_2)

    delta_lat = lat2 - lat1
    delta_lon = lon2 - lon1

    a = (
        math.sin(delta_lat / 2) ** 2
        + math.cos(lat1)
        * math.cos(lat2)
        * math.sin(delta_lon / 2) ** 2
    )

    c = 2 * math.atan2(
        math.sqrt(a),
        math.sqrt(1 - a),
    )

    return EARTH_RADIUS_KM * c


# travel time estimation

DEFAULT_SPEEDS_KMPH = {
    TravelMode.WALKING: 5.0,
    TravelMode.CYCLING: 15.0,
    TravelMode.DRIVING: 30.0,
    TravelMode.TRANSIT: 25.0,
}


def estimate_travel_time(
    distance_km: float,
    travel_mode: TravelMode = TravelMode.DRIVING,
    average_speed_kmph: float | None = None,
) -> int:
    if distance_km <= 0:
        return 0

    if average_speed_kmph is None:
        average_speed_kmph = DEFAULT_SPEEDS_KMPH[travel_mode]

    if average_speed_kmph <= 0:
        raise ValueError("Average speed must be greater than zero.")

    travel_hours = distance_km / average_speed_kmph

    return max(1, math.ceil(travel_hours * 60))


# pairwise travel information

def calculate_travel_info(
    source: POI,
    destination: POI,
    travel_mode: TravelMode = TravelMode.DRIVING,
    average_speed_kmph: float | None = None,
) -> TravelInfo:
    if source.id == destination.id:
        return TravelInfo(
            from_poi_id=source.id,
            to_poi_id=destination.id,
            distance_km=0.0,
            travel_time_minutes=0,
            travel_mode=travel_mode,
            is_estimated=True,
        )

    distance = haversine_distance(
        source.location.latitude,
        source.location.longitude,
        destination.location.latitude,
        destination.location.longitude,
    )

    travel_time = estimate_travel_time(
        distance_km=distance,
        travel_mode=travel_mode,
        average_speed_kmph=average_speed_kmph,
    )

    return TravelInfo(
        from_poi_id=source.id,
        to_poi_id=destination.id,
        distance_km=distance,
        travel_time_minutes=travel_time,
        travel_mode=travel_mode,
        is_estimated=True,
    )


# travel matrix

TravelMatrix = Dict[Tuple[str, str], TravelInfo]


def build_travel_matrix(
    pois: Iterable[POI],
    travel_mode: TravelMode = TravelMode.DRIVING,
    average_speed_kmph: float | None = None,
) -> TravelMatrix:
    poi_list = list(pois)

    matrix: TravelMatrix = {}

    for source in poi_list:
        for destination in poi_list:
            info = calculate_travel_info(
                source=source,
                destination=destination,
                travel_mode=travel_mode,
                average_speed_kmph=average_speed_kmph,
            )

            matrix[(source.id, destination.id)] = info

    return matrix


# matrix access

def get_travel_info(
    matrix: TravelMatrix,
    from_poi_id: str,
    to_poi_id: str,
) -> TravelInfo:
    key = (from_poi_id, to_poi_id)

    if key not in matrix:
        raise KeyError(
            f"No travel information found for "
            f"{from_poi_id} -> {to_poi_id}"
        )

    return matrix[key]

def start_leg(request, poi_id: str, matrix: TravelMatrix) -> tuple[int, float]:
    start = getattr(request, "start_location_id", None)

    if start is None or (start, poi_id) not in matrix:
        return 0, 0.0

    info = matrix[(start, poi_id)]

    if isinstance(info, dict):
        return info["travel_time_minutes"], info["distance_km"]

    return info.travel_time_minutes, info.distance_km
