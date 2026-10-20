from typing import List
from pydantic import BaseModel, Field


class UserPreferences(BaseModel):
    destination: str
    start_date: str
    number_of_days: int
    budget: float
    currency: str
    daily_start_time: str
    daily_end_time: str
    travel_mode: str
    interests: List[str]
    preferred_categories: List[str]
    must_visit: List[str]
    group_size: int
    accessibility_required: bool
    weather_condition: str


class POI(BaseModel):
    poi_id: str
    name: str
    category: str
    description: str
    latitude: float
    longitude: float
    visit_duration_minutes: int
    entry_cost: float
    indoor: bool
    outdoor: bool





    
from pydantic import BaseModel, Field, StrictInt

class ScoreBreakdown(BaseModel):
    interest_match: StrictInt = Field(ge=0, le=3)
    category_match: StrictInt = Field(ge=0, le=2)
    must_visit: StrictInt = Field(ge=0, le=2)
    poi_relevance: StrictInt = Field(ge=0, le=1)
    budget_match: StrictInt = Field(ge=0, le=1)
    weather_suitability: StrictInt = Field(ge=0, le=1)



class Recommendation(BaseModel):
    poi_id: str
    name: str

    score_breakdown: ScoreBreakdown

    recommendation_score: float = Field(
        ge=0,
        le=10
    )

    reason: str
    mandatory: bool




class RecommendResponse(BaseModel):
    recommended_places: List[Recommendation]




class SchedulerRecommendation(BaseModel):
    poi_id: str
    name: str
    recommendation_score: float = Field(
        ge=0,
        le=10
    )
    reason: str
    mandatory: bool


class SchedulerResponse(BaseModel):
    recommended_places: List[SchedulerRecommendation]