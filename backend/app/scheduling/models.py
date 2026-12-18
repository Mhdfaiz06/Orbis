from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time
from enum import Enum
from typing import Optional


# enums

class TravelMode(str, Enum):
    WALKING = "walking"
    CYCLING = "cycling"
    DRIVING = "driving"
    TRANSIT = "transit"


class POIType(str, Enum):
    ATTRACTION = "attraction"
    MUSEUM = "museum"
    HERITAGE = "heritage"
    BEACH = "beach"
    PARK = "park"
    TEMPLE = "temple"
    CHURCH = "church"
    MOSQUE = "mosque"
    RESTAURANT = "restaurant"
    CAFE = "cafe"
    SHOPPING = "shopping"
    ENTERTAINMENT = "entertainment"
    VIEWPOINT = "viewpoint"
    NATURE = "nature"
    OTHER = "other"


class WeatherCondition(str, Enum):
    CLEAR = "clear"
    CLOUDY = "cloudy"
    RAIN = "rain"
    HEAVY_RAIN = "heavy_rain"
    STORM = "storm"
    HOT = "hot"
    UNKNOWN = "unknown"


class VisitStatus(str, Enum):
    PLANNED = "planned"
    COMPLETED = "completed"
    SKIPPED = "skipped"
    CANCELLED = "cancelled"
    REMOVED = "removed"


class ConstraintType(str, Enum):
    HARD = "hard"
    SOFT = "soft"


# time window

@dataclass(frozen=True)
class TimeWindow:
    start: time
    end: time

    def contains(self, value: time) -> bool:
        return self.start <= value <= self.end

    def duration_minutes(self) -> int:
        start_minutes = self.start.hour * 60 + self.start.minute
        end_minutes = self.end.hour * 60 + self.end.minute

        return max(0, end_minutes - start_minutes)


# location

@dataclass(frozen=True)
class Location:
    latitude: float
    longitude: float

    address: Optional[str] = None
    city: Optional[str] = None
    country: Optional[str] = None


# poi

@dataclass
class POI:
    # identity

    id: str
    name: str

    location: Location

    poi_type: POIType = POIType.OTHER
    categories: list[str] = field(default_factory=list)
    description: Optional[str] = None

    # visit information

    visit_duration_minutes: int = 60

    opening_windows: list[TimeWindow] = field(default_factory=list)

    operating_days: set[int] = field(
        default_factory=lambda: set(range(7))
    )

    closed_dates: set[date] = field(default_factory=set)

    # cost

    entry_cost: float = 0.0
    currency: str = "INR"

    # preference / importance

    preference_score: float = 0.0

    is_mandatory: bool = False

    is_locked: bool = False

    # physical characteristics

    indoor: bool = False
    outdoor: bool = True

    wheelchair_accessible: Optional[bool] = None

    # weather suitability

    suitable_weather: set[WeatherCondition] = field(
        default_factory=lambda: {
            WeatherCondition.CLEAR,
            WeatherCondition.CLOUDY,
            WeatherCondition.RAIN,
            WeatherCondition.HOT,
            WeatherCondition.UNKNOWN,
        }
    )

    # reservation / capacity

    requires_reservation: bool = False

    reservation_available: Optional[bool] = None

    capacity: Optional[int] = None

    # live availability

    is_open_now: Optional[bool] = None

    last_updated: Optional[datetime] = None

    # reliability

    data_confidence: float = 1.0

    def is_open_on(self, visit_date: date) -> bool:
        return visit_date.weekday() in self.operating_days and visit_date not in self.closed_dates

    def is_open_at(self, visit_date: date, visit_time: time) -> bool:
        if not self.is_open_on(visit_date):
            return False

        if not self.opening_windows:
            return True

        return any(
            window.contains(visit_time)
            for window in self.opening_windows
        )

    def is_weather_suitable(
        self,
        weather: WeatherCondition
    ) -> bool:
        return weather in self.suitable_weather


# travel information

@dataclass(frozen=True)
class TravelInfo:
    from_poi_id: str
    to_poi_id: str

    distance_km: float
    travel_time_minutes: int

    travel_mode: TravelMode = TravelMode.DRIVING

    is_estimated: bool = True

    traffic_factor: Optional[float] = None

    def __getitem__(self, item: str):
        return getattr(self, item)


# trip request

