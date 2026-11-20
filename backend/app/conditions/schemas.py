from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field


class HourOut(BaseModel):
    hour: int = Field(ge=0, le=23)
    pop: Optional[float] = None
    mm: Optional[float] = None
    code: Optional[int] = None
    visibility_m: Optional[float] = None
    temp_c: Optional[float] = None
    wind_kmh: Optional[float] = None


class DayConditionsOut(BaseModel):
    day: int
    date: str
    summary: str
    source: str
    hours: list[HourOut]


class FlagOut(BaseModel):
    code: Literal[
        "peak", "quiet", "rain_risk", "fog_risk", "off_season", "holiday_crowd", "queue", "closed", "seasonal_closure"
    ]
    level: Literal["low", "medium", "high"]
    detail: str
    source: str = Field(min_length=1)


class StopConditionsOut(BaseModel):
    poi_id: str
    day: int
    status: Literal["open", "closes_soon", "closed", "seasonal_closure"]
    opens: Optional[str] = None
    closes: Optional[str] = None
    fit: float = Field(ge=0, le=1)
    flags: list[FlagOut]
    queue_minutes: int = 0


class ConditionsOut(BaseModel):
    generated_at: str
    sources: dict[str, str]
    notes: list[str] = []
    days: list[DayConditionsOut]
    stops: list[StopConditionsOut]
