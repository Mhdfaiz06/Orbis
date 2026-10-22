"""Pydantic request/response models for the backend API (docs/API_CONTRACTS.md §4)."""

from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from recommender.models import ScoreBreakdown, UserPreferences

HHMM = r"^([01]\d|2[0-3]):[0-5]\d$"


class StartIn(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


class PlanRequest(BaseModel):
    preferences: UserPreferences
    region: str = Field(default="munnar", pattern=r"^[a-z0-9_]+$")
    # Each day's origin; default START_LAT/START_LON (Munnar town centre).
    start: Optional[StartIn] = None
    # Daily lunch break (LUNCH_START / LUNCH_MINUTES); false = no break.
    include_lunch: bool = True


class VisitOut(BaseModel):
    poi_id: str
    name: str
    category: str
    lat: float
    lon: float
    arrival: str
    departure: str
    # departure - arrival
    stay_minutes: int
    # from the previous stop (the day start point for the first visit)
    travel_minutes: int
    travel_km: float
    waiting_minutes: int
    entry_cost: float
    # false: entry_cost is the 0 default, not a known price
    entry_cost_known: bool
    indoor: bool
    outdoor: bool
    mandatory: bool
    locked: bool
    status: str
    recommendation_score: float
    reason: str


class DayTotals(BaseModel):
    # Sum of known entry costs only (visits with entry_cost_known=false count as 0).
    cost: float
    distance_km: float
    travel_minutes: int
    # Visits whose entry cost is not known.
    unknown_cost_visits: int = 0


class LegOut(BaseModel):
    from_poi_id: str
    to_poi_id: str
    minutes: int
    km: float


class RouteOut(BaseModel):
    # GeoJSON LineString, [lon, lat] pairs
    geometry: dict
    legs: list[LegOut]
    # osrm | cache | haversine | haversine_fallback | straight_line
    source: str


class BreakOut(BaseModel):
    type: Literal["lunch"]
    start: str
    end: str


class DayOut(BaseModel):
    day: int
    date: str
    visits: list[VisitOut]
    totals: DayTotals
    route: Optional[RouteOut] = None
    # Fixed breaks; no visit or travel overlaps them.
    breaks: list[BreakOut] = Field(default_factory=list)


class StartOut(BaseModel):
    poi_id: str
    lat: float
    lon: float


class RoutingOut(BaseModel):
    # osrm | cache | haversine | haversine_fallback
    source: str
    warning: Optional[str] = None


class ItineraryOut(BaseModel):
    itinerary_id: str
    region: str
    version: int
    days: list[DayOut]
    totals: DayTotals
    budget: float
    score: float
    feasible: bool
    violations: list[str]
    warnings: list[str]
    routing: Optional[RoutingOut] = None
    start: Optional[StartOut] = None


class RecommendationOut(BaseModel):
    poi_id: str
    name: str
    recommendation_score: float
    score_breakdown: ScoreBreakdown
    reason: str
    mandatory: bool


class PlanResponse(BaseModel):
    trace_id: str
    # live | canned | canned_fallback
    recommender_mode: str
    # true when the live ranking came from RECOMMENDER_CACHE (validator still applied)
    cache_hit: bool
    candidates: int
    shortlisted: int
    rain_reserve: list[str]
    recommended: list[RecommendationOut]
    itinerary: ItineraryOut


class DisruptionIn(BaseModel):
    type: Literal["weather", "closure", "delay"]
    poi_id: Optional[str] = None
    start: str = Field(pattern=HHMM)
    end: str = Field(pattern=HHMM)
    severity: Literal["low", "medium", "high"] = "high"
    weather: Optional[str] = None


class ReplanRequest(BaseModel):
    itinerary_id: str
    disruption: DisruptionIn
    day: int = Field(ge=1)
    consent: bool
    completed_poi_ids: list[str] = Field(default_factory=list)
    locked_poi_ids: list[str] = Field(default_factory=list)


class ChangeOut(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    action: Literal["removed", "added", "moved"]
    day: int
    poi_id: str
    name: str
    from_: Optional[str] = Field(default=None, alias="from")
    to: Optional[str] = None


class ReplanResponse(BaseModel):
    trace_id: str
    status: Literal["applied", "proposal", "unchanged"]
    affected_poi_ids: list[str]
    changes: list[ChangeOut]
    message: str
    itinerary: ItineraryOut


class SimulateRainRequest(BaseModel):
    itinerary_id: str
    day: int = Field(default=1, ge=1)
    start: str = Field(default="14:00", pattern=HHMM)
    end: str = Field(default="17:00", pattern=HHMM)
    severity: Literal["low", "medium", "high"] = "high"
    consent: bool = False
    completed_poi_ids: list[str] = Field(default_factory=list)


class TraceIn(BaseModel):
    trace_id: str
    span_id: str
    parent_id: Optional[str] = None
    stage: str
    component: str
    status: Literal["ok", "error"]
    started_at: str
    duration_ms: float = Field(ge=0)
    input: Any = None
    output: Any = None
    meta: dict = Field(default_factory=dict)
