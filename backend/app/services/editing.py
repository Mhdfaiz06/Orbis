"""Itinerary editing, versions and replacement suggestions (V1_API_AND_DATA.md sections 2.1-2.3).

Wires the real modules together: scheduling.edit_ops.apply_edit for the ops, recommender.suggest for
replacement suggestions (feasibility = edit_ops.try_insert_in_day, conditions = conditions.evaluate_stop),
the stored whole-shortlist matrix (Router.extend_matrix only for places outside it) and the versioned
ItineraryRepository. Nothing is stored unless the edit is feasible and commit is true.
"""

from __future__ import annotations

import logging
from copy import deepcopy
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from typing import Optional

from recommender.suggest import (
    SUGGEST_LIMIT,
    SUGGEST_MAX_LIMIT,
    Slot,
    SuggestContext,
    suggest_replacements,
    validate_suggestions,
)

from ..conditions.data import load_calendar, load_defaults, poi_meta
from ..conditions.evaluate import evaluate_stop
from ..conditions.models import Forecast
from ..observability import span, stage_hook, trace
from ..scheduling import calculate_route_score
from ..scheduling.edit_ops import EditContext, EditOutcome, apply_edit, day_request, diff_changes, try_insert_in_day, violation
from ..scheduling.models import Itinerary, Route, VisitStatus, WeatherCondition, day_start_at
from ..scheduling.phase1.insertion import rebuild_route, update_route_totals
from ..scheduling.timeline import retime_day
from .clock_rule import check_start_date, next_slot
from .itinerary_store import StoredItinerary, VersionConflict
from .pipeline import to_scheduler_poi
from .routing import START_ID, Point

logger = logging.getLogger(__name__)

PLATFORM_OPS = ("set_note", "shift_dates", "set_start", "replan_from_here")
HERE_ID = "__here__"  # the traveller's position in "replan from here" (a matrix row, not a stop)
RAIN_CONDITIONS = {WeatherCondition.RAIN, WeatherCondition.HEAVY_RAIN, WeatherCondition.STORM}
REASON_TEXT = {
    "not_interested": "not interested",
    "too_far": "too far",
    "too_expensive": "too expensive",
    "been_there": "been there",
    "too_crowded": "too crowded",
    "other": "other",
}


class EditRequestError(ValueError):
    """The request is malformed for its op (HTTP 422)."""


class NothingToUndo(ValueError):
    """Undo at the first version of an itinerary (HTTP 422)."""


@dataclass
class EditResult:
    status: str
    stored: StoredItinerary
    head_version: int
    changes: list[dict] = field(default_factory=list)
    delta: dict = field(default_factory=dict)
    violations: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    suggestions: list[dict] = field(default_factory=list)
    trace_id: str = ""


@dataclass
class VersionResult:
    stored: StoredItinerary
    trace_id: str


def _hook(name: str):
    return stage_hook(name)


def _totals(itinerary: Itinerary) -> dict:
    routes = itinerary.daily_routes.values()

    return {
        "travel_minutes": sum(r.total_travel_time_minutes for r in routes),
        "travel_km": sum(r.total_distance_km for r in routes),
        "cost": sum(r.total_cost for r in routes),
        "score": sum(r.score for r in routes),
        "visits": sum(len(r.visits) for r in routes),
    }


def _delta(before: Itinerary, after: Itinerary) -> dict:
    old, new = _totals(before), _totals(after)

    return {
        "travel_minutes": new["travel_minutes"] - old["travel_minutes"],
        "travel_km": round(new["travel_km"] - old["travel_km"], 2),
        "cost": round(new["cost"] - old["cost"], 2),
        "score": round(new["score"] - old["score"], 4),
        "visits": new["visits"] - old["visits"],
    }


