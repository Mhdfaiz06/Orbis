"""Trips and groups (V1_API_AND_DATA.md section 4)."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Header, Request
from pydantic import BaseModel, Field

from recommender.group import GroupError

from ..api.routes import RecommendationOut, _error_body, _http_error, itinerary_out
from ..observability import trace
from .service import GroupService, Unauthorized
from .store import MemberNotFound, TripNotFound

router = APIRouter(tags=["groups"])


class MemberPrefs(BaseModel):
    interests: list[str]
    starred: list[str] = Field(default_factory=list)
    pace: str = "balanced"
    budget_per_person: float
    must_visit: list[str] = Field(default_factory=list, description="poi_ids")
    avoid: list[str] = Field(default_factory=list, description="poi_ids")
    mobility: str = "any"


class MemberIn(BaseModel):
    display_name: str
    preferences: MemberPrefs


class TripIn(BaseModel):
    name: str = "Group trip"
    region: str = Field(pattern=r"^[a-z0-9_]+$")
    start_date: str
    days: int = Field(ge=1, le=7)
    creator: MemberIn


def get_groups(request: Request) -> GroupService:
    return request.app.state.groups


def _bearer(authorization: Optional[str]) -> Optional[str]:
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    return None


def _error(e: Exception):
    if isinstance(e, TripNotFound):
        return _error_body(404, "not_found", f"No trip has the code {e.args[0]}. Check the code and try again.")

    if isinstance(e, MemberNotFound):
        return _error_body(404, "not_found", f"Member {e.args[0]} is not in this trip.")

    if isinstance(e, Unauthorized):
        return _error_body(401, "unauthorized", str(e))

    if isinstance(e, GroupError):
        return _error_body(422, "validation", str(e))

    raise _http_error(e) from e


def _code(code: str) -> str:
    return code.strip().upper()


@router.post("/api/trips")
def create_trip(body: TripIn, groups: GroupService = Depends(get_groups)):
    try:
        trip, member, token = groups.create(body.name, body.region, body.start_date, body.days,
                                            body.creator.model_dump())
    except Exception as e:
        return _error(e)

    return {"trip_code": trip["trip_code"], "member_id": member["member_id"], "member_token": token,
            "trip": groups.view(trip["trip_code"])}


@router.post("/api/trips/{code}/join")
def join_trip(code: str, body: MemberIn, groups: GroupService = Depends(get_groups)):
    try:
        member, token = groups.join(_code(code), body.display_name, body.preferences.model_dump())
    except Exception as e:
        return _error(e)

    return {"member_id": member["member_id"], "member_token": token}


@router.put("/api/trips/{code}/members/{member_id}/preferences")
def update_preferences(code: str, member_id: str, body: MemberPrefs, groups: GroupService = Depends(get_groups),
                       authorization: Optional[str] = Header(None)):
    try:
        groups.update_preferences(_code(code), member_id, _bearer(authorization), body.model_dump())
        return next(m for m in groups.view(_code(code))["members"] if m["member_id"] == member_id)
    except Exception as e:
        return _error(e)


@router.get("/api/trips/{code}")
def get_trip(code: str, groups: GroupService = Depends(get_groups)):
    try:
        return groups.view(_code(code))
    except Exception as e:
        return _error(e)


@router.post("/api/trips/{code}/plan")
def plan_trip(code: str, groups: GroupService = Depends(get_groups), authorization: Optional[str] = Header(None)):
    try:
        with trace() as trace_id:
            outcome, block = groups.plan(_code(code), _bearer(authorization))
    except Exception as e:
        return _error(e)

    stored = outcome.stored
    itinerary = itinerary_out(stored, outcome.feasible, outcome.violations, outcome.warnings, stored.version)
    data = itinerary.model_dump()

    for day in data["days"]:
        for v in day["visits"]:
            v["fits"] = block["fits"].get(v["poi_id"], [])

    return {
        "trace_id": trace_id,
        "recommender_mode": outcome.recommender_mode,
        "cache_hit": outcome.cache_hit,
        "candidates": outcome.candidates,
        "shortlisted": outcome.shortlisted,
        "rain_reserve": outcome.rain_reserve,
        "recommended": [RecommendationOut(**r.model_dump()).model_dump() for r in outcome.recommendations.recommended_places],
        "itinerary": data,
        "group": block,
    }
