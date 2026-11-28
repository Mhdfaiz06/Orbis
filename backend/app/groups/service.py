"""Group trips (F4): create, join, member preferences, merged plan with a fairness loop.

The merge and fairness rules are in recommender/group.py. This service stores trips and members (tokens only as
SHA-256 hashes), calls PlannerService.plan with the merged preferences, and re-plans at most twice with boosts for a
member who has a day with no stop they like. Only the plan it keeps is stored.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import date, datetime, timezone
from typing import Optional

from recommender.group import (
    GroupError,
    check_member_prefs,
    fairness_boosts,
    fits,
    member_satisfaction,
    merge_preferences,
)
from recommender.models import UserPreferences

from ..observability import new_id, span
from ..services.planner import PlanOutcome, PlannerService
from .store import MemberNotFound, TripStore

CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"   # no 0/O, 1/I/L
CODE_LENGTH = 6
MAX_FAIRNESS_REPLANS = 2
MAX_MEMBERS = 12
MAX_REGION_BOOSTS = 10


class Unauthorized(PermissionError):
    pass


def new_code() -> str:
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def public_member(m: dict) -> dict:
    """A member as GET returns it: never the token or its hash."""

    p = m["preferences"]
    return {"member_id": m["member_id"], "display_name": m["display_name"], "role": m["role"],
            "interests": p["interests"], "starred": p["starred"], "pace": p["pace"],
            "budget_per_person": p["budget_per_person"], "must_visit": p["must_visit"], "avoid": p["avoid"],
            "mobility": p.get("mobility", "any")}


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class GroupService:
    def __init__(self, planner: PlannerService, store: TripStore) -> None:
        self.planner = planner
        self.store = store

    def _places(self, region: str) -> dict[str, dict]:
        rows = self.planner._load_pois(region)

        if not rows:
            raise GroupError(f"No verified places for region '{region}'.")

        return {r["poi_id"]: r for r in rows}

    def _check_places(self, region: str, prefs: dict) -> None:
        places = self._places(region)
        unknown = [p for p in prefs["must_visit"] + prefs["avoid"] if p not in places]

        if unknown:
            raise GroupError(f"Not verified places in {region}: {', '.join(unknown)}.")

    def _member(self, code: str, name: str, prefs: dict, role: str) -> tuple[dict, str]:
        name = (name or "").strip()

        if not name or len(name) > 40:
            raise GroupError("A display name of 1 to 40 characters is needed.")

        if any(m["display_name"].casefold() == name.casefold() for m in self.store.members(code)):
            raise GroupError(f"Someone called {name} is already in this trip; pick another name.")

        if len(self.store.members(code)) >= MAX_MEMBERS:
            raise GroupError(f"A trip can have at most {MAX_MEMBERS} members.")

        token = secrets.token_urlsafe(24)
        member = {"member_id": f"m_{new_id()}", "trip_code": code, "display_name": name, "role": role,
                  "token_hash": hash_token(token), "preferences": prefs, "created_at": _now()}
        return member, token

    # trips and members

    def create(self, name: str, region: str, start_date: str, days: int, creator: dict) -> tuple[dict, dict, str]:
        try:
            date.fromisoformat(start_date)
        except ValueError as e:
            raise GroupError(f"start_date must be YYYY-MM-DD, got '{start_date}'.") from e

        if not 1 <= int(days) <= 7:
            raise GroupError("A trip is 1 to 7 days.")

        prefs = check_member_prefs(creator.get("preferences") or {})
        self._check_places(region, prefs)

        with span("trip.create", component="groups", input={"region": region, "days": days}) as s:
            for _ in range(10):
                code = new_code()
                trip = {"trip_code": code, "name": (name or "").strip()[:80] or "Group trip", "region": region,
                        "start_date": start_date, "days": int(days), "head_itinerary_id": None, "created_at": _now()}
                try:
                    self.store.add_trip(trip)
                    break
                except ValueError:
                    continue
            else:
                raise RuntimeError("Could not find a free trip code.")

            member, token = self._member(code, creator.get("display_name", ""), prefs, "owner")
            self.store.add_member(member)
            s.output = {"trip_code": code}

        return trip, member, token

    def join(self, code: str, display_name: str, preferences: dict) -> tuple[dict, str]:
        trip = self.store.get_trip(code)
        prefs = check_member_prefs(preferences or {})
        self._check_places(trip["region"], prefs)

        with span("trip.join", component="groups", input={"trip_code": code}) as s:
            member, token = self._member(code, display_name, prefs, "member")
            self.store.add_member(member)
            s.output = {"member_id": member["member_id"], "members": len(self.store.members(code))}

        return member, token

    def authenticate(self, code: str, token: Optional[str]) -> dict:
        self.store.get_trip(code)

        if not token:
            raise Unauthorized("A member token is needed (Authorization: Bearer <token>).")

        digest = hash_token(token)

        for m in self.store.members(code):
            if hmac.compare_digest(m["token_hash"], digest):
                return m

        raise Unauthorized("That member token is not valid for this trip.")

    def update_preferences(self, code: str, member_id: str, token: Optional[str], preferences: dict) -> dict:
        me = self.authenticate(code, token)

        if me["member_id"] != member_id:
            raise Unauthorized("You can only change your own preferences.")

        trip = self.store.get_trip(code)
        prefs = check_member_prefs(preferences or {})
        self._check_places(trip["region"], prefs)

        try:
            return self.store.update_preferences(code, member_id, prefs)
        except MemberNotFound:
            raise

    # plans

    def _visits(self, stored, places: dict[str, dict]) -> list[dict]:
        out = []

        for day, route in sorted(stored.itinerary.daily_routes.items()):
            for v in route.visits:
                row = places.get(v.poi.id, {})
                out.append({"day": day, "poi_id": v.poi.id, "name": v.poi.name,
                            "category": row.get("category", ""), "description": row.get("description", "")})

        return out

    def group_block(self, stored, members: list[dict], merged: Optional[dict] = None,
                    warnings: Optional[list[str]] = None) -> dict:
        places = self._places(stored.region)
        visits = self._visits(stored, places)
        satisfaction = member_satisfaction(visits, members, stored.itinerary.daily_routes.keys())
        fits_by_poi = {v["poi_id"]: [m["member_id"] for m in members if fits(v, m["preferences"])] for v in visits}
        warnings = list(warnings or [])

        for s in satisfaction:
            empty = [i + 1 for i, n in enumerate(s["per_day"]) if n == 0]

            if empty:
                note = (f"{s['name']} has no stop matching their interests on day {', '.join(map(str, empty))}: "
                        f"no matching place fitted the day.")
                if note not in warnings:
                    warnings.append(note)

        block = {"party_size": len(members), "member_satisfaction": satisfaction, "fits": fits_by_poi,
                 "warnings": warnings}

        if merged is not None:
            block["merged_preferences"] = merged

        return block

    def view(self, code: str) -> dict:
        trip = self.store.get_trip(code)
        members = self.store.members(code)
        out = {"trip": trip, "members": [public_member(m) for m in members],
               "head_itinerary_id": trip.get("head_itinerary_id"), "member_satisfaction": [], "fits": {},
               "head_version": None}

        if trip.get("head_itinerary_id"):
            stored = self.planner.repository.get(trip["head_itinerary_id"])
            block = self.group_block(stored, members)
            out.update(member_satisfaction=block["member_satisfaction"], fits=block["fits"],
                       head_version=stored.version, warnings=block["warnings"])

        return out

    def plan(self, code: str, token: Optional[str]) -> tuple[PlanOutcome, dict]:
        self.authenticate(code, token)
        trip = self.store.get_trip(code)
        members = self.store.members(code)
        places = self._places(trip["region"])

        with span("group.merge", component="groups", input={"trip_code": code, "members": len(members)}) as s:
            merged = merge_preferences(members, trip, {k: v["name"] for k, v in places.items()})
            s.output = {k: merged[k] for k in ("interests", "weights", "pace", "budget_per_person", "group_size",
                                               "avoid_ids", "must_visit_ids", "warnings")}

        prefs = UserPreferences(**{k: merged[k] for k in UserPreferences.model_fields})
        avoid = set(merged["avoid_ids"])
        boosts: dict[str, float] = {}
        best: Optional[tuple[tuple, PlanOutcome, dict]] = None

        for attempt in range(MAX_FAIRNESS_REPLANS + 1):
            outcome = self.planner.plan(prefs, trip["region"], exclude_ids=avoid, boosts=boosts, trip_code=code,
                                        save=False)
            visits = self._visits(outcome.stored, places)
            satisfaction = member_satisfaction(visits, members, outcome.stored.itinerary.daily_routes.keys())
            served = sum(1 for s in satisfaction if s["served"])
            rank = (outcome.feasible, served, sum(s["fit"] for s in satisfaction))

            if best is None or rank > best[0]:
                best = (rank, outcome, {"attempt": attempt + 1, "boosts": dict(boosts)})

            with span("group.fairness", component="groups", input={"attempt": attempt + 1, "boosts": boosts}) as s:
                unserved = [x["name"] for x in satisfaction if not x["served"]]
                s.output = {"served": served, "members": len(members), "unserved": unserved,
                            "satisfaction": satisfaction}

            if not unserved or attempt == MAX_FAIRNESS_REPLANS:
                break

            # Boost the shortlist first (places the recommender already found relevant); the region only if needed.
            shortlist = [places[p.id] for p in outcome.stored.candidates if p.id in places]
            more = fairness_boosts(satisfaction, shortlist, threshold=1, members=members, exclude=avoid)

            if not more:
                region = [p for p in places.values() if p["poi_id"] not in avoid]
                more = dict(list(fairness_boosts(satisfaction, region, threshold=1, members=members,
                                                 exclude=avoid).items())[:MAX_REGION_BOOSTS])

            if not more or all(boosts.get(k, 0) >= v for k, v in more.items()):
                break

            for k, v in more.items():
                boosts[k] = max(boosts.get(k, 0.0), v)

        _, outcome, info = best
        stored = outcome.stored

        with span("store.save", input={"source": "plan", "trip_code": code}) as s:
            names = ", ".join(m["display_name"] for m in members)
            s.output = {"version": self.planner.repository.save(
                stored, source="plan", summary=f"Group plan for {names} ({len(stored.itinerary.daily_routes)} day(s))")}

        self.store.set_head(code, stored.itinerary_id)
        block = self.group_block(stored, members, merged={k: v for k, v in merged.items() if k != "warnings"},
                                 warnings=merged["warnings"])
        block["fairness"] = info
        return outcome, block
