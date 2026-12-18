"""Pydantic request/response models for the backend API (docs/API_CONTRACTS.md §4)."""

from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from recommender.models import ScoreBreakdown, UserPreferences

HHMM = r"^([01]\d|2[0-3]):[0-5]\d$"


class StartIn(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


class MembersIn(BaseModel):
    adults: int = Field(default=1, ge=1, le=30)
    elders: int = Field(default=0, ge=0, le=30)
    children: int = Field(default=0, ge=0, le=30)
    infants: int = Field(default=0, ge=0, le=30)


class WindowIn(BaseModel):
    start: str = Field(pattern=HHMM)
    end: str = Field(pattern=HHMM)


class DayWindowsIn(BaseModel):
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    windows: list[WindowIn] = Field(min_length=1, max_length=3)


class InterestWeightIn(BaseModel):
    key: str = Field(pattern=r"^[a-z_]+$")
    weight: int = Field(ge=1, le=100)


class NeedsIn(BaseModel):
    step_free: bool = False
    pet: bool = False


class ProfileIn(BaseModel):
    """Spec 16 section 2: optional; every field changes the plan (see scheduling/profile.py)."""

    members: Optional[MembersIn] = None
    group_type: Optional[Literal["solo", "couple", "family", "friends", "seniors", "colleagues"]] = None
    districts: list[str] = Field(default_factory=list, max_length=14)
    day_windows: list[DayWindowsIn] = Field(default_factory=list, max_length=14)
    interests: list[InterestWeightIn] = Field(default_factory=list, max_length=14)
    pace: Literal["fast", "moderate", "relaxed"] = "moderate"
    crowd_policy: Literal["avoid", "quiet_times", "ignore"] = "quiet_times"
    needs: NeedsIn = Field(default_factory=NeedsIn)


class PlanRequest(BaseModel):
    preferences: UserPreferences
    region: str = Field(default="munnar", pattern=r"^[a-z0-9_]+$")
    start: Optional[StartIn] = None
    include_lunch: bool = True
    profile: Optional[ProfileIn] = None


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
    travel_minutes: int
    travel_km: float
    waiting_minutes: int
    entry_cost: float
    entry_cost_known: bool
    indoor: bool
    outdoor: bool
    mandatory: bool
    locked: bool
    status: str
    recommendation_score: float
    reason: str
    # past travellers kept visiting this place, so the plan gave it more weight (learning/affinity.py)
    popular_with_travellers: bool = False
    # v1: planner | user | monitor
    added_by: str = "planner"
    notes: Optional[str] = None
    # spec 11: the place facts the plan used for this stop (hours, status, rating with source and fetched_at)
    place_data: Optional[dict] = None
    # spec 16: why this stop, from the facts that chose it (at most 4, most important first)
    reasons: list[dict] = Field(default_factory=list)


class DayTotals(BaseModel):
    cost: float
    distance_km: float
    travel_minutes: int
    unknown_cost_visits: int = 0


class StepOut(BaseModel):
    """One turn-by-turn step (OSRM maneuver + our instruction text), spec 5 "Navigation mode"."""

    type: str
    modifier: Optional[str] = None
    name: str = ""
    exit: Optional[int] = None
    distance_m: float
    duration_s: float
    location: list[float]
    bearing_after: Optional[float] = None
    geometry: dict
    instruction: str


class LegOut(BaseModel):
    from_poi_id: str
    to_poi_id: str
    minutes: int
    km: float
    base_minutes: Optional[int] = None
    traffic_factor: float = 1.0
    traffic_samples: Optional[int] = None
    # road geometry and turn-by-turn steps of this leg (OSRM routing only; absent with straight lines)
    geometry: Optional[dict] = None
    steps: list[StepOut] = Field(default_factory=list)


class RerouteFrom(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


class RerouteRequest(BaseModel):
    itinerary_id: str
    from_: RerouteFrom = Field(alias="from")
    to_stop_id: str


class RerouteOut(BaseModel):
    """A route from where the traveller is to a stop of the trip, with steps (navigation start and reroutes)."""

    to_stop_id: str
    name: str
    geometry: dict
    distance_m: float
    duration_s: float
    steps: list[StepOut]
    source: str
    warning: Optional[str] = None
    # spec 9: every road found passes through an active closure
    no_alternative: bool = False


class RouteOut(BaseModel):
    geometry: dict
    legs: list[LegOut]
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
    breaks: list[BreakOut] = Field(default_factory=list)
    # spec 16: the traveller's availability windows that day (one window = the daily start-end)
    windows: list[dict] = Field(default_factory=list)


class StartOut(BaseModel):
    poi_id: str
    lat: float
    lon: float


class RoutingOut(BaseModel):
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
    # v1 versions (V1_API_AND_DATA.md section 1)
    parent_version: Optional[int] = None
    head_version: Optional[int] = None
    trip_code: Optional[str] = None
    source: Optional[str] = None
    summary: Optional[str] = None
    # spec 16: the profile the plan was made with, and the plan's real split of stops per interest
    profile: Optional[dict] = None
    mix: list[dict] = Field(default_factory=list)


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
    cache_hit: bool
    candidates: int
    shortlisted: int
    rain_reserve: list[str]
    recommended: list[RecommendationOut]
    itinerary: ItineraryOut
    unmet_must_visit: list[dict] = Field(default_factory=list)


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


# v1 editing and versions (V1_API_AND_DATA.md sections 1-2)

EditOp = Literal[
    "remove_stop", "insert_stop", "move_stop", "reorder_day", "set_duration", "set_lock", "set_note",
    "mark_status", "optimise_day", "swap_days", "shift_dates", "set_pace", "regenerate_day", "set_start",
    "replan_from_here", "set_stay", "set_arrival",
]
RemovalReason = Literal["not_interested", "too_far", "too_expensive", "been_there", "too_crowded", "other"]


class EditStartIn(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    name: Optional[str] = None


class EditRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    base_version: int = Field(ge=1)
    commit: bool = True
    op: EditOp
    day: Optional[int] = Field(default=None, ge=1)
    poi_id: Optional[str] = None
    reason: Optional[RemovalReason] = None
    suggest: Optional[int] = Field(default=None, ge=0, le=8)
    position: Literal["best", "index"] = "best"
    index: Optional[int] = Field(default=None, ge=0)
    to_day: Optional[int] = Field(default=None, ge=1)
    to_index: Optional[int] = Field(default=None, ge=0)
    order: Optional[list[str]] = None
    minutes: Optional[int] = Field(default=None, ge=1, le=600)
    # set_arrival (spec 16): the new arrival time of `poi_id` on `day`
    arrival: Optional[str] = Field(default=None, pattern=HHMM)
    locked: Optional[bool] = None
    note: Optional[str] = Field(default=None, max_length=500)
    status: Optional[Literal["completed", "skipped", "planned"]] = None
    other_day: Optional[int] = Field(default=None, ge=1)
    start_date: Optional[str] = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    stops_per_day: Optional[int] = Field(default=None, ge=1, le=12)
    start: Optional[EditStartIn] = None


class EditChangeOut(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    action: Literal["removed", "added", "moved", "retimed", "resized", "locked", "status", "noted"]
    day: int
    poi_id: str
    name: str
    from_: Optional[str] = Field(default=None, alias="from")
    to: Optional[str] = None
    detail: str = ""


class DeltaOut(BaseModel):
    travel_minutes: int = 0
    travel_km: float = 0.0
    cost: float = 0.0
    score: float = 0.0
    visits: int = 0


class ViolationOut(BaseModel):
    code: str
    poi_id: Optional[str] = None
    day: Optional[int] = None
    minutes_over: Optional[int] = None
    message: str
    fixes: list[str] = Field(default_factory=list)
    # set_arrival: the nearest arrival that works (spec 15 "nearest valid fix")
    suggested_arrival: Optional[str] = None


class SuggestionSlotOut(BaseModel):
    day: int
    index: int
    arrival: str
    departure: str
    extra_minutes: int
    extra_km: float
    extra_cost: float


class SuggestionFlagOut(BaseModel):
    code: str
    source: str


class SuggestionOut(BaseModel):
    poi_id: str
    name: str
    category: str
    subcategory: Optional[str] = None
    lat: float
    lon: float
    source: Literal["recommender", "shortlist", "region"]
    rank_score: float
    slot: SuggestionSlotOut
    flags: list[SuggestionFlagOut]
    reason: str
    estimates: list[str]


class EditResponse(BaseModel):
    status: Literal["applied", "preview", "infeasible"]
    version: int
    itinerary: ItineraryOut
    changes: list[EditChangeOut]
    delta: DeltaOut
    violations: list[ViolationOut]
    warnings: list[str]
    suggestions: list[SuggestionOut]
    trace_id: str


class SuggestionsResponse(BaseModel):
    version: int
    suggestions: list[SuggestionOut]
    trace_id: str


class VersionOut(BaseModel):
    version: int
    parent_version: Optional[int] = None
    created_at: Optional[str] = None
    source: Literal["plan", "user_edit", "monitor", "undo", "restore"]
    summary: str = ""


class RestoreRequest(BaseModel):
    version: int = Field(ge=1)
    base_version: int = Field(ge=1)


class UndoRequest(BaseModel):
    base_version: int = Field(ge=1)


class HeadOut(BaseModel):
    version: int
    updated_at: Optional[str] = None


class VersionedItineraryResponse(BaseModel):
    version: int
    itinerary: ItineraryOut
    trace_id: str


class NlParseIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str


class NlParseOut(BaseModel):
    preferences: dict[str, Any]
    missing: list[str]
    assumptions: list[str]
    source: Literal["rules", "llm"]
