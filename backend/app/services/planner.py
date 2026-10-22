"""
Planner: fetch POIs -> recommend -> adapt -> schedule -> validate, and replan.

Each stage is wrapped in a trace span using the stage names from
docs/MONITORING.md. All places, coordinates, times and costs in the
output come from the POI data and the deterministic scheduler.
"""

from __future__ import annotations

import logging
from copy import deepcopy
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Optional

from recommender.models import RecommendResponse, UserPreferences
from recommender.service import get_mode, select

from ..config import Settings
from ..observability import new_id, span, stage_hook, trace
from ..scheduling import (
    Disruption,
    Itinerary,
    Route,
    Visit,
    VisitStatus,
    WeatherCondition,
    build_travel_matrix,
    calculate_route_score,
    get_travel_info,
    replan_trip,
    schedule_trip,
    validate_itinerary,
)
from ..scheduling.constraints import after_lunch
from ..scheduling.phase1.insertion import rebuild_route, update_route_totals
from ..scheduling.phase2.alns import ALNSConfig
from ..scheduling.phase2.destroy import DestroyConfig
from .itinerary_store import ItineraryRepository, StoredItinerary
from .pipeline import (
    parse_hhmm,
    parse_weather,
    reserve_recommendation,
    to_scheduler_poi,
    to_scheduler_pois,
    to_trip_request,
)
from .poi_repository import load_region_pois
from .routing import START_ID, DayRoute, Point, Router, get_router

logger = logging.getLogger(__name__)


class RecommendationRejected(ValueError):
    """The recommender reply failed validation against the input POIs."""


class GroundingError(RuntimeError):
    """An itinerary referenced a place that is not in the POI data (must never happen)."""


class ReplanError(ValueError):
    """The replan request does not fit the stored itinerary."""


@dataclass
class PlanOutcome:
    trace_id: str
    stored: StoredItinerary
    recommendations: RecommendResponse
    recommender_mode: str
    candidates: int
    shortlisted: int
    rain_reserve: list[str]
    cache_hit: bool
    feasible: bool
    violations: list[str]
    warnings: list[str]


@dataclass
class Change:
    action: str
    day: int
    poi_id: str
    name: str
    from_: Optional[str]
    to: Optional[str]


@dataclass
class ReplanOutcome:
    trace_id: str
    status: str
    stored: StoredItinerary
    affected_poi_ids: list[str]
    changes: list[Change]
    message: str
    feasible: bool
    violations: list[str]
    warnings: list[str]


def _hhmm(value: datetime) -> str:
    return value.strftime("%H:%M")


def _recalculate_totals(itinerary: Itinerary) -> None:
    routes = itinerary.daily_routes.values()
    itinerary.total_cost = sum(r.total_cost for r in routes)
    itinerary.total_distance_km = sum(r.total_distance_km for r in routes)
    itinerary.total_travel_time_minutes = sum(r.total_travel_time_minutes for r in routes)
    itinerary.score = sum(r.score for r in routes)


def day_breaks(request) -> list[dict]:
    """The day's fixed breaks as API dicts (same for every day)."""

    if request.lunch_start is None or request.lunch_minutes <= 0:
        return []

    start = datetime.combine(request.start_date, request.lunch_start)
    return [{"type": "lunch", "start": _hhmm(start), "end": _hhmm(start + timedelta(minutes=request.lunch_minutes))}]