def _recalculate(itinerary: Itinerary) -> None:
    for route in itinerary.daily_routes.values():
        route.score = calculate_route_score(route)

    routes = itinerary.daily_routes.values()
    itinerary.total_cost = sum(r.total_cost for r in routes)
    itinerary.total_distance_km = sum(r.total_distance_km for r in routes)
    itinerary.total_travel_time_minutes = sum(r.total_travel_time_minutes for r in routes)
    itinerary.score = sum(r.score for r in routes)


def _infeasible(itinerary: Itinerary, violations: list[dict]) -> EditOutcome:
    return EditOutcome(itinerary, [], _delta(itinerary, itinerary), violations, [], False)


def _visit_name(itinerary: Itinerary, poi_id: Optional[str]) -> str:
    for route in itinerary.daily_routes.values():
        for visit in route.visits:
            if visit.poi.id == poi_id:
                return visit.poi.name

    return poi_id or "a stop"


def summary_for(op: dict, before: Itinerary, after: Itinerary, pool_names: dict[str, str]) -> str:
    """One history line per edit, e.g. 'Removed Mattupetty Dam (not interested)'."""

    name = op.get("op")
    poi_id = op.get("poi_id")
    place = _visit_name(before, poi_id) if poi_id else ""
    place = pool_names.get(poi_id, place) if place == poi_id else place

    if name == "remove_stop":
        reason = REASON_TEXT.get(op.get("reason") or "")
        return f"Removed {place}" + (f" ({reason})" if reason else "")

    if name == "insert_stop":
        return f"Added {_visit_name(after, poi_id)} to day {op.get('day')}"

    if name == "move_stop":
        return f"Moved {place} to day {op.get('to_day')}"

    if name == "set_duration":
        return f"Changed the stay at {place} to {op.get('minutes')} min"

    if name == "set_lock":
        return f"{'Locked' if op.get('locked') else 'Unlocked'} {place}"

    if name == "set_note":
        return f"Note on {place}" if op.get("note") else f"Removed the note on {place}"

    if name == "mark_status":
        return f"Marked {place} {op.get('status')}"

    if name == "swap_days":
        return f"Swapped days {op.get('day')} and {op.get('other_day')}"

    if name == "shift_dates":
        return f"Moved the trip to start on {op.get('start_date')}"

    if name == "set_pace":
        return f"Set day {op.get('day')} to {op.get('stops_per_day')} stops"

    if name == "set_start":
        start = op.get("start") or {}
        return f"Changed the start point to {start.get('name') or 'a new place'}"

    if name == "replan_from_here":
        return f"Replanned the rest of day {op.get('day')} from here"

    labels = {"reorder_day": "Reordered", "optimise_day": "Optimised", "regenerate_day": "Regenerated"}
    return f"{labels.get(name, name)} day {op.get('day')}"


