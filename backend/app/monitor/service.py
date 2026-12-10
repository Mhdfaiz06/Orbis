"""MonitorService: snapshot -> impacts -> proposal (dry-run replan) -> validate -> store; accept / decline.

Ported from the standalone LangGraph prototype by Lakshmi Krishna V R (origin/lakshmi-new, agentic_ai/): her
dummy_replanner removed closed activities and appended a hard-coded "Tea Garden Visit"; here every proposal is a
dry run of the backend's own replan (PlannerService.replan in a sandbox repository, so nothing is stored) or of the
scheduler's shift_for_delay, and only verified places can appear. Nothing is applied until the traveller accepts.
"""

from __future__ import annotations

import logging
from copy import deepcopy
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta
from typing import Callable, Optional

from ..conditions.data import load_calendar, load_climate, load_defaults, poi_meta
from ..conditions.itinerary import fetch_forecast
from ..conditions.models import Forecast, point_key
from ..conditions.weather import WeatherFetchError
from ..observability import new_id, span
from ..runtime.sim import SimUnavailable
from ..conditions.evaluate import weather_windows
from ..scheduling.edit_ops import apply_edit, day_request, shift_for_delay, try_insert_in_day
from ..scheduling.models import VisitStatus
from ..services.editing import _delta, _recalculate
from ..services.itinerary_store import (
    InMemoryItineraryRepository,
    StoredItinerary,
    VersionConflict,
    assets_to_dict,
    from_dicts,
    payload_to_dict,
)
from ..services.planner import PlannerService, ReplanError, compute_changes
from ..services.traffic import read_windows, retime_with_traffic, traffic_matrix
from . import config
from .explain import explain
from .impact import (
    SOURCE_BY_KIND,
    ConditionSnapshot,
    Impact,
    ImpactGroup,
    actionable,
    analyse,
    group_impacts,
    severity_of,
    signature,
    trip_dates,
    window_text,
)
from .store import MonitorStore
from .traffic import LIVE_PROVIDERS, TrafficImpact, live_windows, traffic_impacts
from .triggers import PredictedDelayImpact, closing_soon, predicted_delay

logger = logging.getLogger(__name__)

REPLAN_TYPE = {"rain": "weather", "closure": "closure", "fog": "other", "peak": "other", "delay": "other"}



PROPOSAL_MIN_MINUTES = 30  # a proposal stays open at least this long (simulated minutes)

class ForecastUnavailable(RuntimeError):
    """The forecast could not be fetched or is too old to trust: the check is skipped with a warning."""


class ProposalStateError(ValueError):
    """The proposal can no longer be accepted or declined (already decided, expired or superseded)."""

    def __init__(self, proposal_id: str, status: str):
        super().__init__(f"Proposal {proposal_id} is {status}; it can no longer be changed.")
        self.proposal_id = proposal_id
        self.status = status


@dataclass
class Candidate:
    """One propose attempt: the preview itinerary and what changed (nothing stored)."""

    preview: StoredItinerary
    changes: list[dict]
    delta: dict
    warnings: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    replan_traces: list[str] = field(default_factory=list)


def _iso(value: Optional[datetime]) -> Optional[str]:
    return None if value is None else value.replace(microsecond=0).isoformat()


def _change_dict(change) -> dict:
    return {"action": change.action, "day": change.day, "poi_id": change.poi_id, "name": change.name,
            "from": change.from_, "to": change.to, "detail": ""}


def protected_ids(stored: StoredItinerary) -> set[str]:
    """Stops re-optimisation must not move or remove: locked, completed, user-placed, mandatory (rule C3)."""

    out = set()

    for route in stored.itinerary.daily_routes.values():
        for v in route.visits:
            added_by = getattr(getattr(v, "added_by", None), "value", getattr(v, "added_by", None))

            if v.locked or v.status == VisitStatus.COMPLETED or added_by == "user" or v.poi.is_mandatory:
                out.add(v.poi.id)

    return out


