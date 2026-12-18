from __future__ import annotations

from datetime import date, time, timedelta
from typing import Iterable, Optional

from recommender.models import Recommendation, ScoreBreakdown, UserPreferences
from recommender.scoring import calculate_budget_score
from recommender.weather_scoring import calculate_weather_score

from ..scheduling.models import (
    POI,
    Location,
    POIType,
    TimeWindow,
    TravelMode,
    TripRequest,
    WeatherCondition,
)

CATEGORY_TO_POI_TYPE: dict[str, POIType] = {
    "historical": POIType.HERITAGE,
    "nature": POIType.NATURE,
    "religious": POIType.TEMPLE,
    "museum": POIType.MUSEUM,
    "adventure": POIType.ATTRACTION,
    "wildlife": POIType.NATURE,
    "shopping": POIType.SHOPPING,
    "viewpoint": POIType.VIEWPOINT,
    "beach": POIType.BEACH,
    "leisure": POIType.PARK,
}

_RELIGIOUS_NAME_TYPES = (
    (("church", "cathedral", "chapel"), POIType.CHURCH),
    (("mosque", "masjid", "juma"), POIType.MOSQUE),
)

WEATHER_ALIASES: dict[str, WeatherCondition] = {
    "clear": WeatherCondition.CLEAR,
    "sunny": WeatherCondition.CLEAR,
    "cloudy": WeatherCondition.CLOUDY,
    "rain": WeatherCondition.RAIN,
    "rainy": WeatherCondition.RAIN,
    "heavy_rain": WeatherCondition.HEAVY_RAIN,
    "storm": WeatherCondition.STORM,
    "hot": WeatherCondition.HOT,
    "unknown": WeatherCondition.UNKNOWN,
}

TRAVEL_MODE_ALIASES: dict[str, TravelMode] = {
    "driving": TravelMode.DRIVING,
    "car": TravelMode.DRIVING,
    "taxi": TravelMode.DRIVING,
    "walking": TravelMode.WALKING,
    "cycling": TravelMode.CYCLING,
    "transit": TravelMode.TRANSIT,
    "bus": TravelMode.TRANSIT,
}

DEFAULT_OPENING_WINDOW = TimeWindow(time(9, 0), time(18, 0))

WET_WEATHER = {
    WeatherCondition.RAIN,
    WeatherCondition.HEAVY_RAIN,
    WeatherCondition.STORM,
}

ALL_WEATHER = set(WeatherCondition)


class AdapterError(ValueError):
    """Raised when recommender output cannot be joined with POI data."""


def parse_hhmm(value: str) -> time:
    try:
        hour, minute = value.split(":")
        if int(hour) == 24 and int(minute) == 0:  # "open until midnight" in place facts
            return time(23, 59)
        return time(int(hour), int(minute))
    except ValueError as e:
        raise AdapterError(f"Invalid time '{value}', expected HH:MM.") from e


def parse_weather(value: str) -> WeatherCondition:
    key = value.strip().lower().replace(" ", "_")

    if key not in WEATHER_ALIASES:
        raise AdapterError(
            f"Unknown weather '{value}'. Expected one of: "
            + ", ".join(sorted(WEATHER_ALIASES))
        )

    return WEATHER_ALIASES[key]


def parse_travel_mode(value: str) -> TravelMode:
    key = value.strip().lower()

    if key not in TRAVEL_MODE_ALIASES:
        raise AdapterError(
            f"Unknown travel mode '{value}'. Expected one of: "
            + ", ".join(sorted(TRAVEL_MODE_ALIASES))
        )

    return TRAVEL_MODE_ALIASES[key]


_WORSHIP_SUBCATEGORY_TYPES = {"church": POIType.CHURCH, "mosque": POIType.MOSQUE, "temple": POIType.TEMPLE}


def poi_type_for(category: str, name: str, subcategory: str | None = None) -> POIType:
    if category not in CATEGORY_TO_POI_TYPE:
        raise AdapterError(f"No POIType mapping for category '{category}'.")

    poi_type = CATEGORY_TO_POI_TYPE[category]

    if poi_type is POIType.TEMPLE and subcategory is not None:
        if subcategory not in _WORSHIP_SUBCATEGORY_TYPES:
            raise AdapterError(f"Unknown worship subcategory '{subcategory}' for '{name}'.")
        return _WORSHIP_SUBCATEGORY_TYPES[subcategory]

    if poi_type is POIType.TEMPLE:
        lowered = name.lower()

        for words, special in _RELIGIOUS_NAME_TYPES:
            if any(word in lowered for word in words):
                return special

    return poi_type


def suitable_weather_for(indoor: bool, outdoor: bool) -> set[WeatherCondition]:
    """Outdoor-only places are unsuitable in rain/storm; anything with an indoor part is fine."""

    if outdoor and not indoor:
        return ALL_WEATHER - WET_WEATHER

    return set(ALL_WEATHER)


def _opening_windows(poi: dict) -> list[TimeWindow]:
    windows = poi.get("opening_windows")

    if not windows:
        return [DEFAULT_OPENING_WINDOW]

    return [TimeWindow(parse_hhmm(start), parse_hhmm(end)) for start, end in windows]