class EditService:
    def __init__(self, planner) -> None:
        self.planner = planner
        self._defaults: Optional[dict] = None
        self._calendar = None

    @property
    def repository(self):
        return self.planner.repository

    # data

    def _poi_data(self, region: str) -> dict[str, dict]:
        return {p["poi_id"]: p for p in self.planner._load_pois(region)}

    def _condition_data(self):
        if self._defaults is None:
            self._defaults = load_defaults()
            self._calendar = load_calendar(self._defaults)

        return self._defaults, self._calendar

    def _pool(self, stored: StoredItinerary) -> dict:
        pool = {p.id: p for p in stored.candidates}
        pool.update({p.id: p for p in stored.pois if p.id not in pool})

        for route in stored.itinerary.daily_routes.values():
            for visit in route.visits:
                pool.setdefault(visit.poi.id, visit.poi)

        return pool

    def _context(self, stored: StoredItinerary) -> EditContext:
        return EditContext(
            itinerary=stored.itinerary,
            pois=self._pool(stored),
            request=stored.itinerary.trip_request,
            travel_matrix=stored.travel_matrix,
            seed=self.planner.settings.random_seed,
            stage_hook=_hook,
        )

    def _known_points(self, stored: StoredItinerary) -> list[Point]:
        if stored.points:
            return list(stored.points)

        # Itineraries stored before P2 have no point list: rebuild it from the POIs and the start.
        points = [stored.start] if stored.start else []
        points += [Point(p.id, p.location.latitude, p.location.longitude) for p in self._pool(stored).values()]
        return points

    def _extend(self, stored: StoredItinerary, poi_dicts: list[dict]) -> list[str]:
        """Add verified region places outside the stored matrix: one routing call for all of them."""

        pool = self._pool(stored)
        missing = [p for p in poi_dicts if p["poi_id"] not in pool or (START_ID, p["poi_id"]) not in stored.travel_matrix]

        if not missing:
            return []

        from .planner import shortlist_recommendation

        known = self._known_points(stored)
        known_ids = {p.id for p in known}
        new_points = [Point(p["poi_id"], p["latitude"], p["longitude"]) for p in missing if p["poi_id"] not in known_ids]

        with span("routing.matrix", component="routing", input={"extend": len(new_points), "known": len(known)}) as s:
            result = self.planner.router.extend_matrix(
                stored.travel_matrix, new_points, known=known,
                travel_mode=stored.itinerary.trip_request.travel_mode,
            )
            s.output = {"pairs": len(result.matrix), "requests": result.requests}
            s.meta["routing_source"] = result.source

            if result.warning:
                s.meta["warning"] = result.warning

        stored.travel_matrix = result.matrix
        stored.points = known + new_points

        trip_req = stored.itinerary.trip_request
        for poi in missing:
            if poi["poi_id"] not in pool:
                stored.candidates.append(
                    to_scheduler_poi(
                        poi,
                        shortlist_recommendation(poi, stored.trip_budget),
                        start_date=trip_req.start_date,
                        number_of_days=trip_req.number_of_days,
                    )
                )

        return [result.warning] if result.warning else []

    # derived state

    def _derive(self, stored: StoredItinerary, itinerary: Itinerary, warnings: list[str],
                all_days: bool = False) -> StoredItinerary:
        """The next StoredItinerary: new itinerary, route geometry for changed days, fresh checks."""

        from .planner import check_itinerary

        new = replace(
            stored,
            itinerary=itinerary,
            notes=dict(stored.notes),
            session_prefs=deepcopy(stored.session_prefs),
            rejected=set(stored.rejected),
            candidates=list(stored.candidates),
            points=list(stored.points),
            preferences=deepcopy(stored.preferences),
        )
        before = stored.itinerary.daily_routes
        changed = {
            day for day, route in itinerary.daily_routes.items()
            if all_days or day not in before or before[day].poi_ids() != route.poi_ids()
        }
        day_routes = {d: r for d, r in stored.day_routes.items() if d in itinerary.daily_routes}

        if new.start is not None and changed:
            day_routes.update(self.planner._day_routes(
                itinerary, new.start, new.travel_matrix, new.routing.get("source", "haversine"), changed
            ))

        present = {v.poi.id for r in itinerary.daily_routes.values() for v in r.visits}
        mandatory = {p.id for p in self._pool(new).values() if p.is_mandatory and p.id in present}
        poi_rows = list(self._poi_data(new.region).values())
        new.violations = check_itinerary(itinerary, poi_rows, new.trip_budget, mandatory)
        new.warnings = list(warnings)
        new.day_routes = day_routes
        return new

    # platform-level ops (not scheduler ops)

    def _set_note(self, stored: StoredItinerary, op: dict) -> tuple[EditOutcome, dict]:
        itinerary = stored.itinerary
        day, poi_id = op.get("day"), op.get("poi_id")
        route = itinerary.daily_routes.get(day)

        if route is None or not route.contains(poi_id):
            return _infeasible(itinerary, [violation("unknown_poi", day, poi_id, f"{poi_id} is not on day {day}.", fixes=[])]), {}

        note = (op.get("note") or "").strip()
        visit = next(v for v in route.visits if v.poi.id == poi_id)
        change = {"action": "noted", "day": day, "poi_id": poi_id, "name": visit.poi.name,
                  "from": None, "to": None, "detail": note}
        outcome = EditOutcome(deepcopy(itinerary), [change], _delta(itinerary, itinerary), [], [], True)
        return outcome, {"note": (poi_id, note or None)}

    def _retime_all(self, itinerary: Itinerary, request, matrix) -> Optional[list[dict]]:
        for day, route in sorted(itinerary.daily_routes.items()):
            rebuilt, failure = retime_day(route.visits, day_request(request, day), matrix)

            if rebuilt is None:
                return [violation(failure["code"], day, failure.get("poi_id"), failure["message"], failure.get("minutes_over"))]

            itinerary.daily_routes[day] = rebuilt

        _recalculate(itinerary)
        return None

    def _shift_dates(self, stored: StoredItinerary, op: dict) -> tuple[EditOutcome, dict]:
        original = stored.itinerary

        try:
            new_start = date.fromisoformat(op.get("start_date") or "")
        except ValueError as e:
            raise EditRequestError("shift_dates needs start_date as YYYY-MM-DD.") from e

        check_start_date(new_start, self.planner.clock())  # hard rule 0: no trip in the past
        shift = timedelta(days=(new_start - original.trip_request.start_date).days)
        working = deepcopy(original)
        working.trip_request = replace(working.trip_request, start_date=new_start)

        for route in working.daily_routes.values():
            for visit in route.visits:
                visit.arrival_time += shift
                visit.departure_time += shift

        failed = self._retime_all(working, working.trip_request, stored.travel_matrix)

        if failed:
            return _infeasible(original, failed), {}

        changes = [c for c in diff_changes(original, working) if not (c["action"] == "retimed" and c["from"] == c["to"])]
        warnings = [f"Trip now starts on {new_start.isoformat()}."]
        return EditOutcome(working, changes, _delta(original, working), [], warnings, True), {"start_date": new_start}

    def _set_start(self, stored: StoredItinerary, op: dict) -> tuple[EditOutcome, dict]:
        start = op.get("start") or {}

        try:
            origin = Point(START_ID, float(start["lat"]), float(start["lon"]))
        except (KeyError, TypeError, ValueError) as e:
            raise EditRequestError("set_start needs start with lat and lon.") from e

        known = [p for p in self._known_points(stored) if p.id != START_ID]
        base = {k: v for k, v in stored.travel_matrix.items() if START_ID not in k}

        with span("routing.matrix", component="routing", input={"extend": 1, "known": len(known), "start": True}) as s:
            result = self.planner.router.extend_matrix(base, [origin], known=known,
                                                       travel_mode=stored.itinerary.trip_request.travel_mode)
            s.output = {"pairs": len(result.matrix), "requests": result.requests}
            s.meta["routing_source"] = result.source

        working = deepcopy(stored.itinerary)
        failed = self._retime_all(working, working.trip_request, result.matrix)

        if failed:
            return _infeasible(stored.itinerary, failed), {}

        warnings = [result.warning] if result.warning else []
        outcome = EditOutcome(working, diff_changes(stored.itinerary, working), _delta(stored.itinerary, working), [], warnings, True)
        return outcome, {"start": origin, "matrix": result.matrix, "points": [origin] + known}

    def _replan_from_here(self, stored: StoredItinerary, op: dict) -> tuple[EditOutcome, dict]:
        """Rebuild the rest of today from now (hard rule 0) and the traveller's position: completed and skipped stops
        stay as they were (done), the remaining stops keep their order and are re-timed from now; the ones that no
        longer fit are dropped, last first, with a note."""

        original = stored.itinerary
        trip = original.trip_request
        now = self.planner.clock()
        day = op.get("day") or (now.date() - trip.start_date).days + 1

        if day not in original.daily_routes or trip.start_date + timedelta(days=day - 1) != now.date():
            raise EditRequestError("Replan from here works on today's day of the trip only.")

        route = original.daily_routes[day]
        done = [v for v in route.visits if v.status in (VisitStatus.COMPLETED, VisitStatus.SKIPPED)]
        remaining = [v for v in route.visits if v not in done]
        matrix = {k: v for k, v in stored.travel_matrix.items() if HERE_ID not in k}
        warnings: list[str] = []
        origin_id = done[-1].poi.id if done else trip.start_location_id

        here = op.get("start") or {}
        if here.get("lat") is not None and here.get("lon") is not None:
            point = Point(HERE_ID, float(here["lat"]), float(here["lon"]))
            known = [p for p in self._known_points(stored) if p.id != HERE_ID]
            with span("routing.matrix", component="routing", input={"extend": 1, "known": len(known), "here": True}) as s:
                result = self.planner.router.extend_matrix(matrix, [point], known=known, travel_mode=trip.travel_mode)
                s.output = {"pairs": len(result.matrix), "requests": result.requests}
                s.meta["routing_source"] = result.source
            matrix = result.matrix
            origin_id = HERE_ID
            if result.warning:
                warnings.append(result.warning)

        floor = next_slot(now)
        request = replace(day_request(trip, day), not_before=floor, start_location_id=origin_id)
        if done:
            floor = max(floor, done[-1].departure_time)
            request = replace(request, not_before=floor)

        retimed: list = []
        while remaining:
            rebuilt = rebuild_route(remaining, request, matrix)
            if rebuilt is not None:
                retimed = rebuilt.visits
                break
            dropped = remaining.pop()
            warnings.append(f"{dropped.poi.name} no longer fits today and was dropped.")

        working = deepcopy(original)
        new_route = Route(visits=deepcopy(done) + retimed)
        update_route_totals(new_route, trip.group_size)
        new_route.score = calculate_route_score(new_route)
        working.daily_routes[day] = new_route
        _recalculate(working)
        warnings.insert(0, f"Rebuilt the rest of day {day} from {floor.strftime('%H:%M')}.")
        op["day"] = day
        outcome = EditOutcome(working, diff_changes(original, working), _delta(original, working), [], warnings, True)
        return outcome, {"matrix": matrix}

    # edit

    def edit(self, itinerary_id: str, op: dict, base_version: int, commit: bool = True) -> EditResult:
        name = op.get("op")

        with trace() as trace_id:
            with span("edit.request", component="editing",
                      input={"itinerary_id": itinerary_id, "base_version": base_version, "commit": commit, **op}) as s:
                stored = self.repository.get(itinerary_id)

                if base_version != stored.version:
                    raise VersionConflict(itinerary_id, base_version, stored.version)

                s.output = {"head_version": stored.version}

            head = stored.version
            assets_before = (len(stored.travel_matrix), len(stored.candidates))
            extra_warnings: list[str] = []
            platform: dict = {}

            if name == "set_note":
                outcome, platform = self._set_note(stored, op)
            elif name == "shift_dates":
                outcome, platform = self._shift_dates(stored, op)
            elif name == "set_start":
                outcome, platform = self._set_start(stored, op)
            elif name == "replan_from_here":
                outcome, platform = self._replan_from_here(stored, op)
            else:
                if name == "insert_stop" and op.get("poi_id"):
                    row = self._poi_data(stored.region).get(op["poi_id"])

                    if row is not None:
                        extra_warnings = self._extend(stored, [row])

                outcome = apply_edit(self._context(stored), op)

            if not outcome.feasible:
                return EditResult("infeasible", stored, head, [], outcome.delta, outcome.violations,
                                  outcome.warnings, [], trace_id)

            new = self._derive(stored, outcome.itinerary, outcome.warnings + extra_warnings,
                               all_days=name in ("set_start", "shift_dates"))
            self._apply_platform(new, platform)

            suggestions: list[dict] = []

            if name == "remove_stop":
                suggestions = self._suggest_after_remove(stored, new, op)

            pool_names = {p.id: p.name for p in self._pool(stored).values()}
            summary = summary_for(op, stored.itinerary, outcome.itinerary, pool_names)

            if commit:
                with span("store.save", input={"source": "user_edit", "summary": summary}) as s:
                    s.output = {"version": self.repository.save(new, source="user_edit", summary=summary)}

                status = "applied"
            else:
                new.parent_version, new.version = head, head + 1
                new.itinerary.version, new.source, new.summary = head + 1, "user_edit", summary
                status = "preview"

                if (len(new.travel_matrix), len(new.candidates)) != assets_before:
                    self.repository.save_assets(new)

        return EditResult(status, new, new.version if commit else head, outcome.changes, outcome.delta, [],
                          new.warnings, suggestions, trace_id)

    @staticmethod
    def _apply_platform(new: StoredItinerary, platform: dict) -> None:
        if "note" in platform:
            poi_id, note = platform["note"]

            if note:
                new.notes[poi_id] = note
            else:
                new.notes.pop(poi_id, None)

        if "start_date" in platform:
            new.preferences["start_date"] = platform["start_date"].isoformat()

        if "start" in platform:
            new.start = platform["start"]
            new.travel_matrix = platform["matrix"]
            new.points = platform["points"]
        elif "matrix" in platform:
            new.travel_matrix = platform["matrix"]

    # suggestions

    def _slot(self, itinerary: Itinerary, day: int, index: int) -> Slot:
        route = itinerary.daily_routes[day]

        if not 0 <= index <= len(route.visits):
            raise EditRequestError(f"Index {index} is not a position on day {day} (0..{len(route.visits)}).")

        request = day_request(itinerary.trip_request, day)
        prev = route.visits[index - 1] if index > 0 else None
        nxt = route.visits[index] if index < len(route.visits) else None
        earliest = prev.departure_time if prev else day_start_at(request)
        latest = nxt.arrival_time if nxt else datetime.combine(request.start_date, request.daily_end_time)
        return Slot(day, index, earliest, latest, prev.poi.id if prev else None, nxt.poi.id if nxt else None)

    def _suggest(self, stored: StoredItinerary, day: int, index: int, reason: Optional[str], limit: int,
                 removed: Optional[dict]) -> list[dict]:
        """Run the P3 engine on `stored` (its session_prefs and rejected are updated in place)."""

        itinerary = stored.itinerary

        if day not in itinerary.daily_routes:
            raise EditRequestError(f"Day {day} is not part of this trip.")

        rows = self._poi_data(stored.region)
        defaults, calendar = self._condition_data()
        ctx = self._context(stored)
        slot = self._slot(itinerary, day, index)
        day_date = itinerary.trip_request.start_date + timedelta(days=day - 1)
        rain = [
            (datetime.combine(day_date, a), datetime.combine(day_date, b))
            for a, b, condition in itinerary.trip_request.weather_windows if condition in RAIN_CONDITIONS
        ]
        extended = {"done": False}

        def feasibility(slot: Slot, poi: dict) -> Optional[dict]:
            if poi["poi_id"] not in ctx.pois or (START_ID, poi["poi_id"]) not in ctx.travel_matrix:
                if extended["done"]:
                    return None

                # One routing call for every region place outside the stored matrix (only when widening).
                outside = [p for p in rows.values() if p["poi_id"] not in ctx.pois or (START_ID, p["poi_id"]) not in ctx.travel_matrix]
                self._extend(stored, outside)
                extended["done"] = True
                ctx.pois = self._pool(stored)
                ctx.travel_matrix = stored.travel_matrix

            result = try_insert_in_day(ctx, slot.day, ctx.pois[poi["poi_id"]])

            if result is None:
                return None

            return {"arrival": result.arrival, "departure": result.departure, "extra_minutes": result.extra_minutes,
                    "extra_km": result.extra_km, "extra_cost": result.extra_cost, "index": result.index}

        def conditions(poi: dict, start: datetime, end: datetime):
            return evaluate_stop(poi_meta(poi, defaults), start, end, Forecast(), calendar)

        selection = stored.selection or {}
        suggest_ctx = SuggestContext(
            candidates=list(rows.values()),
            ranking=dict(selection.get("ranking", {})),
            preferences=stored.preferences,
            in_itinerary={v.poi.id for r in itinerary.daily_routes.values() for v in r.visits},
            rejected=stored.rejected,
            session_prefs=stored.session_prefs,
            feasibility=feasibility,
            conditions=conditions,
            shortlist_ids=set(selection.get("shortlist_ids", [])) | set(selection.get("reserve_ids", [])) if selection else None,
            shortlist_relevance=dict(selection.get("relevance", {})),
            removed=removed,
            rain_windows=rain,
        )

        with span("edit.suggest", component="editing",
                  input={"day": day, "index": index, "reason": reason, "limit": limit}) as s:
            suggestions = suggest_replacements(suggest_ctx, slot, reason, max(1, min(limit, SUGGEST_MAX_LIMIT)))
            validate_suggestions(suggestions)
            s.output = {"suggestions": [x["poi_id"] for x in suggestions], "sources": [x["source"] for x in suggestions]}

        return suggestions

    def _suggest_after_remove(self, before: StoredItinerary, after: StoredItinerary, op: dict) -> list[dict]:
        day, poi_id = op["day"], op["poi_id"]
        index = before.itinerary.daily_routes[day].poi_ids().index(poi_id)
        index = min(index, len(after.itinerary.daily_routes[day].visits))
        rows = self._poi_data(after.region)
        removed = rows.get(poi_id)
        limit = op.get("suggest") if op.get("suggest") is not None else SUGGEST_LIMIT
        return self._suggest(after, day, index, op.get("reason"), limit, removed)

    def suggestions(self, itinerary_id: str, day: int, index: int, limit: int = SUGGEST_LIMIT,
                    reason: Optional[str] = None) -> tuple[list[dict], int, str]:
        """'Add something here': same engine, nothing removed; a reason applies to this call only."""

        with trace() as trace_id:
            stored = self.repository.get(itinerary_id)
            matrix_size, candidates = len(stored.travel_matrix), len(stored.candidates)
            suggestions = self._suggest(stored, day, index, reason, limit, None)

            if len(stored.travel_matrix) != matrix_size or len(stored.candidates) != candidates:
                self.repository.save_assets(stored)

        return suggestions, stored.version, trace_id

    # versions

    def restore(self, itinerary_id: str, version: int, base_version: int, *, source: str = "restore",
                restored_from: Optional[int] = None) -> VersionResult:
        with trace() as trace_id:
            with span("edit.request", component="editing",
                      input={"itinerary_id": itinerary_id, "op": source, "version": version, "base_version": base_version}):
                head = self.repository.get(itinerary_id)

                if base_version != head.version:
                    raise VersionConflict(itinerary_id, base_version, head.version)

                target = self.repository.get(itinerary_id, version)

            target.version = head.version
            target.session_prefs = head.session_prefs
            target.rejected = head.rejected
            target.restored_from = restored_from
            summary = (f"Undo: back to version {version}" if source == "undo" else f"Restored version {version}")

            with span("store.save", input={"source": source, "summary": summary}) as s:
                s.output = {"version": self.repository.save(target, source=source, summary=summary)}

        return VersionResult(target, trace_id)

    def undo(self, itinerary_id: str, base_version: int) -> VersionResult:
        head = self.repository.get(itinerary_id)

        if base_version != head.version:
            raise VersionConflict(itinerary_id, base_version, head.version)

        effective = head.restored_from if head.source == "undo" and head.restored_from else head.version
        target = self.repository.get(itinerary_id, effective).parent_version

        if target is None:
            raise NothingToUndo("Nothing to undo: this is the first version of the itinerary.")

        return self.restore(itinerary_id, target, base_version, source="undo", restored_from=target)