def with_lunch(request, lunch_start: str, lunch_minutes: int):
    """Add the lunch break if it starts inside the day; clip it at the day's end."""

    begin = parse_hhmm(lunch_start)

    if lunch_minutes <= 0 or not (request.daily_start_time <= begin < request.daily_end_time):
        return request

    day = request.start_date
    room = int((datetime.combine(day, request.daily_end_time) - datetime.combine(day, begin)).total_seconds() // 60)
    return replace(request, lunch_start=begin, lunch_minutes=min(lunch_minutes, room))


def check_itinerary(
    itinerary: Itinerary,
    poi_data: list[dict],
    trip_budget: float,
    mandatory_ids: set[str],
) -> list[str]:
    """
    Independent post-checks on the final itinerary.

    Raises GroundingError if any visit is not in the POI data; returns
    a list of violations for opening hours, day bounds, budget,
    duplicates and missing mandatory POIs.
    """

    lookup = {poi["poi_id"]: poi for poi in poi_data}
    request = itinerary.trip_request
    violations: list[str] = []
    seen: set[str] = set()

    for day, route in sorted(itinerary.daily_routes.items()):
        day_date = request.start_date + timedelta(days=day - 1)

        for visit in route.visits:
            poi = visit.poi
            source = lookup.get(poi.id)

            if source is None or source["name"] != poi.name:
                raise GroundingError(f"Visit '{poi.id}' ({poi.name}) is not in the POI data.")

            if (poi.location.latitude, poi.location.longitude) != (source["latitude"], source["longitude"]):
                raise GroundingError(f"Coordinates of '{poi.id}' differ from the POI data.")

            if poi.id in seen:
                violations.append(f"Day {day}: {poi.name} is scheduled more than once.")

            seen.add(poi.id)

            if visit.arrival_time.date() != day_date:
                violations.append(f"Day {day}: {poi.name} is dated {visit.arrival_time.date()}.")

            if not poi.is_open_on(day_date):
                violations.append(f"Day {day}: {poi.name} is closed on {day_date:%A}.")

            if poi.opening_windows and not any(
                w.start <= visit.arrival_time.time() and visit.departure_time.time() <= w.end
                for w in poi.opening_windows
            ):
                violations.append(
                    f"Day {day}: {poi.name} {_hhmm(visit.arrival_time)}-"
                    f"{_hhmm(visit.departure_time)} is outside its opening hours."
                )

            for brk in day_breaks(request):
                begin, end = parse_hhmm(brk["start"]), parse_hhmm(brk["end"])

                if visit.arrival_time.time() < end and visit.departure_time.time() > begin:
                    violations.append(
                        f"Day {day}: {poi.name} {_hhmm(visit.arrival_time)}-{_hhmm(visit.departure_time)} "
                        f"overlaps the lunch break {brk['start']}-{brk['end']}."
                    )

            if visit.arrival_time.time() < request.daily_start_time or (
                visit.departure_time.time() > request.daily_end_time
            ):
                violations.append(f"Day {day}: {poi.name} is outside the daily time window.")

    total_cost = sum(r.total_cost for r in itinerary.daily_routes.values())

    if total_cost > trip_budget:
        violations.append(f"Total entry cost {total_cost:g} exceeds the budget {trip_budget:g}.")

    for missing in sorted(mandatory_ids - seen):
        violations.append(f"Must-visit {lookup[missing]['name']} could not be scheduled.")

    return violations


def compute_changes(day: int, before: Route, after: Route) -> list[Change]:
    old = {v.poi.id: v for v in before.visits}
    new = {v.poi.id: v for v in after.visits}
    changes: list[Change] = []

    for poi_id, visit in old.items():
        if poi_id not in new:
            changes.append(Change("removed", day, poi_id, visit.poi.name, _hhmm(visit.arrival_time), None))

    for poi_id, visit in new.items():
        if poi_id not in old:
            changes.append(Change("added", day, poi_id, visit.poi.name, None, _hhmm(visit.arrival_time)))
        elif visit.arrival_time != old[poi_id].arrival_time:
            changes.append(
                Change(
                    "moved",
                    day,
                    poi_id,
                    visit.poi.name,
                    _hhmm(old[poi_id].arrival_time),
                    _hhmm(visit.arrival_time),
                )
            )

    return changes


def _overlaps(visit: Visit, start: datetime, end: datetime) -> bool:
    return visit.arrival_time < end and visit.departure_time > start


class PlannerService:
    def __init__(self, settings: Settings, repository: ItineraryRepository, router: Optional[Router] = None) -> None:
        self.settings = settings
        self.repository = repository
        self.router = router or get_router(settings.routing_mode)

    def _day_routes(self, itinerary: Itinerary, start: Point, matrix, source: str, days=None) -> dict[int, DayRoute]:
        """Geometry + legs per day; legs read from the same matrix the scheduler used."""

        routes = {}

        for day, route in sorted(itinerary.daily_routes.items()):
            if days is not None and day not in days:
                continue

            stops = [start] + [
                Point(v.poi.id, v.poi.location.latitude, v.poi.location.longitude) for v in route.visits
            ]

            with span("routing.route", component="routing", input={"day": day, "stops": len(stops)}) as s:
                routes[day] = self.router.day_route(stops, matrix, source)
                s.output = {"legs": len(routes[day].legs), "source": routes[day].source}
                s.meta["routing_source"] = routes[day].source

        return routes

    def _alns_config(self) -> ALNSConfig:
        return ALNSConfig(
            max_iterations=self.settings.alns_iterations,
            random_seed=self.settings.random_seed,
        )

    def _load_pois(self, region: str) -> list[dict]:
        return load_region_pois(region, self.settings.data_dir, self.settings.poi_data_file)

    # --------------------------------------------------------
    # PLAN
    # --------------------------------------------------------

    def plan(
        self,
        preferences: UserPreferences,
        region: str,
        start: Optional[tuple[float, float]] = None,
        include_lunch: bool = True,
    ) -> PlanOutcome:
        mode = get_mode(self.settings.recommender_mode)
        user = preferences.model_dump()

        with trace() as trace_id:
            with span("request.received", input={"region": region, "preferences": user}) as s:
                s.output = {"recommender_mode": mode}

            with span("fetch.pois", component="data", input={"region": region}) as s:
                poi_data = self._load_pois(region)
                s.output = {
                    "count": len(poi_data),
                    "with_overrides": sum(1 for p in poi_data if "override_source" in p),
                }

            # Spans recommend.shortlist, recommend.llm (per attempt), recommend.validate.
            def recommender_span(name, input):
                return span(name, component="recommender", input=input)

            try:
                selection = select(
                    user,
                    poi_data,
                    mode,
                    fallback=self.settings.recommender_fallback,
                    stage_hook=recommender_span,
                    use_cache=self.settings.recommender_cache,
                )
            except ValueError as e:
                # A canned ranking that fails validation; live failures raise
                # RecommenderUnavailable (a RuntimeError, HTTP 502).
                raise RecommendationRejected(str(e)) from e

            recommendations = selection.response

            if not recommendations.recommended_places:
                raise RecommendationRejected("The recommender found no POIs matching the preferences.")

            plan_warnings: list[str] = []

            if selection.mode == "canned_fallback":
                plan_warnings.append("Live recommender failed; the offline canned ranking was used.")

            with span("adapter") as s:
                pois = to_scheduler_pois(recommendations.recommended_places, poi_data)
                request = to_trip_request(preferences)

                # Indoor reserve the recommender did not return: replan-only candidates.
                lookup = {p["poi_id"]: p for p in poi_data}
                recommended_ids = {p.id for p in pois}
                reserve = [
                    to_scheduler_poi(lookup[poi_id], reserve_recommendation(lookup[poi_id], preferences.budget))
                    for poi_id in selection.shortlist.reserve_ids
                    if poi_id not in recommended_ids
                ]

                needed = selection.visits_needed

                if len(pois) < needed:
                    plan_warnings.append(
                        f"Only {len(pois)} places were recommended for about {needed} visits; days may be short."
                    )

                s.output = {
                    "pois": len(pois),
                    "visits_estimate": needed,
                    "mandatory": [p.id for p in pois if p.is_mandatory],
                    "rain_reserve": selection.shortlist.reserve_ids,
                    "reserve_only": [p.id for p in reserve],
                    "category_capped": selection.capped_ids,
                    "per_day_budget": request.budget,
                }

            # Road travel matrix over recommended + reserve POIs + the day start point.
            origin = Point(START_ID, *(start or self.settings.start_location))
            points = [origin] + [Point(p.id, p.location.latitude, p.location.longitude) for p in pois + reserve]

            with span(
                "routing.matrix",
                component="routing",
                input={"points": len(points), "mode": self.router.mode},
            ) as s:
                routed = self.router.matrix(points, request.travel_mode)
                s.output = {"pairs": len(routed.matrix), "requests": routed.requests}
                s.meta["routing_source"] = routed.source

                if routed.warning:
                    s.meta["warning"] = routed.warning

            if routed.warning:
                plan_warnings.append(routed.warning)

            request = replace(request, start_location_id=START_ID)

            if include_lunch:
                request = with_lunch(request, self.settings.lunch_start, self.settings.lunch_minutes)

            result = schedule_trip(
                pois,
                request,
                travel_matrix=routed.matrix,
                alns_config=self._alns_config(),
                stage_hook=stage_hook,
            )

            day_routes = self._day_routes(result.itinerary, origin, routed.matrix, routed.source)

            for day_route in day_routes.values():
                if day_route.warning and day_route.warning not in plan_warnings:
                    plan_warnings.append(day_route.warning)

            mandatory_ids = {p.id for p in pois if p.is_mandatory}

            with span("validate.itinerary") as s:
                checks = check_itinerary(result.itinerary, poi_data, preferences.budget, mandatory_ids)
                violations = list(result.violations) + checks
                s.output = {"feasible": not violations, "violations": violations}

            stored = StoredItinerary(
                itinerary_id=new_id(),
                region=region,
                preferences=user,
                itinerary=result.itinerary,
                pois=pois + reserve,
                reasons={
                    **{p.id: reserve_recommendation(lookup[p.id], preferences.budget).reason for p in reserve},
                    **{r.poi_id: r.reason for r in recommendations.recommended_places},
                },
                trip_budget=preferences.budget,
                violations=violations,
                warnings=plan_warnings + list(result.warnings),
                travel_matrix=routed.matrix,
                routing={"source": routed.source, "warning": routed.warning},
                day_routes=day_routes,
                start=origin,
                known_cost_ids={p["poi_id"] for p in poi_data if p.get("entry_cost_known")},
            )
            self.repository.save(stored)

            with span("response") as s:
                s.output = {
                    "itinerary_id": stored.itinerary_id,
                    "visits": {
                        str(d): r.poi_ids() for d, r in result.itinerary.daily_routes.items()
                    },
                }

        return PlanOutcome(
            trace_id=trace_id,
            stored=stored,
            recommendations=recommendations,
            recommender_mode=selection.mode,
            candidates=len(poi_data),
            shortlisted=len(selection.shortlist.pois),
            rain_reserve=list(selection.shortlist.reserve_ids),
            cache_hit=selection.cache_hit,
            feasible=not violations,
            violations=violations,
            warnings=stored.warnings,
        )

    # --------------------------------------------------------
    # REPLAN
    # --------------------------------------------------------

    def replan(
        self,
        itinerary_id: str,
        disruption: dict,
        day: int,
        consent: bool,
        completed_poi_ids: list[str],
        locked_poi_ids: list[str],
    ) -> ReplanOutcome:
        """
        Replan one day after a disruption.

        - Visits that are completed, or that end before the disruption
          starts, form a frozen prefix that is never changed.
        - Only affected visits after the prefix are removed; other
          remaining visits are locked during the repair.
        - consent=False returns a proposal and stores nothing.
        """

        with trace() as trace_id:
            with span(
                "request.received",
                input={"itinerary_id": itinerary_id, "day": day, "consent": consent, "disruption": disruption},
            ):
                stored = self.repository.get(itinerary_id)

            original = stored.itinerary
            request = original.trip_request

            if day not in original.daily_routes:
                raise ReplanError(f"Day {day} is not part of itinerary {itinerary_id}.")

            day_date = request.start_date + timedelta(days=day - 1)
            window_start = datetime.combine(day_date, parse_hhmm(disruption["start"]))
            window_end = datetime.combine(day_date, parse_hhmm(disruption["end"]))

            if window_start >= window_end:
                raise ReplanError("Disruption start must be before its end.")

            kind = disruption["type"]
            closed_poi: Optional[str] = disruption.get("poi_id")

            if kind == "closure" and not closed_poi:
                raise ReplanError("A closure disruption needs a poi_id.")

            new_weather: Optional[WeatherCondition] = None

            if kind == "weather":
                new_weather = parse_weather(disruption.get("weather") or "rain")

            route = original.daily_routes[day]
            completed = set(completed_poi_ids)
            locked = set(locked_poi_ids)

            with span("agent.impact", input={"type": kind, "window": [disruption["start"], disruption["end"]]}) as s:
                frozen_until = 0

                for index, visit in enumerate(route.visits):
                    if visit.poi.id in completed or visit.departure_time <= window_start:
                        frozen_until = index + 1

                prefix = route.visits[:frozen_until]
                suffix = route.visits[frozen_until:]

                if kind == "weather":
                    unsuitable = [
                        v
                        for v in suffix
                        if new_weather is not None and not v.poi.is_weather_suitable(new_weather)
                    ]
                    # The repair applies the new weather to the rest of the day
                    # (KNOWN_ISSUES #19): once the rain hits a visit, later unsuitable
                    # visits are affected too; kept, they would make every repair
                    # infeasible and could be re-timed into the rain.
                    hit = any(_overlaps(v, window_start, window_end) for v in unsuitable)
                    affected = [v for v in unsuitable if v.departure_time > window_start] if hit else []
                elif kind == "closure":
                    affected = [v for v in suffix if v.poi.id == closed_poi]
                else:
                    affected = [v for v in suffix if _overlaps(v, window_start, window_end)]

                protected = [
                    v for v in affected if v.poi.is_mandatory or v.locked or v.poi.id in locked
                ]
                affected = [v for v in affected if v not in protected]
                affected_ids = [v.poi.id for v in affected]
                s.output = {
                    "frozen": [v.poi.id for v in prefix],
                    "affected": affected_ids,
                    "protected": [v.poi.id for v in protected],
                }

            warnings = [
                f"{v.poi.name} is mandatory or locked and was kept despite the disruption."
                for v in protected
            ]

            if not affected:
                return ReplanOutcome(
                    trace_id=trace_id,
                    status="unchanged",
                    stored=stored,
                    affected_poi_ids=[],
                    changes=[],
                    message="No planned visit is affected by this disruption.",
                    feasible=True,
                    violations=[],
                    warnings=warnings,
                )

            new_route = self._repair_day(
                stored, day, day_date, prefix, suffix, affected_ids, completed, locked,
                new_weather, closed_poi, disruption, warnings,
            )

            updated = deepcopy(original)
            updated.daily_routes[day] = new_route
            updated.version = original.version + 1
            _recalculate_totals(updated)

            with span("validate.itinerary") as s:
                mandatory_ids = {p.id for p in stored.pois if p.is_mandatory}
                poi_data = self._load_pois(stored.region)
                feasible, violations = validate_itinerary(updated)
                violations = list(violations) + check_itinerary(
                    updated, poi_data, stored.trip_budget, mandatory_ids
                )
                s.output = {"feasible": not violations, "violations": violations}

            changes = compute_changes(day, route, new_route)
            day_routes = dict(stored.day_routes)

            if stored.start is not None:
                day_routes.update(
                    self._day_routes(
                        updated, stored.start, stored.travel_matrix, stored.routing.get("source", "haversine"), {day}
                    )
                )

            new_stored = replace(
                stored, itinerary=updated, violations=violations, warnings=warnings, day_routes=day_routes
            )

            if consent:
                self.repository.save(new_stored)

            status = "applied" if consent else "proposal"

            with span("notify") as s:
                s.output = {"status": status, "changes": len(changes)}

        return ReplanOutcome(
            trace_id=trace_id,
            status=status,
            stored=new_stored,
            affected_poi_ids=affected_ids,
            changes=changes,
            message=(
                f"Replanned day {day} for {kind}: {len(affected_ids)} visit(s) affected."
                + ("" if consent else " Proposal only; send consent=true to apply.")
            ),
            feasible=not violations,
            violations=violations,
            warnings=warnings,
        )

    def _repair_day(
        self,
        stored: StoredItinerary,
        day: int,
        day_date,
        prefix: list[Visit],
        suffix: list[Visit],
        affected_ids: list[str],
        completed: set[str],
        locked: set[str],
        new_weather: Optional[WeatherCondition],
        closed_poi: Optional[str],
        disruption: dict,
        warnings: list[str],
    ) -> Route:
        original = stored.itinerary
        request = original.trip_request

        # Candidates: recommended POIs not used on other days or in the frozen prefix.
        used_elsewhere = {
            v.poi.id
            for d, r in original.daily_routes.items()
            if d != day
            for v in r.visits
        } | {v.poi.id for v in prefix}

        if closed_poi:
            used_elsewhere.add(closed_poi)

        candidates = [p for p in stored.pois if p.id not in used_elsewhere]
        # Same matrix (OSRM or fallback) as the original plan, so replanned
        # travel minutes stay consistent with the stored legs.
        travel_matrix = stored.travel_matrix or build_travel_matrix(stored.pois, travel_mode=request.travel_mode)

        # Schedule only the remainder of the day, starting when the prefix ends.
        suffix_start = prefix[-1].departure_time.time() if prefix else request.daily_start_time
        suffix_request = replace(
            request,
            start_date=day_date,
            number_of_days=1,
            daily_start_time=suffix_start,
            weather_condition=new_weather or request.weather_condition,
            # The remainder departs from the last frozen stop (or the day start point).
            start_location_id=prefix[-1].poi.id if prefix else request.start_location_id,
        )

        suffix_route = Route(visits=deepcopy(suffix))

        for visit in suffix_route.visits:
            # Keep unaffected remaining visits; only affected ones may go.
            visit.locked = visit.poi.id not in affected_ids

        update_route_totals(suffix_route)

        working = Itinerary(trip_request=suffix_request, daily_routes={1: suffix_route})

        result = replan_trip(
            working,
            Disruption(
                reason=f"{disruption['type']} {disruption['start']}-{disruption['end']}",
                affected_poi_ids=affected_ids,
                new_weather=new_weather,
                description=disruption.get("severity"),
            ),
            candidates,
            travel_matrix=travel_matrix,
            day_number=1,
            alns_config=self._alns_config(),
            destroy_config=DestroyConfig(removal_count=len(affected_ids)),
            stage_hook=stage_hook,
        )

        repaired = result.itinerary.daily_routes[1].visits
        original_locks = {v.poi.id: v.locked for v in suffix}

        for visit in repaired:
            visit.locked = original_locks.get(visit.poi.id, False) or visit.poi.id in locked

        for visit in prefix:
            if visit.poi.id in completed:
                visit.status = VisitStatus.COMPLETED

        retimed = self._retime_after_prefix(prefix, list(repaired), request, day_date, travel_matrix, warnings)

        new_route = Route(visits=list(prefix) + retimed)
        update_route_totals(new_route)
        new_route.score = calculate_route_score(new_route)

        return new_route

    @staticmethod
    def _retime_after_prefix(
        prefix: list[Visit],
        remainder: list[Visit],
        request,
        day_date,
        travel_matrix,
        warnings: list[str],
    ) -> list[Visit]:
        """
        Re-time the remainder so it starts after travel from the last
        frozen visit. Frozen visits keep their exact times. Visits that
        no longer fit are dropped from the end, with a warning.
        """

        while remainder:
            start = datetime.combine(day_date, request.daily_start_time)
            travel_minutes, travel_km = 0, 0.0

            if prefix:
                info = get_travel_info(travel_matrix, prefix[-1].poi.id, remainder[0].poi.id)
                travel_minutes, travel_km = info.travel_time_minutes, info.distance_km
                # Same lunch rule as the scheduler: do not drive through the break.
                start = after_lunch(
                    prefix[-1].departure_time, travel_minutes, remainder[0].poi.visit_duration_minutes, request
                )

            if start.date() == day_date:
                rebuilt = rebuild_route(
                    remainder,
                    replace(
                        request,
                        start_date=day_date,
                        number_of_days=1,
                        daily_start_time=start.time(),
                        # With a prefix the leg is already in `start`; without one, rebuild adds the start leg.
                        start_location_id=None if prefix else request.start_location_id,
                    ),
                    travel_matrix,
                )

                if rebuilt is not None:
                    if prefix:
                        # rebuild_route started the clock after this leg; record it on the visit.
                        first = rebuilt.visits[0]
                        first.travel_time_from_previous = travel_minutes
                        first.travel_distance_from_previous = travel_km

                    return rebuilt.visits

            dropped = remainder.pop()
            warnings.append(f"{dropped.poi.name} no longer fits the day and was dropped.")

        return []