def closed_dates_in_trip(closures: list[dict], first_day: date, days: int) -> set[date]:
    """Expand seasonal closure ranges (`YYYY-MM-DD` or `MM-DD`, inclusive) into closed dates inside the trip."""
    trip = [first_day + timedelta(days=i) for i in range(max(1, days))]
    out: set[date] = set()
    for closure in closures:
        start_s, end_s = closure["from"], closure["to"]
        if len(start_s) == 10 and len(end_s) == 10:
            a, b = date.fromisoformat(start_s), date.fromisoformat(end_s)
            out |= {d for d in trip if a <= d <= b}
        else:
            lo = tuple(int(x) for x in start_s.split("-"))
            hi = tuple(int(x) for x in end_s.split("-"))
            for d in trip:
                here = (d.month, d.day)
                hit = (lo <= here <= hi) if lo <= hi else (here >= lo or here <= hi)
                if hit:
                    out.add(d)
    return out


def to_scheduler_poi(
    poi: dict,
    recommendation: Recommendation,
    start_date: Optional[date] = None,
    number_of_days: Optional[int] = None,
) -> POI:
    closed = set(poi.get("closed_weekdays", []))
    closed_dates: set[date] = {
        d if isinstance(d, date) else date.fromisoformat(d)
        for d in poi.get("closed_dates", ())
    }
    if start_date is not None and number_of_days is not None:
        closed_dates |= closed_dates_in_trip(poi.get("seasonal_closures", []), start_date, number_of_days)

    return POI(
        id=poi["poi_id"],
        name=poi["name"],
        location=Location(latitude=poi["latitude"], longitude=poi["longitude"]),
        poi_type=poi_type_for(poi["category"], poi["name"], poi.get("subcategory")),
        categories=[poi["category"]],
        description=poi["description"],
        visit_duration_minutes=poi["visit_duration_minutes"],
        opening_windows=_opening_windows(poi),
        operating_days=set(range(7)) - closed,
        closed_dates=closed_dates,
        entry_cost=float(poi["entry_cost"]),
        # spec 11: a small bonus from the smoothed Google rating (0 when unrated), plus what past trips taught
        # (learning/affinity.py, +-2 at most), kept inside the 0-10 score range
        preference_score=max(0.0, min(10.0, float(recommendation.recommendation_score)
                                      + float(poi.get("rating_bonus", 0.0)) + float(poi.get("learned_bonus", 0.0)))),
        is_mandatory=recommendation.mandatory,
        indoor=poi["indoor"],
        outdoor=poi["outdoor"],
        suitable_weather=suitable_weather_for(poi["indoor"], poi["outdoor"]),
    )


def reserve_recommendation(poi: dict, trip_budget: float) -> Recommendation:
    budget = calculate_budget_score(trip_budget, poi["entry_cost"])
    weather = calculate_weather_score("rainy", poi["indoor"], poi["outdoor"])

    return Recommendation(
        poi_id=poi["poi_id"],
        name=poi["name"],
        score_breakdown=ScoreBreakdown(
            interest_match=0, category_match=0, must_visit=0,
            poi_relevance=0, budget_match=budget, weather_suitability=weather,
        ),
        recommendation_score=budget + weather,
        reason="Rain reserve: indoor alternative kept for weather replans (not ranked by the recommender).",
        mandatory=False,
    )


def to_scheduler_pois(
    recommendations: Iterable[Recommendation],
    pois: list[dict],
    start_date: Optional[date] = None,
    number_of_days: Optional[int] = None,
) -> list[POI]:
    lookup = {poi["poi_id"]: poi for poi in pois}
    result = []

    for recommendation in recommendations:
        poi = lookup.get(recommendation.poi_id)

        if poi is None:
            raise AdapterError(
                f"Recommended poi_id '{recommendation.poi_id}' is not in the POI data."
            )

        if poi["name"] != recommendation.name:
            raise AdapterError(
                f"Name mismatch for {recommendation.poi_id}: "
                f"'{recommendation.name}' vs '{poi['name']}'."
            )

        result.append(to_scheduler_poi(poi, recommendation, start_date=start_date, number_of_days=number_of_days))

    return result


def to_trip_request(preferences: UserPreferences) -> TripRequest:
    if preferences.number_of_days < 1:
        raise AdapterError("number_of_days must be at least 1.")

    if preferences.budget <= 0:
        raise AdapterError("budget must be greater than zero.")

    try:
        start = date.fromisoformat(preferences.start_date)
    except ValueError as e:
        raise AdapterError(
            f"Invalid start_date '{preferences.start_date}', expected YYYY-MM-DD."
        ) from e

    day_start = parse_hhmm(preferences.daily_start_time)
    day_end = parse_hhmm(preferences.daily_end_time)

    if day_start >= day_end:
        raise AdapterError("daily_start_time must be before daily_end_time.")

    return TripRequest(
        destination=preferences.destination,
        start_date=start,
        number_of_days=preferences.number_of_days,
        budget=preferences.budget / preferences.number_of_days,
        currency=preferences.currency,
        daily_start_time=day_start,
        daily_end_time=day_end,
        travel_mode=parse_travel_mode(preferences.travel_mode),
        interests=list(preferences.interests),
        preferred_categories=list(preferences.preferred_categories),
        must_visit=[],
        return_to_start=False,
        group_size=preferences.group_size,
        accessibility_required=preferences.accessibility_required,
        weather_condition=parse_weather(preferences.weather_condition),
    )