@dataclass
class TripRequest:
    destination: str

    start_date: date
    number_of_days: int = 1

    # budget

    budget: Optional[float] = None
    currency: str = "INR"

    # daily schedule

    daily_start_time: time = time(9, 0)
    daily_end_time: time = time(21, 0)

    # clock rule (spec 5, hard rule 0): on the date of `not_before`, nothing starts before it (now rounded up to the
    # next 5 minutes when the plan was made or re-made). Other days keep `daily_start_time`.
    not_before: Optional[datetime] = None

    # travel mode

    travel_mode: TravelMode = TravelMode.DRIVING

    # user preferences

    interests: list[str] = field(default_factory=list)

    preferred_categories: list[str] = field(
        default_factory=list
    )

    # mandatory places

    must_visit: list[str] = field(default_factory=list)

    # starting / ending location

    start_location_id: Optional[str] = None
    end_location_id: Optional[str] = None

    lunch_start: Optional[time] = None
    lunch_minutes: int = 0

    return_to_start: bool = True

    # group information

    group_size: int = 1

    # accessibility

    accessibility_required: bool = False

    # weather

    weather_condition: WeatherCondition = (
        WeatherCondition.UNKNOWN
    )

    weather_windows: list[tuple[time, time, WeatherCondition]] = field(default_factory=list)

    # spec 16 profile: per-date availability windows (1..3 per day, sorted). A date that is absent uses
    # daily_start_time..daily_end_time. The gaps between windows are free time: no visit or travel in them.
    day_windows: dict[date, list[tuple[time, time]]] = field(default_factory=dict)

    # spec 16 pace: at most this many stops a day (None: no cap), and minutes of rest added after each drive
    max_visits_per_day: Optional[int] = None
    buffer_minutes: int = 0


# visit

@dataclass
class Visit:
    poi: POI

    arrival_time: datetime
    departure_time: datetime

    travel_time_from_previous: int = 0
    travel_distance_from_previous: float = 0.0

    waiting_time_minutes: int = 0

    status: VisitStatus = VisitStatus.PLANNED

    locked: bool = False

    added_by: str = "planner"

    def visit_duration(self) -> int:
        return max(
            0,
            int(
                (
                    self.departure_time
                    - self.arrival_time
                ).total_seconds()
                / 60
            )
        )


# route

@dataclass
class Route:
    visits: list[Visit] = field(default_factory=list)

    total_cost: float = 0.0
    total_distance_km: float = 0.0
    total_travel_time_minutes: int = 0
    total_waiting_time_minutes: int = 0

    score: float = 0.0

    def poi_ids(self) -> list[str]:
        return [
            visit.poi.id
            for visit in self.visits
        ]

    def contains(self, poi_id: str) -> bool:
        return poi_id in self.poi_ids()

    def add_visit(self, visit: Visit) -> None:
        self.visits.append(visit)


# itinerary

@dataclass
class Itinerary:
    trip_request: TripRequest

    daily_routes: dict[int, Route] = field(
        default_factory=dict
    )

    total_cost: float = 0.0
    total_distance_km: float = 0.0
    total_travel_time_minutes: int = 0

    score: float = 0.0

    version: int = 1

    def get_route(self, day: int) -> Route:
        if day not in self.daily_routes:
            self.daily_routes[day] = Route()

        return self.daily_routes[day]


# disruption / replanning

@dataclass
class Disruption:
    reason: str

    affected_poi_ids: list[str] = field(
        default_factory=list
    )

    current_time: Optional[datetime] = None

    current_location_id: Optional[str] = None

    new_weather: Optional[WeatherCondition] = None

    additional_budget: Optional[float] = None

    description: Optional[str] = None

    delay_minutes: Optional[int] = None


# scheduling result

@dataclass
class SchedulingResult:
    itinerary: Itinerary

    feasible: bool

    violations: list[str] = field(
        default_factory=list
    )

    warnings: list[str] = field(
        default_factory=list
    )

    replanned: bool = False

    message: str = ""

    unmet_must_visit: list[dict] = field(
        default_factory=list
    )

def windows_on(request: TripRequest, day_date: date) -> list[tuple[time, time]]:
    """The day's availability windows (spec 16): its own `day_windows` entry, else one daily start-end window."""
    own = (getattr(request, "day_windows", None) or {}).get(day_date)
    return sorted(own) if own else [(request.daily_start_time, request.daily_end_time)]


def day_end_at(request: TripRequest, day_date: Optional[date] = None) -> datetime:
    """When the day's last window ends."""
    day = day_date or request.start_date
    # a replan may pull daily_end_time in; with day windows it is the latest end over all days
    return datetime.combine(day, min(windows_on(request, day)[-1][1], request.daily_end_time))


def day_start_at(request: TripRequest, day_date: Optional[date] = None) -> datetime:
    """When `day_date` (default: the request's start_date) starts: the daily start time, or `not_before` when that is
    later on the same date (hard rule 0: nothing is scheduled before now)."""
    day = day_date or request.start_date
    # a replan pushes daily_start_time later (the rest of a day); with day windows it is the earliest start
    start = datetime.combine(day, max(windows_on(request, day)[0][0], request.daily_start_time))
    nb = request.not_before
    if nb is not None and nb.date() == start.date() and nb > start:
        return nb
    return start