def _merge_crowd(metas: dict[str, dict], rows: list[dict]) -> None:
    """Add simulator crowd rows ({poi_id, from, to, level}) to each place's crowd_profile for that weekday."""

    weekdays = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")

    for row in rows:
        meta = metas.get(row.get("poi_id"))

        if meta is None:
            continue

        start, end = datetime.fromisoformat(row["from"]), datetime.fromisoformat(row["to"])
        until = f"{end:%H:%M}" if end.date() == start.date() else "23:59"
        meta["crowd_profile"] = list(meta.get("crowd_profile", [])) + [
            {"level": row["level"], "from": f"{start:%H:%M}", "to": until, "days": weekdays[start.weekday()],
             "source": row.get("source", "sim")}]


def conditions_hook(name: str, input=None):
    """The conditions package's stage hook signature, as a span."""

    return span(name, component="conditions", input=input)


class MonitorService:
    def __init__(self, planner: PlannerService, store: MonitorStore,
                 forecast_provider: Optional[Callable[[StoredItinerary, list[date], date], Forecast]] = None) -> None:
        self.planner = planner
        self.store = store
        self.forecast_provider = forecast_provider
        self.validator: Optional[Callable[[Candidate, ConditionSnapshot, list[ImpactGroup], datetime], list[str]]] = None
        self.llm: Optional[Callable[[str], str]] = None
        self.mock_rain: dict[date, list[tuple[time, time]]] = {}
        self.runtime = None  # runtime.mode.RuntimeState, set by RuntimeState.attach (sim mode reads the simulator)
        self._not_worth: dict[tuple[str, str], dict] = {}
        self._positions: dict[str, list[dict]] = {}  # itinerary_id -> last traveller positions (oldest first)
        self._defaults: Optional[dict] = None
        self._calendar = None

    @property
    def repository(self):
        return self.planner.repository

    # inputs

    def _condition_data(self):
        if self._defaults is None:
            self._defaults = load_defaults()
            self._calendar = load_calendar(self._defaults)

        return self._defaults, self._calendar

    def forecast(self, stored: StoredItinerary, dates: list[date], today: date) -> Forecast:
        if self.forecast_provider is not None:
            return self.forecast_provider(stored, dates, today)

        point = stored.start
        lat, lon = (point.lat, point.lon) if point else (
            stored.pois[0].location.latitude, stored.pois[0].location.longitude)

        if self._sim():
            with conditions_hook("conditions.fetch", {"dates": [d.isoformat() for d in dates]}) as s:
                port = self.runtime.forecast()
                forecast = port.forecast(lat, lon, dates, today)
                # Located events (spec 9): each stop's own weather, one fetch per ~5 km grid cell
                for poi in {v.poi.id: v.poi for r in stored.itinerary.daily_routes.values() for v in r.visits}.values():
                    key = point_key(poi.location.latitude, poi.location.longitude)
                    if key not in forecast.points:
                        forecast.points[key] = port.forecast(key[0], key[1], dates, today)
                s.output = {"sources": {d.isoformat(): "sim" for d in sorted(forecast.source_by_date)},
                            "places": len(forecast.points)}
            return forecast

        return fetch_forecast(lat, lon, dates, today=today, stage_hook=conditions_hook,
                              climate=load_climate(stored.region), mock_rain=self.mock_rain)

    def condition_inputs(self, stored: StoredItinerary) -> tuple[dict, object, dict[str, dict], list[dict]]:
        """(defaults, calendar, metas by poi_id, manual closures) for the itinerary's region."""

        defaults, calendar = self._condition_data()
        metas = {row["poi_id"]: poi_meta(row, defaults) for row in self.planner._load_pois(stored.region)}
        closures = self.store.list_closures(stored.region)

        if self._sim():
            # Simulator closures and crowd join the manual ones; impact.py and graph.py are unchanged.
            closures = closures + self.runtime.closures().list(stored.region)
            _merge_crowd(metas, self.runtime.crowd().list())

        return defaults, calendar, metas, closures

    def _sim(self) -> bool:
        return self.runtime is not None and self.runtime.is_sim

    def snapshot(self, stored: StoredItinerary, now: datetime, delay: Optional[dict] = None,
                 lookahead_hours: Optional[int] = None) -> ConditionSnapshot:
        """`lookahead_hours` overrides MONITOR_LOOKAHEAD_HOURS for this check (the agent looks at the whole trip)."""

        defaults, calendar, metas, closures = self.condition_inputs(stored)
        horizon = now + timedelta(hours=config.lookahead_hours() if lookahead_hours is None else lookahead_hours)
        dates = [d for d in trip_dates(stored.itinerary) if now.date() <= d <= horizon.date()]

        try:
            forecast = self.forecast(stored, dates, now.date()) if dates else Forecast()
        except WeatherFetchError as e:
            raise ForecastUnavailable(f"Forecast unavailable: {e}") from e

        fetched_at = getattr(forecast, "fetched_at", None)  # set by a caching provider; fresh fetches have none
        max_age = timedelta(hours=config.stale_forecast_hours())

        if fetched_at is not None and config.local_now() - fetched_at > max_age:
            age = (config.local_now() - fetched_at).total_seconds() / 3600
            raise ForecastUnavailable(f"Forecast is stale ({age:.1f} h old, limit {config.stale_forecast_hours():g} h).")

        return ConditionSnapshot(forecast=forecast, calendar=calendar, metas=metas, defaults=defaults,
                                 closures=closures, delay=delay, lookahead_hours=lookahead_hours)

    def traffic_impacts(self, stored: StoredItinerary, snapshot: ConditionSnapshot,
                        now: datetime) -> tuple[list[Impact], list[str]]:
        """Delay impacts from traffic that break the plan, plus warnings. Sim mode: the simulator's traffic windows (an
        unreachable simulator means no traffic and a warning). Live mode: the live provider (TRAFFIC_PROVIDER=google or
        tomtom; cached, capped) is asked about the legs still ahead; other providers read nothing."""

        hours = snapshot.lookahead_hours if snapshot.lookahead_hours is not None else config.lookahead_hours()
        horizon = now + timedelta(hours=hours)
        if not self._sim():
            provider = getattr(self.planner, "traffic_provider", None)
            if getattr(provider, "name", None) not in LIVE_PROVIDERS:
                return [], []
            windows = live_windows(stored, provider, now, horizon)
            note = [] if not getattr(provider, "degraded", False) else [
                "Live traffic is over today's request cap; travel times are the planned ones."]
            return traffic_impacts(stored, snapshot, windows, now, horizon), note

        windows, warnings = read_windows(lambda: self.runtime.traffic().windows())
        return traffic_impacts(stored, snapshot, windows, now, horizon), warnings

    def position_readings(self, itinerary_id: str) -> tuple[list[dict], list[str]]:
        """Read the traveller's latest position (sim: the simulator traveller; live: the phone stub, None for now) and
        return the remembered readings, oldest first. A reading with the same `at` as the last one is not added."""

        if self.runtime is None:
            return list(self._positions.get(itinerary_id, [])), []

        try:
            position = self.runtime.positions().latest(itinerary_id)
        except SimUnavailable as e:
            return list(self._positions.get(itinerary_id, [])), [f"Traveller position unavailable ({e})."]

        readings = self._positions.setdefault(itinerary_id, [])

        if position:
            if not readings or position.get("at") is None or readings[-1].get("at") != position.get("at"):
                readings.append(dict(position))
                del readings[:-config.POSITION_READINGS]

        return list(readings), []

    def trigger_impacts(self, stored: StoredItinerary, snapshot: ConditionSnapshot,
                        now: datetime) -> tuple[list[Impact], list[str]]:
        """Closing-soon and predicted-delay impacts (monitor/triggers.py), plus warnings."""

        readings, warnings = self.position_readings(stored.itinerary_id)
        hours = snapshot.lookahead_hours if snapshot.lookahead_hours is not None else config.lookahead_hours()
        behind = (readings[-1].get("minutes_behind") or 0) if readings else 0
        predicted = predicted_delay(stored.itinerary, snapshot, readings, now)
        covered = {i.poi_id for i in predicted}
        soon = [i for i in closing_soon(stored.itinerary, snapshot, now, now + timedelta(hours=hours), int(behind))
                if i.poi_id not in covered]
        return predicted + soon, warnings

    # lifecycle

    def refresh(self, itinerary_id: str, now: datetime) -> list[dict]:
        """Expire and supersede pending proposals; returns the ones still pending."""

        head = self.repository.head(itinerary_id)
        pending = []

        for p in self.store.list_proposals(itinerary_id, "pending"):
            if p["base_version"] != head:
                p["status"] = "superseded"
            elif p.get("expires_at") and datetime.fromisoformat(p["expires_at"]) <= now:
                p["status"] = "expired"
            else:
                pending.append(p)
                continue

            p["decided_at"] = _iso(now)
            self.store.update_proposal(p)

        return pending

    # decision score (section 5B)

    def decision_stats(self, kind: str) -> dict:
        """{accepted, declined}: decided proposals of this kind on every itinerary, since the kind's last reset."""

        since = self.store.threshold_resets().get(kind)
        return self.store.decision_counts(SOURCE_BY_KIND.get(kind, kind), since)

    def threshold_for(self, kind: str) -> float:
        """The net score a proposal of this kind needs: the base threshold, scaled by (1 + decline rate) once the
        kind has LEARN_MIN_DECISIONS decisions (5 declines of 5 double it)."""

        base = config.decision_threshold()
        stats = self.decision_stats(kind)
        decided = stats["accepted"] + stats["declined"]

        if decided < config.LEARN_MIN_DECISIONS:
            return round(base, 2)

        return round(base * (1 + stats["declined"] / decided), 2)

    def reset_thresholds(self, kind: Optional[str] = None, now: Optional[datetime] = None) -> list[str]:
        """Decisions made before now stop counting for `kind` (every kind when None); returns the kinds reset."""

        now = now or config.local_now()
        kinds = [kind] if kind else list(config.KIND_WEIGHTS)

        for k in kinds:
            self.store.set_threshold_reset(k, _iso(now))

        return kinds

    def learning_status(self) -> dict:
        """{"thresholds": {kind: T}, "decisions": {kind: {accepted, declined}}} for every kind in KIND_WEIGHTS."""

        decisions = {k: self.decision_stats(k) for k in config.KIND_WEIGHTS}
        return {"thresholds": {k: self.threshold_for(k) for k in config.KIND_WEIGHTS}, "decisions": decisions}

    def remember_not_worth(self, itinerary_id: str, version: int, sig: str, kind: str, scored: dict) -> None:
        """Remember a 'not worth it' result so the loop does not replan the same thing every minute."""

        self._not_worth[(itinerary_id, sig)] = {"version": version, "kind": kind,
                                                "threshold": self.threshold_for(kind), "score": scored}

    def skip_reason(self, itinerary_id: str, sig: str, now: datetime,
                    poi_ids: Optional[list[str]] = None) -> Optional[str]:
        known = self._not_worth.get((itinerary_id, sig))

        if known is not None:
            same_plan = known["version"] == self.repository.head(itinerary_id)

            if same_plan and known["threshold"] == self.threshold_for(known["kind"]):
                s = known["score"]
                return f"not worth it: benefit {s['benefit']:g} - cost {s['cost']:g} = {s['net']:g} < {s['threshold']:g}"

        recent = now - timedelta(hours=config.dedup_hours())

        for p in self.store.list_proposals(itinerary_id):
            if p["signature"] != sig:
                continue

            if p["status"] == "declined":
                return "declined"

            if p["status"] in ("pending", "accepted") and datetime.fromisoformat(p["created_at"]) >= recent:
                return "already proposed"

        if poi_ids:
            # Two triggers on one stop (e.g. rain, then a delay the traveller reported): the monitor does not replace
            # a pending proposal the traveller asked for on the same plan version, so they never take turns.
            head = self.repository.head(itinerary_id)

            for p in self.store.list_proposals(itinerary_id, "pending"):
                covered = {i["poi_id"] for i in p.get("impacts", [])}

                if p.get("source") == "user_delay" and p["base_version"] == head and covered & set(poi_ids):
                    return f"already proposed: pending delay proposal {p['id']} covers these stops"

        return None

    # propose

    def _sandbox(self, stored: StoredItinerary, attempt: int) -> PlannerService:
        settings = self.planner.settings
        seeded = replace(settings, random_seed=settings.random_seed + attempt - 1)
        repo = InMemoryItineraryRepository()
        repo.seed(stored)
        return PlannerService(seeded, repo, router=self.planner.router)

    def _replan_groups(self, stored: StoredItinerary, groups: list[ImpactGroup], attempt: int) -> Candidate:
        sandbox = self._sandbox(stored, attempt)
        keep = protected_ids(stored)
        changes, warnings, traces = [], [], []

        for group in groups:
            ids = [i for i in group.poi_ids if i not in keep]

            if not ids:
                continue

            day_date = stored.itinerary.trip_request.start_date + timedelta(days=group.day - 1)
            start, end = group.window
            end = min(end, datetime.combine(day_date, time(23, 59)))
            disruption = {
                "type": REPLAN_TYPE[group.kind],
                "start": f"{max(start, datetime.combine(day_date, time(0, 0))):%H:%M}",
                "end": f"{end:%H:%M}",
                "affected_poi_ids": ids,
                "severity": severity_of(group.impacts),
            }

            if group.kind == "rain":
                disruption["weather"] = "rain"

            if group.kind == "closure":
                disruption["poi_id"] = ids[0]

            current = sandbox.repository.get(stored.itinerary_id)
            routes = current.itinerary.daily_routes
            completed = [v.poi.id for r in routes.values() for v in r.visits if v.status == VisitStatus.COMPLETED]
            locked = sorted((keep - set(ids)) | {v.poi.id for r in routes.values() for v in r.visits if v.locked})
            outcome = sandbox.replan(stored.itinerary_id, disruption, group.day, True, completed, locked)
            traces.append(outcome.trace_id)
            changes += [_change_dict(c) for c in outcome.changes]
            warnings += outcome.warnings

        preview = sandbox.repository.get(stored.itinerary_id)
        return Candidate(preview, changes, _delta(stored.itinerary, preview.itinerary), warnings, [], traces)

    def _weather_repair(self, stored: StoredItinerary, groups: list[ImpactGroup],
                        snapshot: Optional[ConditionSnapshot]) -> Candidate:
        """Rain: drop the rained-on stops, put them back outside the rain if they still fit, fill the gap from the
        validated ranking. Every step is a P1 edit op run with the day's forecast rain windows, so the scheduler
        keeps weather-unsuitable places out of them. Only verified places from the stored pool are used."""

        from ..services.editing import EditService

        editor = EditService(self.planner)
        keep = protected_ids(stored)
        working = deepcopy(stored.itinerary)
        original_request = stored.itinerary.trip_request
        changes, warnings = [], []
        ranking = (stored.selection or {}).get("ranking", {})
        rejected = set(stored.rejected)

        for group in groups:
            day = group.day
            day_date = original_request.start_date + timedelta(days=day - 1)
            before = deepcopy(working.daily_routes[day])
            target = len(before.visits)
            removed = [i for i in group.poi_ids if i not in keep]
            placed_by = {v.poi.id: v.added_by for v in before.visits}  # a stop put back keeps who placed it

            # 1. Take the rained-on stops out under the normal request (fewer stops always fit).
            working.trip_request = original_request
            ctx = editor._context(replace(stored, itinerary=working))

            for poi_id in removed:
                outcome = apply_edit(ctx, {"op": "remove_stop", "day": day, "poi_id": poi_id})

                if not outcome.feasible:
                    raise ReplanError(f"Could not take {poi_id} out of day {day}: {outcome.violations}")

                working = outcome.itinerary
                ctx.itinerary = working

            # 2. Re-time the rest of the day with the forecast rain windows (outdoor stops move out of them).
            windows = weather_windows(snapshot.forecast, day_date) if snapshot else []
            request = replace(original_request, weather_windows=list(original_request.weather_windows) + windows)
            working.trip_request = request
            ctx.itinerary, ctx.request = working, request
            outcome = apply_edit(ctx, {"op": "optimise_day", "day": day})

            if not outcome.feasible:
                raise ReplanError(f"Day {day} does not fit around the rain: {outcome.violations}")

            working = outcome.itinerary
            working.trip_request = request
            ctx.itinerary = working

            used = {v.poi.id for r in working.daily_routes.values() for v in r.visits}
            pool = [ctx.pois[pid] for pid in removed]
            pool += sorted(
                (p for pid, p in ctx.pois.items() if pid not in used and pid not in removed and pid not in rejected),
                key=lambda p: (-ranking.get(p.id, 0.0), p.id),
            )

            for poi in pool:
                if len(working.daily_routes[day].visits) >= target:
                    break

                result = try_insert_in_day(ctx, day, poi)

                if result is None:
                    continue

                result.route.visits[result.index].added_by = placed_by.get(poi.id, "monitor")
                working.daily_routes[day] = result.route
                ctx.itinerary = working

            if len(working.daily_routes[day].visits) < target:
                warnings.append(f"Day {day} has {len(working.daily_routes[day].visits)} stops instead of {target}: "
                                "nothing else fits outside the rain.")

            changes += [_change_dict(c) for c in compute_changes(day, before, working.daily_routes[day])]

        working.trip_request = original_request
        _recalculate(working)
        preview = self._derive(stored, working, warnings)
        return Candidate(preview, changes, _delta(stored.itinerary, preview.itinerary), warnings)

    def _shift(self, stored: StoredItinerary, delay: dict) -> Candidate:
        day = delay["day"]
        itinerary = stored.itinerary
        request = itinerary.trip_request
        day_date = request.start_date + timedelta(days=day - 1)
        since = datetime.combine(day_date, time.fromisoformat(delay["from_time"]))
        route = itinerary.daily_routes[day]
        result = shift_for_delay(route, day_request(request, day), stored.travel_matrix, delay["minutes"], since)

        if not result.feasible:
            preview = from_dicts(payload_to_dict(stored), assets_to_dict(stored))
            problems = [v.get("message", str(v)) for v in result.violations] or ["The delay cannot be absorbed."]
            return Candidate(preview, [], _delta(itinerary, itinerary), list(result.warnings), problems)

        updated = from_dicts(payload_to_dict(stored), assets_to_dict(stored))
        updated.itinerary.daily_routes[day] = result.route
        derived = self._derive(stored, updated.itinerary, list(result.warnings))
        changes = [_change_dict(c) for c in compute_changes(day, route, result.route)]
        return Candidate(derived, changes, _delta(itinerary, derived.itinerary), list(result.warnings))

    def _traffic_retime(self, stored: StoredItinerary, groups: list[ImpactGroup]) -> Candidate:
        """Traffic delay: re-time the day with the slowed legs (the scheduler drops a stop that no longer fits)."""

        legs = {(leg.day, leg.from_id, leg.to_id): leg for g in groups for i in g.impacts
                if isinstance(i, TrafficImpact) for leg in i.legs}
        legs = list(legs.values())
        routes, warnings = retime_with_traffic(stored.itinerary, stored.travel_matrix, legs)

        if not routes:
            raise ReplanError("; ".join(warnings) or "The day cannot be re-timed for traffic.")

        updated = from_dicts(payload_to_dict(stored), assets_to_dict(stored))
        changes = []

        for day, route in sorted(routes.items()):
            changes += [_change_dict(c) for c in compute_changes(day, stored.itinerary.daily_routes[day], route)]
            updated.itinerary.daily_routes[day] = route

        _recalculate(updated.itinerary)
        derived = self._derive(stored, updated.itinerary, warnings)

        if derived.start is not None:  # the route legs show the slowed minutes too
            derived.day_routes.update(self.planner._day_routes(
                derived.itinerary, derived.start, traffic_matrix(stored.travel_matrix, legs),
                derived.routing.get("source", "haversine"), set(routes)))

        return Candidate(derived, changes, _delta(stored.itinerary, derived.itinerary), warnings)

    def _derive(self, stored: StoredItinerary, itinerary, warnings: list[str]) -> StoredItinerary:
        from ..services.editing import EditService

        return EditService(self.planner)._derive(stored, itinerary, warnings)

    def propose(self, stored: StoredItinerary, groups: list[ImpactGroup], attempt: int,
                delay: Optional[dict] = None, snapshot: Optional[ConditionSnapshot] = None) -> Candidate:
        """Attempt 1 for rain: weather-window repair (P1 edit ops). Later attempts and other kinds: backend replan."""
        try:
            predicted = next((i for g in groups for i in g.impacts if isinstance(i, PredictedDelayImpact)), None)

            if delay is not None:
                candidate = self._shift(stored, delay)
            elif predicted is not None and predicted.delay:
                candidate = self._shift(stored, predicted.delay)
            elif groups and all(isinstance(i, TrafficImpact) for g in groups for i in g.impacts):
                candidate = self._traffic_retime(stored, groups)
            elif attempt == 1 and all(g.kind == "rain" for g in groups):
                candidate = self._weather_repair(stored, groups, snapshot)
            else:
                candidate = self._replan_groups(stored, groups, attempt)
        except ReplanError as e:
            preview = from_dicts(payload_to_dict(stored), assets_to_dict(stored))
            return Candidate(preview, [], _delta(stored.itinerary, stored.itinerary), [], [f"Replan failed: {e}"])

        candidate.preview.parent_version = stored.version
        candidate.preview.version = stored.version + 1
        candidate.preview.itinerary.version = stored.version + 1
        candidate.preview.source = "monitor"
        return candidate

    def validate(self, candidate: Candidate, snapshot: ConditionSnapshot, groups: list[ImpactGroup],
                 now: datetime) -> list[str]:
        """The backend's itinerary check, plus: no handled impact may remain on a stop the replan could move."""

        if self.validator is not None:
            return self.validator(candidate, snapshot, groups, now)

        problems = list(candidate.problems) + [str(v) for v in candidate.preview.violations]

        if not candidate.changes and not problems:
            problems.append("The replan made no change.")

        keep = protected_ids(candidate.preview)
        kinds = {g.kind for g in groups if g.kind != "delay"}
        rest = actionable(analyse(candidate.preview.itinerary, snapshot, now))

        for impact in rest:
            if impact.kind in kinds and impact.poi_id not in keep:
                problems.append(f"{impact.name or impact.poi_id} would be affected: {impact.detail}")

        return problems

    def make_proposal(self, stored: StoredItinerary, groups: list[ImpactGroup], candidate: Candidate,
                      sig: str, now: datetime, region_names: set[str], scored: Optional[dict] = None) -> dict:
        impacts: list[Impact] = [i for g in groups for i in g.impacts]
        arrivals = {
            v.poi.id: v.arrival_time
            for r in stored.itinerary.daily_routes.values() for v in r.visits
        }
        first = min((arrivals[i.poi_id] for i in impacts if i.poi_id in arrivals), default=None)
        # at least PROPOSAL_MIN_MINUTES to decide (spec 9: a stop whose planned time has passed, as when the car runs
        # off the timetable, expired the proposal before the app ever saw it)
        if first is not None:
            first = max(first, now + timedelta(minutes=PROPOSAL_MIN_MINUTES))
        text, source, rejected = explain(groups, candidate.changes, candidate.delta, all_names=region_names, llm=self.llm)
        kind = groups[0].kind
        lead = groups[0]
        if kind in ("closure", "delay"):
            reason = lead.impacts[0].detail
        else:
            worst = max((i.detail for i in lead.impacts), key=lambda d: d)
            chance = worst[worst.find("("):] if "(" in worst else ""
            noun = {"rain": "Rain", "fog": "Low visibility", "peak": "Crowds"}.get(kind, kind)
            reason = f"{noun} forecast {window_text(lead.window)} {chance}".strip()
        summary = f"Accepted proposal: {reason}"
        preview = candidate.preview
        preview.summary = summary

        if scored is not None:
            text = f"{text.rstrip()} Why now: {scored['decision_reason']}"

        return {
            "benefit": None if scored is None else scored["benefit"],
            "cost": None if scored is None else scored["cost"],
            "decision_reason": None if scored is None else scored["decision_reason"],
            "id": f"p_{new_id()}",
            "itinerary_id": stored.itinerary_id,
            "base_version": stored.version,
            "status": "pending",
            "source": SOURCE_BY_KIND[kind],
            "severity": severity_of(impacts),
            "created_at": _iso(now),
            "expires_at": _iso(first),
            "decided_at": None,
            "signature": sig,
            "reason": reason,
            "impacts": [i.as_dict() for i in impacts],
            "changes": candidate.changes,
            "delta": candidate.delta,
            "warnings": candidate.warnings,
            "explanation": text,
            "explanation_source": source,
            "explanation_rejected": rejected,
            "preview": payload_to_dict(preview),
        }

    def save_proposal(self, proposal: dict, now: datetime) -> None:
        for older in self.store.list_proposals(proposal["itinerary_id"], "pending"):
            older["status"], older["decided_at"] = "superseded", _iso(now)
            self.store.update_proposal(older)

        self.store.add_proposal(proposal)

    def region_names(self, region: str) -> set[str]:
        return {row.get("name", "") for row in self.planner._load_pois(region)}

    # decisions

    def preview_of(self, proposal: dict) -> StoredItinerary:
        head = self.repository.get(proposal["itinerary_id"])
        return from_dicts(proposal["preview"], assets_to_dict(head))

    def accept(self, proposal_id: str, base_version: int, now: Optional[datetime] = None) -> StoredItinerary:
        now = now or config.local_now()
        proposal = self.store.get_proposal(proposal_id)
        self.refresh(proposal["itinerary_id"], now)
        proposal = self.store.get_proposal(proposal_id)
        head = self.repository.head(proposal["itinerary_id"])

        if base_version != head:
            raise VersionConflict(proposal["itinerary_id"], base_version, head)

        if proposal["status"] != "pending":
            raise ProposalStateError(proposal_id, proposal["status"])

        stored = self.preview_of(proposal)
        stored.version = head
        summary = proposal["preview"].get("summary") or f"Accepted proposal: {proposal['reason']}"
        self.repository.save(stored, source="monitor", summary=summary)
        proposal["status"], proposal["decided_at"] = "accepted", _iso(now)
        self.store.update_proposal(proposal)
        return stored

    def decline(self, proposal_id: str, note: str = "", now: Optional[datetime] = None) -> dict:
        now = now or config.local_now()
        proposal = self.store.get_proposal(proposal_id)
        self.refresh(proposal["itinerary_id"], now)
        proposal = self.store.get_proposal(proposal_id)

        if proposal["status"] != "pending":
            raise ProposalStateError(proposal_id, proposal["status"])

        proposal["status"], proposal["decided_at"], proposal["note"] = "declined", _iso(now), note
        self.store.update_proposal(proposal)
        return proposal

    def proposals(self, itinerary_id: Optional[str], status: Optional[str], now: Optional[datetime] = None) -> list[dict]:
        now = now or config.local_now()

        if itinerary_id is not None:
            self.refresh(itinerary_id, now)

        return self.store.list_proposals(itinerary_id, status)

    # closures

    def add_closure(self, region: str, poi_id: str, from_ts: datetime, to_ts: datetime, reason: str,
                    source: str = "manual") -> dict:
        if poi_id not in {row["poi_id"] for row in self.planner._load_pois(region)}:
            raise ValueError(f"{poi_id} is not a verified place in {region}.")

        if from_ts >= to_ts:
            raise ValueError("A closure must end after it starts.")

        closure = {"id": f"c_{new_id()}", "region": region, "poi_id": poi_id, "from_ts": _iso(from_ts),
                   "to_ts": _iso(to_ts), "reason": reason, "source": source}
        self.store.add_closure(closure)
        return closure
