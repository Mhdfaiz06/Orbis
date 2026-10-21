from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time
from enum import Enum
from typing import Optional


# ============================================================
# ENUMS
# ============================================================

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


# ============================================================
# TIME WINDOW
# ============================================================

@dataclass(frozen=True)
class TimeWindow:
    """
    A period during which a POI can be visited.

    Example:
        09:00 - 18:00
    """

    start: time
    end: time

    def contains(self, value: time) -> bool:
        return self.start <= value <= self.end

    def duration_minutes(self) -> int:
        start_minutes = self.start.hour * 60 + self.start.minute
        end_minutes = self.end.hour * 60 + self.end.minute

        return max(0, end_minutes - start_minutes)


# ============================================================
# LOCATION
# ============================================================

@dataclass(frozen=True)
class Location:
    """
    Geographic location of a POI.

    Latitude and longitude are sufficient for the initial
    travel-matrix implementation. A routing service can later
    replace the estimated travel calculation.
    """

    latitude: float
    longitude: float

    address: Optional[str] = None
    city: Optional[str] = None
    country: Optional[str] = None


# ============================================================
# POI
# ============================================================

@dataclass
class POI:
    """
    Point of Interest.

    This is the main object passed from the data-injection
    layer to the scheduling engine.
    """

    # -------------------------
    # Identity
    # -------------------------

    id: str
    name: str

    location: Location

    poi_type: POIType = POIType.OTHER
    categories: list[str] = field(default_factory=list)
    description: Optional[str] = None

    # -------------------------
    # Visit information
    # -------------------------

    visit_duration_minutes: int = 60

    # Multiple windows are supported.
    #
    # Example:
    # 09:00-12:00
    # 14:00-18:00
    opening_windows: list[TimeWindow] = field(default_factory=list)

    # Days on which the POI operates.
    # 0 = Monday ... 6 = Sunday
    operating_days: set[int] = field(
        default_factory=lambda: set(range(7))
    )

    # -------------------------
    # Cost
    # -------------------------

    entry_cost: float = 0.0
    currency: str = "INR"

    # -------------------------
    # Preference / importance
    # -------------------------

    preference_score: float = 0.0

    # User explicitly requested this POI.
    is_mandatory: bool = False

    # A POI that should preferably remain fixed
    # during replanning.
    is_locked: bool = False

    # -------------------------
    # Physical characteristics
    # -------------------------

    indoor: bool = False
    outdoor: bool = True

    # Accessibility information.
    wheelchair_accessible: Optional[bool] = None

    # -------------------------
    # Weather suitability
    # -------------------------

    suitable_weather: set[WeatherCondition] = field(
        default_factory=lambda: {
            WeatherCondition.CLEAR,
            WeatherCondition.CLOUDY,
            WeatherCondition.RAIN,
            WeatherCondition.HOT,
            WeatherCondition.UNKNOWN,
        }
    )

    # -------------------------
    # Reservation / capacity
    # -------------------------

    requires_reservation: bool = False

    reservation_available: Optional[bool] = None

    capacity: Optional[int] = None

    # -------------------------
    # Live availability
    # -------------------------

    is_open_now: Optional[bool] = None

    # Data freshness timestamp.
    last_updated: Optional[datetime] = None

    # -------------------------
    # Reliability
    # -------------------------

    data_confidence: float = 1.0

    def is_open_on(self, visit_date: date) -> bool:
        """
        Check whether the POI operates on the given weekday.
        """

        return visit_date.weekday() in self.operating_days

    def is_open_at(self, visit_date: date, visit_time: time) -> bool:
        """
        Check whether a POI can be visited at a particular
        date and time.
        """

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
        """
        Check whether the POI is suitable for the current
        weather condition.
        """

        return weather in self.suitable_weather


# ============================================================
# TRAVEL INFORMATION
# ============================================================

