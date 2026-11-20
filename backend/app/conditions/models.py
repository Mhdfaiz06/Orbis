from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Optional


@dataclass(frozen=True)
class HourForecast:
    at: datetime
    pop: Optional[float] = None
    mm: Optional[float] = None
    code: Optional[int] = None
    visibility_m: Optional[float] = None
    temp_c: Optional[float] = None
    wind_kmh: Optional[float] = None


@dataclass
class Forecast:
    """Hourly weather for some dates; `source_by_date` says where each date came from."""

    hours: list[HourForecast] = field(default_factory=list)
    source_by_date: dict[date, str] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    def for_date(self, day: date) -> list[HourForecast]:
        return [h for h in self.hours if h.at.date() == day]

    def source_for(self, day: date) -> str:
        return self.source_by_date.get(day, "none")

    def label(self) -> str:
        sources = sorted(set(self.source_by_date.values()))
        return "+".join(sources) if sources else "none"


@dataclass
class Calendar:
    holidays: list[dict] = field(default_factory=list)
    school_vacations: list[dict] = field(default_factory=list)
    season_notes: list[dict] = field(default_factory=list)
    source: str = "estimate"

    def holiday(self, day: date) -> Optional[dict]:
        iso = day.isoformat()
        return next((h for h in self.holidays if h["date"] == iso), None)

    def vacation(self, day: date) -> Optional[dict]:
        from .data import in_month_day_range

        return next((v for v in self.school_vacations if in_month_day_range(day, v["from"], v["to"])), None)


@dataclass
class ConditionFlag:
    code: str
    level: str
    detail: str
    source: str

    def as_dict(self) -> dict:
        return {"code": self.code, "level": self.level, "detail": self.detail, "source": self.source}


@dataclass
class StopConditions:
    status: str
    opens: Optional[str]
    closes: Optional[str]
    fit: float
    flags: list[dict]
    queue_minutes: int
