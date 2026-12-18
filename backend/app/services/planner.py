from __future__ import annotations

import logging
from copy import deepcopy
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from typing import Callable, Optional

from recommender.models import RecommendResponse, UserPreferences
from recommender.service import get_mode, select

from ..config import Settings
from .clock_rule import PastDateError, check_start_date, floor_for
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
from . import profile_plan
from ..scheduling.models import day_start_at
from ..scheduling.phase1.insertion import place_visit, rebuild_route, update_route_totals
from ..scheduling.phase2.alns import ALNSConfig
from ..scheduling.phase2.destroy import DestroyConfig
from ..traffic.providers import make_provider, retime_legs
from .itinerary_store import ItineraryRepository, StoredItinerary
from .pipeline import (
    parse_hhmm,
    parse_weather,
    reserve_recommendation,
    to_scheduler_poi,
    to_scheduler_pois,
    to_trip_request,
)
from .poi_repository import load_region_pois, load_region_pois_with_imports
from .routing import START_ID, DayRoute, Point, Router, get_router

logger = logging.getLogger(__name__)

def hazard_note(names: list[str], start_date: str) -> str:
    """The plan note for places the Gem Score's hard hazard block left out (recommender/gem.py, 0.85)."""
    try:
        month = date.fromisoformat(start_date).strftime("%B")
    except ValueError:
        month = "this month"
    shown = ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")
    return f"Skipped because of the heavy rain season in {month} (typical for the month, not a forecast): {shown}."


# A learned bonus this high (of +-2, learning/affinity.py) puts a shortlisted place in the schedule's candidates.
LEARNED_CANDIDATE_MIN = 1.0
# ...and this high marks it "Popular with travellers" in the app (a nudge of a quarter of the maximum or more).
POPULAR_MIN_BONUS = 0.5
POPULAR_REASON = "Popular with travellers: often visited on past Orbis trips."

SNAPSHOT_KEYS = ("windows", "closed_weekdays", "hours_source", "hours_verified", "hours_fetched_at", "status",
                 "status_source", "rating", "rating_count", "tags")


def plan_snapshot(itinerary, facts: dict[str, dict]) -> dict[str, dict]:
    """The place facts used for the plan's stops (spec 11, section 8): what a replan reuses and "what changed" compares."""
    ids = {v.poi.id for route in itinerary.daily_routes.values() for v in route.visits}
    return {pid: {k: f.get(k) for k in SNAPSHOT_KEYS} for pid, f in facts.items() if pid in ids}


def snapshot_changes(before: dict[str, dict], after: dict[str, dict], names: dict[str, str]) -> list[str]:
    """Plain lines for a refresh that changed a stop's hours or status since the plan's snapshot."""
    lines = []
    for pid, new in after.items():
        old = before.get(pid) or {}  # a stop with no facts at plan time: newly learned hours count as a change
        name = names.get(pid, pid)
        if new.get("status") != old.get("status") and new.get("status"):
            lines.append(f"{name}: status is now {str(new['status']).replace('_', ' ').lower()} (was "
                         f"{str(old.get('status') or 'unknown').replace('_', ' ').lower()}).")
        if new.get("windows") != old.get("windows") and new.get("windows"):
            hours = ", ".join(f"{a}-{b}" for a, b in new["windows"])
            lines.append(f"{name}: opening hours are now {hours} ({new.get('hours_source') or 'updated'}).")
    return lines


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
    unmet_must_visit: list[dict] = field(default_factory=list)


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


def shortlist_candidates(
    selection,
    lookup: dict[str, dict],
    scheduled: list,
    trip_budget: float,
    start_date=None,
    number_of_days=None,
) -> list:
    """Scheduler POIs for every place the edit loop may use: recommended + reserve + the rest of the shortlist."""

    by_id = {p.id: p for p in scheduled}

    for poi_id in selection.shortlist_ids + selection.reserve_ids:
        if poi_id not in by_id and poi_id in lookup:
            by_id[poi_id] = to_scheduler_poi(
                lookup[poi_id],
                shortlist_recommendation(lookup[poi_id], trip_budget),
                start_date=start_date,
                number_of_days=number_of_days,
            )

    return list(by_id.values())