@dataclass(frozen=True)
class TravelInfo:
    """
    Travel information between two locations.

    The first implementation can use Haversine distance and
    estimated travel time.

    Later this can contain values obtained from a routing API.
    """

    from_poi_id: str
    to_poi_id: str

    distance_km: float
    travel_time_minutes: int

    travel_mode: TravelMode = TravelMode.DRIVING

    # Whether this value came from a real routing service
    # rather than an estimate.
    is_estimated: bool = True

    # Optional traffic information.
    traffic_factor: Optional[float] = None

    def __getitem__(self, item: str):
        return getattr(self, item)


# ============================================================
# TRIP REQUEST
# ============================================================

@dataclass
class TripRequest:
    """
    User's travel requirements.

    This is the main input from the LLM / user-requirement
    module to the scheduling module.
    """

    destination: str

    start_date: date
    number_of_days: int = 1

    # -------------------------
    # Budget
    # -------------------------

    budget: Optional[float] = None
    currency: str = "INR"

    # -------------------------
    # Daily schedule
    # -------------------------

    daily_start_time: time = time(9, 0)
    daily_end_time: time = time(21, 0)

    # -------------------------
    # Travel mode
    # -------------------------

    travel_mode: TravelMode = TravelMode.DRIVING

    # -------------------------
    # User preferences
    # -------------------------

    interests: list[str] = field(default_factory=list)

    preferred_categories: list[str] = field(
        default_factory=list
    )

    # -------------------------
    # Mandatory places
    # -------------------------

    must_visit: list[str] = field(default_factory=list)

    # -------------------------
    # Starting / ending location
    # -------------------------

    start_location_id: Optional[str] = None
    end_location_id: Optional[str] = None

    # Daily break (e.g. lunch): no travel or visit may overlap it.
    lunch_start: Optional[time] = None
    lunch_minutes: int = 0

    # If true, the route should return to the starting location.
    return_to_start: bool = True

    # -------------------------
    # Group information
    # -------------------------

    group_size: int = 1

    # -------------------------
    # Accessibility
    # -------------------------

    accessibility_required: bool = False

    # -------------------------
    # Weather
    # -------------------------

    weather_condition: WeatherCondition = (
        WeatherCondition.UNKNOWN
    )


# ============================================================
# VISIT
# ============================================================

@dataclass
class Visit:
    """
    A POI after it has been scheduled into an itinerary.

    POI = static information.

    Visit = scheduled occurrence of that POI.
    """

    poi: POI

    arrival_time: datetime
    departure_time: datetime

    travel_time_from_previous: int = 0
    travel_distance_from_previous: float = 0.0

    waiting_time_minutes: int = 0

    status: VisitStatus = VisitStatus.PLANNED

    # Useful for ALNS / replanning.
    locked: bool = False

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


# ============================================================
# ROUTE
# ============================================================

@dataclass
class Route:
    """
    Ordered sequence of visits for one day.
    """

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


# ============================================================
# ITINERARY
# ============================================================

@dataclass
class Itinerary:
    """
    Complete multi-day travel plan.
    """

    trip_request: TripRequest

    daily_routes: dict[int, Route] = field(
        default_factory=dict
    )

    total_cost: float = 0.0
    total_distance_km: float = 0.0
    total_travel_time_minutes: int = 0

    score: float = 0.0

    # Useful for Phase 2.
    version: int = 1

    def get_route(self, day: int) -> Route:
        if day not in self.daily_routes:
            self.daily_routes[day] = Route()

        return self.daily_routes[day]


# ============================================================
# DISRUPTION / REPLANNING
# ============================================================

@dataclass
class Disruption:
    """
    Represents something that requires Phase 2 replanning.

    Examples:
        - POI closed
        - bad weather
        - user changes preference
        - delay
        - budget change
        - traffic increase
    """

    reason: str

    affected_poi_ids: list[str] = field(
        default_factory=list
    )

    current_time: Optional[datetime] = None

    current_location_id: Optional[str] = None

    new_weather: Optional[WeatherCondition] = None

    additional_budget: Optional[float] = None

    description: Optional[str] = None


# ============================================================
# SCHEDULING RESULT
# ============================================================

@dataclass
class SchedulingResult:
    """
    Output returned by the scheduling engine.
    """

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