"""Request and response models for the monitor routes (V1_API_AND_DATA.md section 3)."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from ..schemas import DeltaOut, EditChangeOut, ItineraryOut


class TickIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    itinerary_ids: list[str] = Field(default_factory=list)


class ThresholdResetIn(BaseModel):
    """{"kind": "rain"} resets one kind; {} resets every kind."""

    model_config = ConfigDict(extra="forbid")

    kind: Optional[str] = None


class SkippedOut(BaseModel):
    itinerary_id: str
    reason: str


class TickOut(BaseModel):
    checked: int
    proposals_created: list[str]
    skipped: list[SkippedOut]
    warnings: list[str] = Field(default_factory=list)
    trace_id: str


class ImpactOut(BaseModel):
    poi_id: str
    day: int
    kind: Literal["rain", "fog", "closure", "delay", "peak"]
    detail: str


class ProposalOut(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    id: str
    itinerary_id: str
    base_version: int
    status: Literal["pending", "accepted", "declined", "expired", "superseded"]
    source: Literal["monitor_rain", "monitor_fog", "monitor_closure", "user_delay", "monitor_peak"]
    severity: Literal["low", "medium", "high"]
    created_at: Optional[str]
    expires_at: Optional[str]
    decided_at: Optional[str] = None
    signature: str
    reason: str
    impacts: list[ImpactOut]
    changes: list[EditChangeOut]
    delta: DeltaOut
    warnings: list[str] = Field(default_factory=list)
    preview_itinerary: ItineraryOut
    explanation: str
    explanation_source: Literal["deterministic", "llm"]
    benefit: Optional[float] = None          # decision score (None on proposals made before the score existed)
    cost: Optional[float] = None
    decision_reason: Optional[str] = None


class CheckOut(BaseModel):
    proposal: Optional[ProposalOut]
    skipped: Optional[str] = None
    warnings: list[str] = Field(default_factory=list)
    trace_id: str


class AcceptIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    base_version: int = Field(ge=1)


class DeclineIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: str = Field(default="", max_length=500)


class ClosureIn(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    poi_id: str
    from_: str = Field(alias="from", pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?$")
    to: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?$")
    reason: str = Field(default="", max_length=200)
    source: Literal["manual", "curated"] = "manual"
    region: str = Field(default="munnar", pattern=r"^[a-z0-9_]+$")


class ClosureOut(BaseModel):
    id: str
    region: str
    poi_id: str
    from_ts: str
    to_ts: str
    reason: Optional[str] = None
    source: str


class DelayIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    minutes: int = Field(ge=1, le=600)
    from_time: str = Field(pattern=r"^\d{2}:\d{2}$")
    day: int = Field(ge=1)
    commit: bool = False


class DelayOut(BaseModel):
    status: Literal["proposal", "applied", "unchanged"]
    proposal: Optional[ProposalOut] = None
    version: Optional[int] = None
    itinerary: Optional[ItineraryOut] = None
    warnings: list[str] = Field(default_factory=list)
    trace_id: str


class MockWeatherIn(BaseModel):
    """Dev only (WEATHER_MODE=mock): rain windows per date, replacing any set before. Empty clears them."""

    model_config = ConfigDict(extra="forbid")

    rain: dict[str, list[tuple[str, str]]] = Field(default_factory=dict)