def shortlist_recommendation(poi: dict, trip_budget: float):
    """Neutral recommendation for a shortlisted place the recommender did not rank (budget + weather only)."""

    return reserve_recommendation(poi, trip_budget).model_copy(
        update={"reason": "Shortlisted place (not ranked by the recommender)."}
    )


def _with_roads(legs: list[dict], routed: list[dict]) -> list[dict]:
    """Re-timed legs keep the road geometry and turn-by-turn steps of the routed leg between the same two stops."""
    roads = {(leg["from_poi_id"], leg["to_poi_id"]): leg for leg in routed}
    out = []
    for leg in legs:
        road = roads.get((leg["from_poi_id"], leg["to_poi_id"]), {})
        out.append({**leg, **{k: road[k] for k in ("geometry", "steps") if k in road}})
    return out


def _overlaps(visit: Visit, start: datetime, end: datetime) -> bool:
    return visit.arrival_time < end and visit.departure_time > start


class PlannerService:
    def __init__(
        self,
        settings: Settings,
        repository: ItineraryRepository,
        router: Optional[Router] = None,
        traffic_provider=None,
        signal_store=None,
        place_stats_provider: Optional[Callable[[], object]] = None,
        fetched_store=None,
    ) -> None:
        self.settings = settings
        self.repository = repository
        self.router = router or get_router(settings.routing_mode)
        self.traffic_provider = (
            traffic_provider
            if traffic_provider is not None
            else make_provider(settings.traffic_provider, api_key=settings.google_maps_api_key)
        )
        # Hard rule 0: the one clock (RuntimeState.now in the app: Kerala time in Live, simulator time in Simulation).
        self.clock: Callable[[], datetime] = datetime.now
        # What past trips taught (learning/affinity.LearnedPreferences, set by main.py): .bonuses() -> poi_id -> bonus
        self.learned = None
        self.signal_store = signal_store
        self.place_stats_provider = place_stats_provider
        self.fetched_store = fetched_store

    def _place_stats(self):
        if self.place_stats_provider is None:
            return None
        try:
            raw = self.place_stats_provider()
        except Exception:
            logger.warning("Failed reading place_stats; continuing without learned stats.", exc_info=True)
            return None
        if isinstance(raw, dict):
            return raw.get("place_stats")
        return raw

    def with_floor(self, request, strict: bool = False):
        """`request` with `not_before` = now rounded up to 5 minutes when the trip runs today (hard rule 0).
        `strict` (a new plan): a one-day trip for today whose end time has passed is an error."""
        floor = floor_for(request.start_date, request.number_of_days, request.daily_end_time, self.clock(), strict)
        return replace(request, not_before=floor) if floor is not None else request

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
                names = {v.poi.id: v.poi.name for v in route.visits}
                routes[day] = self.router.day_route(stops, matrix, source, names)
                s.output = {"legs": len(routes[day].legs), "source": routes[day].source}
                s.meta["routing_source"] = routes[day].source

        return routes

    def _traffic_notes(self, itinerary: Itinerary) -> list[str]:
        """One plain warning per leg a traffic window slowed, when the provider can name the window (sim mode):
        "Traffic x2.0 10:00-12:00 on the way to Mattupetty Dam"."""

        describe = getattr(self.traffic_provider, "describe", None)
        if describe is None:
            return []
        notes = []
        for _day, route in sorted(itinerary.daily_routes.items()):
            for visit in route.visits:
                minutes = int(visit.travel_time_from_previous or 0)
                if minutes <= 0:
                    continue
                window = describe(visit.arrival_time - timedelta(minutes=minutes))
                if window:
                    notes.append(f"{window} on the way to {visit.poi.name or visit.poi.id}")
        return notes

    def _apply_traffic_to_plan(
        self,
        itinerary: Itinerary,
        day_routes: dict[int, DayRoute],
        origin: Point,
        matrix,
        source: str,
        plan_warnings: list[str],
    ) -> None:
        """Apply traffic provider per day (Approach A), propagating times and dropping non-anchors if needed."""
        any_day_changed = False
        request = itinerary.trip_request

        for day, route in sorted(itinerary.daily_routes.items()):
            day_route = day_routes[day]
            if not route.visits:
                continue

            day_date = request.start_date + timedelta(days=day - 1)
            day_request = replace(request, start_date=day_date, number_of_days=1)
            coords = {
                START_ID: (origin.lat, origin.lon),
                **{v.poi.id: (v.poi.location.latitude, v.poi.location.longitude) for v in route.visits},
            }
            working_visits = list(route.visits)
            dropped_any = False
            placed: list[Visit] = []
            legs: list[dict] = []
            day_matrix = dict(matrix)

            while working_visits:
                placed = []
                legs = []
                day_matrix = dict(matrix)
                current_time = day_start_at(day_request, day_date)
                failed: Optional[tuple[int, Visit, dict]] = None

                for idx, old_visit in enumerate(working_visits):
                    prev_id = START_ID if idx == 0 else placed[-1].poi.id
                    info = get_travel_info(matrix, prev_id, old_visit.poi.id)
                    base_min = info.travel_time_minutes
                    leg_in = {
                        "from_poi_id": prev_id,
                        "to_poi_id": old_visit.poi.id,
                        "minutes": base_min,
                        "km": round(info.distance_km, 2),
                    }
                    retimed = retime_legs([leg_in], coords, current_time, self.traffic_provider)[0]
                    adj_min = retimed["minutes"]
                    day_matrix[(prev_id, old_visit.poi.id)] = replace(info, travel_time_minutes=adj_min)

                    visit, failure = place_visit(
                        None if idx == 0 else prev_id,
                        current_time,
                        old_visit.poi,
                        day_request,
                        day_matrix,
                    )
                    if visit is None:
                        failed = (idx, old_visit, failure)
                        break

                    visit.status = getattr(old_visit, "status", VisitStatus.PLANNED)
                    visit.locked = bool(getattr(old_visit, "locked", False) or old_visit.poi.is_locked)
                    visit.added_by = getattr(old_visit, "added_by", "planner")
                    placed.append(visit)
                    legs.append(retimed)
                    current_time = visit.departure_time

                if failed is None:
                    break

                fail_idx, fail_visit, failure = failed
                droppable = [
                    (i, v)
                    for i, v in enumerate(working_visits)
                    if not (
                        v.poi.is_mandatory
                        or v.poi.id in day_request.must_visit
                        or v.locked
                        or v.poi.is_locked
                    )
                ]
                if droppable:
                    drop_idx, drop_visit = min(
                        droppable,
                        key=lambda iv: (
                            iv[1].poi.preference_score,
                            0 if iv[1].poi.id == fail_visit.poi.id else 1,
                            -iv[0],
                        ),
                    )
                else:
                    drop_idx, drop_visit = fail_idx, fail_visit

                working_visits.pop(drop_idx)
                dropped_any = True
                plan_warnings.append(
                    f"Dropped {drop_visit.poi.name} on day {day} due to traffic delays ({failure['message']})."
                )

            if not working_visits and dropped_any:
                placed = []
                legs = []

            any_time_changed = dropped_any or any(
                leg["minutes"] != leg["base_minutes"] for leg in legs
            )
            if not any_time_changed:
                day_route.legs = _with_roads(legs, day_route.legs)
                continue

            new_route = Route(visits=placed)
            update_route_totals(new_route, request.group_size)
            new_route.score = calculate_route_score(new_route)
            itinerary.daily_routes[day] = new_route
            any_day_changed = True

            if dropped_any:
                stops = [origin] + [
                    Point(v.poi.id, v.poi.location.latitude, v.poi.location.longitude) for v in placed
                ]
                rebuilt = self.router.day_route(stops, day_matrix, source, {v.poi.id: v.poi.name for v in placed})
                rebuilt.legs = _with_roads(legs, rebuilt.legs)
                day_routes[day] = rebuilt
            else:
                day_route.legs = _with_roads(legs, day_route.legs)

        if any_day_changed:
            _recalculate_totals(itinerary)

    def _alns_config(self) -> ALNSConfig:
        return ALNSConfig(
            max_iterations=self.settings.alns_iterations,
            random_seed=self.settings.random_seed,
        )

    def _load_pois(self, region: str) -> list[dict]:
        return load_region_pois_with_imports(
            region,
            self.settings.data_dir,
            self.settings.poi_data_file,
            fetched_store=self.fetched_store,
        )

    # Set by main.py to PlaceDetailsService.planning (spec 11); None = the data file only.
    place_facts = None

    def _with_learned(self, pois: list[dict]) -> tuple[list[dict], dict[str, float]]:
        """Copies of `pois` with `learned_bonus` set where past trips taught something, and that poi_id -> bonus map."""

        if self.learned is None:
            return pois, {}

        bonuses = self.learned.bonuses()
        present = {p["poi_id"] for p in pois}
        learned = {k: v for k, v in sorted(bonuses.items()) if k in present}

        if not learned:
            return pois, {}

        return [{**p, "learned_bonus": learned[p["poi_id"]]} if p["poi_id"] in learned else p for p in pois], learned

    def _with_place_facts(self, pois: list[dict]) -> tuple[list[dict], dict[str, str], dict[str, dict]]:
        if self.place_facts is None:
            return pois, {}, {}
        try:
            return self.place_facts(pois)
        except Exception as e:  # place facts improve a plan; they must never stop one
            logger.warning("place facts not applied: %s", e)
            return pois, {}, {}

    # plan

    def plan(
        self,
        preferences: UserPreferences,
        region: str,
        start: Optional[tuple[float, float]] = None,
        include_lunch: bool = True,
        exclude_ids: Optional[set[str]] = None,
        boosts: Optional[dict[str, float]] = None,
        trip_code: Optional[str] = None,
        save: bool = True,
        profile=None,
    ) -> PlanOutcome:
        """`exclude_ids`: places nobody may visit (a group's "avoid"). `boosts`: poi_id -> preference boost on a 0-1
        scale (a group's fairness re-plan); a boosted place the recommender did not rank is added as a candidate.
        `save=False` builds the plan without storing it (the group planner stores only the plan it keeps)."""

        try:
            check_start_date(date.fromisoformat(preferences.start_date), self.clock())
        except ValueError as e:
            if isinstance(e, PastDateError):
                raise
            # a malformed date is reported by the adapter below
        mode = get_mode(self.settings.recommender_mode)
        if profile is not None:  # spec 16: interests, party size, step-free and the day span reach the recommender
            preferences = profile_plan.prepare(preferences, profile)
        user = preferences.model_dump()
        profile_notes: list[str] = []
        exclude_ids = set(exclude_ids or ())
        boosts = {k: v for k, v in (boosts or {}).items() if k not in exclude_ids}

        with trace() as trace_id:
            with span("request.received", input={"region": region, "preferences": user}) as s:
                s.output = {"recommender_mode": mode}

            with span("fetch.pois", component="data", input={"region": region}) as s:
                poi_data = [p for p in self._load_pois(region) if p["poi_id"] not in exclude_ids]
                # spec 11: stored place facts (hours, status, rating) shape the candidates; never a Google call here
                poi_data, closed_ids, place_facts = self._with_place_facts(poi_data)
                poi_data, learned = self._with_learned(poi_data)
                if profile is not None:
                    first = date.fromisoformat(preferences.start_date)
                    poi_data, profile_notes = profile_plan.filter_rows(
                        poi_data, profile, set(preferences.must_visit), first,
                        profile.day_windows.get(first) or [(parse_hhmm(preferences.daily_start_time),
                                                            parse_hhmm(preferences.daily_end_time))])
                s.output = {
                    "count": len(poi_data),
                    "with_overrides": sum(1 for p in poi_data if "override_source" in p),
                    "excluded": sorted(exclude_ids),
                    "closed": closed_ids,
                    "learned": learned,
                }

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
                    signal_store=self.signal_store,
                    place_stats=self._place_stats(),
                )
            except ValueError as e:
                raise RecommendationRejected(str(e)) from e

            recommendations = selection.response

            if not recommendations.recommended_places:
                raise RecommendationRejected("The recommender found no POIs matching the preferences.")

            plan_warnings: list[str] = []

            if selection.mode == "canned_fallback":
                plan_warnings.append("Live recommender failed; the offline canned ranking was used.")

            blocked = selection.shortlist.stats.get("hazard_blocked") or []
            if blocked:
                plan_warnings.append(hazard_note(blocked, preferences.start_date))

            with span("adapter") as s:
                request = self.with_floor(to_trip_request(preferences), strict=True)
                pois = to_scheduler_pois(
                    recommendations.recommended_places,
                    poi_data,
                    start_date=request.start_date,
                    number_of_days=request.number_of_days,
                )

                lookup = {p["poi_id"]: p for p in poi_data}
                ranked_ids = {p.id for p in pois}

                for poi_id in boosts:
                    if poi_id not in ranked_ids and poi_id in lookup:
                        pois.append(
                            to_scheduler_poi(
                                lookup[poi_id],
                                reserve_recommendation(lookup[poi_id], preferences.budget),
                                start_date=request.start_date,
                                number_of_days=request.number_of_days,
                            )
                        )

                # A shortlisted place past travellers clearly favour competes in the schedule even when the
                # recommender did not rank it; its preference score carries the learned bonus (to_scheduler_poi).
                ranked_ids = {p.id for p in pois}
                learned_added = []

                for row in selection.shortlist.pois:
                    poi_id = row["poi_id"]

                    if learned.get(poi_id, 0.0) >= LEARNED_CANDIDATE_MIN and poi_id not in ranked_ids:
                        pois.append(
                            to_scheduler_poi(
                                lookup[poi_id],
                                reserve_recommendation(lookup[poi_id], preferences.budget),
                                start_date=request.start_date,
                                number_of_days=request.number_of_days,
                            )
                        )
                        learned_added.append(poi_id)

                for p in pois:
                    if p.id in boosts:
                        p.preference_score += boosts[p.id] * 10  # recommendation scores are 0-10

                quotas: dict[str, int] = {}
                if profile is not None:
                    pois, quotas, notes = profile_plan.shape_candidates(
                        pois, lookup, profile, replace(request, day_windows=dict(profile.day_windows)),
                        lambda row: to_scheduler_poi(row, reserve_recommendation(row, preferences.budget),
                                                     start_date=request.start_date,
                                                     number_of_days=request.number_of_days))
                    profile_notes += notes

                recommended_ids = {p.id for p in pois}
                reserve = [
                    to_scheduler_poi(
                        lookup[poi_id],
                        reserve_recommendation(lookup[poi_id], preferences.budget),
                        start_date=request.start_date,
                        number_of_days=request.number_of_days,
                    )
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
                    "boosted": boosts,
                    "learned_added": learned_added,
                }

            origin = Point(START_ID, *(start or self.settings.start_location))
            candidates = shortlist_candidates(
                selection,
                lookup,
                pois + reserve,
                preferences.budget,
                start_date=request.start_date,
                number_of_days=request.number_of_days,
            )
            points = [origin] + [Point(p.id, p.location.latitude, p.location.longitude) for p in candidates]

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

            weights = scoring_config = None
            if profile is not None:  # spec 16: pace, members, day windows, quiet times
                hook = profile_plan.crowd_hook(poi_data) if profile.crowd_policy == "quiet_times" else None
                _, request, weights, scoring_config = profile_plan.tune(pois + reserve, request, profile, hook)

            result = schedule_trip(
                pois,
                request,
                travel_matrix=routed.matrix,
                weights=weights,
                scoring_config=scoring_config,
                alns_config=self._alns_config(),
                stage_hook=stage_hook,
            )

            if profile is not None:  # spec 16: a day the trip-wide pass left empty is planned on its own
                self._fill_empty_days(result, pois, request, routed.matrix, weights, scoring_config)

            refresh = getattr(self.traffic_provider, "refresh", None)  # sim mode: re-read the simulator's windows
            if refresh is not None:
                plan_warnings += refresh()
            day_routes = self._day_routes(result.itinerary, origin, routed.matrix, routed.source)
            self._apply_traffic_to_plan(
                result.itinerary, day_routes, origin, routed.matrix, routed.source, plan_warnings
            )
            plan_warnings += self._traffic_notes(result.itinerary)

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
                trip_code=trip_code,
                region=region,
                preferences=user,
                itinerary=result.itinerary,
                pois=pois + reserve,
                reasons={
                    **{p.id: reserve_recommendation(lookup[p.id], preferences.budget).reason for p in reserve},
                    **{pid: "Added so every member of the group has a stop they like." for pid in boosts},
                    **{r.poi_id: r.reason for r in recommendations.recommended_places},
                    **{pid: POPULAR_REASON for pid in learned_added},
                },
                popular={pid for pid, bonus in learned.items() if bonus >= POPULAR_MIN_BONUS},
                trip_budget=preferences.budget,
                violations=violations,
                warnings=plan_warnings + profile_notes + list(result.warnings),
                travel_matrix=routed.matrix,
                routing={"source": routed.source, "warning": routed.warning},
                day_routes=day_routes,
                start=origin,
                known_cost_ids={p["poi_id"] for p in poi_data if p.get("entry_cost_known")},
                selection={
                    "ranking": selection.ranking,
                    "shortlist_ids": selection.shortlist_ids,
                    "reserve_ids": selection.reserve_ids,
                    "relevance": dict(selection.shortlist.relevance),
                    # spec 11: the facts used per stop (source, fetched_at), kept with the plan for replans
                    "place_data": plan_snapshot(result.itinerary, place_facts),
                    **({"profile": profile_plan.profile_to_dict(profile), "quotas": quotas} if profile is not None else {}),
                },
                candidates=candidates,
                points=points,
            )

            if save:
                with span("store.save", input={"source": "plan"}) as s:
                    s.output = {"version": self.repository.save(
                        stored, source="plan",
                        summary=f"Planned {len(result.itinerary.daily_routes)} day(s) in {region}",
                    )}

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
            unmet_must_visit=list(result.unmet_must_visit),
        )

    def _fill_empty_days(self, result, pois, request, matrix, weights, scoring_config) -> None:
        """A day with no stop while unused candidates remain (seen with small profile pools: the trip-wide pass put
        every reachable place on the other days) is scheduled alone from the unused places, with the same rules."""
        itinerary = result.itinerary
        used = {v.poi.id for r in itinerary.daily_routes.values() for v in r.visits}
        filled = False
        for day in range(1, request.number_of_days + 1):
            route = itinerary.daily_routes.get(day)
            if route is not None and route.visits:
                continue
            left = [p for p in pois if p.id not in used and not p.is_mandatory]
            if not left:
                break
            day_request = replace(request, start_date=request.start_date + timedelta(days=day - 1), number_of_days=1,
                                  must_visit=[])
            single = schedule_trip(left, day_request, travel_matrix=matrix, weights=weights,
                                   scoring_config=scoring_config, alns_config=self._alns_config())
            new_route = single.itinerary.daily_routes.get(1)
            if new_route is not None and new_route.visits:
                itinerary.daily_routes[day] = new_route
                used |= {v.poi.id for v in new_route.visits}
                filled = True
        if filled:
            _recalculate_totals(itinerary)
        for day in range(1, request.number_of_days + 1):
            route = itinerary.daily_routes.get(day)
            if route is None or not route.visits:
                result.warnings.append(f"Day {day} has no stop that fits these choices: add a place, widen the hours "
                                       "or pick more interests.")

    # replan

    def replan(
        self,
        itinerary_id: str,
        disruption: dict,
        day: int,
        consent: bool,
        completed_poi_ids: list[str],
        locked_poi_ids: list[str],
    ) -> ReplanOutcome:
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
                    hit = any(_overlaps(v, window_start, window_end) for v in unsuitable)
                    affected = [v for v in unsuitable if v.departure_time > window_start] if hit else []
                elif kind == "closure":
                    affected = [v for v in suffix if v.poi.id == closed_poi]
                else:
                    affected = [v for v in suffix if _overlaps(v, window_start, window_end)]

                if disruption.get("affected_poi_ids") is not None:
                    chosen = set(disruption["affected_poi_ids"])
                    affected = [v for v in suffix if v.poi.id in chosen]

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

            # spec 11: the plan's place facts are reused; a refresh since then that changed hours or status is reported
            selection = stored.selection
            if self.place_facts is not None:
                _, _, now_facts = self._with_place_facts(self._load_pois(stored.region))
                before = (stored.selection or {}).get("place_data") or {}
                after = plan_snapshot(updated, now_facts)
                names = {v.poi.id: v.poi.name for r in updated.daily_routes.values() for v in r.visits}
                fact_changes = snapshot_changes(before, after, names)
                if fact_changes or set(after) - set(before):
                    selection = {**(stored.selection or {}), "place_data": {**before, **after}}
                warnings = list(warnings) + fact_changes

            new_stored = replace(
                stored, itinerary=updated, violations=violations, warnings=warnings, day_routes=day_routes,
                selection=selection,
            )

            if consent:
                with span("store.save", input={"source": "monitor"}) as s:
                    s.output = {"version": self.repository.save(
                        new_stored, source="monitor",
                        summary=f"Replanned day {day} for {kind} {disruption['start']}-{disruption['end']}",
                    )}
            else:
                # A proposal shows the version it would become; nothing is stored.
                new_stored.parent_version, new_stored.version = stored.version, stored.version + 1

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
        request = self.with_floor(original.trip_request)

        used_elsewhere = {
            v.poi.id
            for d, r in original.daily_routes.items()
            if d != day
            for v in r.visits
        } | {v.poi.id for v in prefix}

        if closed_poi:
            used_elsewhere.add(closed_poi)

        candidates = [p for p in stored.pois if p.id not in used_elsewhere]
        travel_matrix = stored.travel_matrix or build_travel_matrix(stored.pois, travel_mode=request.travel_mode)

        floor = day_start_at(request, day_date)
        suffix_start = (max(prefix[-1].departure_time, floor) if prefix else floor).time()
        suffix_request = replace(
            request,
            start_date=day_date,
            number_of_days=1,
            daily_start_time=suffix_start,
            weather_condition=new_weather or request.weather_condition,
            start_location_id=prefix[-1].poi.id if prefix else request.start_location_id,
        )

        suffix_route = Route(visits=deepcopy(suffix))

        for visit in suffix_route.visits:
            visit.locked = visit.poi.id not in affected_ids

        update_route_totals(suffix_route, request.group_size)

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
        update_route_totals(new_route, request.group_size)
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
        while remainder:
            start = day_start_at(request, day_date)
            travel_minutes, travel_km = 0, 0.0

            if prefix:
                info = get_travel_info(travel_matrix, prefix[-1].poi.id, remainder[0].poi.id)
                travel_minutes, travel_km = info.travel_time_minutes, info.distance_km
                start = after_lunch(
                    prefix[-1].departure_time, travel_minutes, remainder[0].poi.visit_duration_minutes, request
                )
                start = max(start, day_start_at(request, day_date))  # hard rule 0: never before now

            if start.date() == day_date:
                rebuilt = rebuild_route(
                    remainder,
                    replace(
                        request,
                        start_date=day_date,
                        number_of_days=1,
                        daily_start_time=start.time(),
                        start_location_id=None if prefix else request.start_location_id,
                    ),
                    travel_matrix,
                )

                if rebuilt is not None:
                    if prefix:
                        first = rebuilt.visits[0]
                        first.travel_time_from_previous = travel_minutes
                        first.travel_distance_from_previous = travel_km

                    return rebuilt.visits

            dropped = remainder.pop()
            warnings.append(f"{dropped.poi.name} no longer fits the day and was dropped.")

        return []
