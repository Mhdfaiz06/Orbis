"""Impact rules (V1_FEATURES.md F3): which planned stops a change in conditions touches, and how badly.

Ported from the standalone LangGraph prototype by Lakshmi Krishna V R (origin/lakshmi-new, agentic_ai/agents.py):
her impact_analyzer matched closures to activities by location name; here impacts match by poi_id and time
window, cover rain, fog, closure, delay and peak, and carry a severity. Pure functions, no LangGraph needed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Optional

from ..conditions.data import meta_from_scheduler_poi, seasonal_closure_on
from ..conditions.evaluate import crowd_level
from ..conditions.models import Calendar, Forecast, HourForecast
from ..scheduling.models import Disruption, Itinerary, Visit, VisitStatus, WeatherCondition
from . import config

KINDS = ("rain", "fog", "closure", "delay", "peak")
SEVERITY_ORDER = {"low": 0, "medium": 1, "high": 2}
SOURCE_BY_KIND = {
    "rain": "monitor_rain",
    "fog": "monitor_fog",
    "closure": "monitor_closure",
    "delay": "user_delay",
    "peak": "monitor_peak",
}


@dataclass
class Impact:
    kind: str
    poi_id: str
    day: int
    severity: str
    detail: str
    window: tuple[datetime, datetime]
    name: str = ""

    def as_dict(self) -> dict:
        return {"poi_id": self.poi_id, "day": self.day, "kind": self.kind, "detail": self.detail}


@dataclass
class ConditionSnapshot:
    """Everything analyse() looks at, gathered once per check (forecast, closures, condition data)."""

    forecast: Forecast
    calendar: Calendar = field(default_factory=Calendar)
    metas: dict[str, dict] = field(default_factory=dict)       # poi_id -> conditions.data.poi_meta
    defaults: dict = field(default_factory=lambda: {"categories": {}})
    closures: list[dict] = field(default_factory=list)         # manual: {id, poi_id, from_ts, to_ts, reason, source}
    delay: Optional[dict] = None                               # {day, minutes, from_time: "HH:MM"}
    lookahead_hours: Optional[int] = None                      # None: MONITOR_LOOKAHEAD_HOURS


@dataclass
class ImpactGroup:
    """Impacts handled by one replan: same day and kind (closures: one group per place)."""

    day: int
    kind: str
    impacts: list[Impact]
    window: tuple[datetime, datetime]

    @property
    def poi_ids(self) -> list[str]:
        return [i.poi_id for i in self.impacts]


def _wet(hour: HourForecast) -> bool:
    by_amount = hour.mm is not None and hour.mm >= config.rain_mm()
    by_chance = hour.pop is not None and hour.pop / 100 >= config.rain_pop()
    return by_amount or by_chance


def _overlapping(forecast: Forecast, start: datetime, end: datetime) -> list[HourForecast]:
    return [h for h in forecast.hours if h.at < end and start < h.at + timedelta(hours=1)]


def _meta(visit: Visit, snapshot: ConditionSnapshot) -> dict:
    meta = snapshot.metas.get(visit.poi.id)

    if meta is None:
        meta = meta_from_scheduler_poi(visit.poi, snapshot.defaults)
        snapshot.metas[visit.poi.id] = meta

    return meta


def _ts(value) -> datetime:
    return value if isinstance(value, datetime) else datetime.fromisoformat(str(value))


def _rain(visit: Visit, day: int, meta: dict, forecast: Forecast) -> Optional[Impact]:
    if not meta.get("outdoor") or meta.get("indoor") or meta.get("rain") != "avoid":
        return None

    wet = [h for h in _overlapping(forecast, visit.arrival_time, visit.departure_time) if _wet(h)]

    if not wet:
        return None

    start, end = wet[0].at, wet[-1].at + timedelta(hours=1)
    pop = max((h.pop or 0) for h in wet)
    mm = max((h.mm or 0.0) for h in wet)
    severity = "high" if mm >= config.SEVERE_RAIN_MM else "medium"
    detail = f"Rain likely {start:%H:%M}-{end:%H:%M} ({pop:.0f}%, up to {mm:.1f} mm/h)"
    return Impact("rain", visit.poi.id, day, severity, detail, (start, end), visit.poi.name)


def _fog(visit: Visit, day: int, meta: dict, forecast: Forecast) -> Optional[Impact]:
    if not meta.get("fog_sensitive"):
        return None

    foggy = [
        h for h in _overlapping(forecast, visit.arrival_time, visit.departure_time)
        if h.visibility_m is not None and h.visibility_m < config.fog_visibility_m()
    ]

    if not foggy:
        return None

    start, end = foggy[0].at, foggy[-1].at + timedelta(hours=1)
    least = min(h.visibility_m for h in foggy)
    detail = f"Low visibility {start:%H:%M}-{end:%H:%M} (down to {least:.0f} m)"
    return Impact("fog", visit.poi.id, day, "medium", detail, (start, end), visit.poi.name)


def _closure(visit: Visit, day: int, meta: dict, snapshot: ConditionSnapshot) -> Optional[Impact]:
    start, end = visit.arrival_time, visit.departure_time
    manual = [c for c in snapshot.closures if c["poi_id"] == visit.poi.id] + list(meta.get("closures", []))

    for closure in manual:
        lo, hi = _ts(closure["from_ts"]), _ts(closure["to_ts"])

        if lo < end and start < hi:
            reason = closure.get("reason") or "Closed"
            return Impact("closure", visit.poi.id, day, "high", f"{reason} ({closure.get('source', 'manual')})",
                          (max(lo, start), min(hi, end)), visit.poi.name)

    seasonal = seasonal_closure_on(meta, start.date())

    if seasonal:
        detail = f"Closed {seasonal['from']} to {seasonal['to']}"
        detail += f": {seasonal['reason']}" if seasonal.get("reason") else ""
        return Impact("closure", visit.poi.id, day, "high", detail, (start, end), visit.poi.name)

    return None


def _peak(visit: Visit, day: int, meta: dict, calendar: Calendar) -> Optional[Impact]:
    busy = crowd_level(meta, visit.arrival_time, calendar)

    if not busy or busy["level"] != "high":
        return None

    weekday = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")[visit.arrival_time.weekday()]
    windows = meta.get("opening_hours", {}).get(weekday, [])
    day_date = visit.arrival_time.date()

    for opens, closes in windows:
        at = datetime.combine(day_date, time.fromisoformat(opens))
        last = datetime.combine(day_date, time.fromisoformat(closes))

        while at < last:
            level = crowd_level(meta, at, calendar)

            if level is not None and level["level"] != "high":
                detail = f"Usually busy {busy['from']}-{busy['to']}; quieter around {at:%H:%M} ({busy.get('source', 'estimate')})"
                return Impact("peak", visit.poi.id, day, "low", detail, (visit.arrival_time, visit.departure_time), visit.poi.name)

            at += timedelta(hours=1)

    return None


def _delay_impacts(itinerary: Itinerary, delay: dict, now: datetime) -> list[Impact]:
    day = delay["day"]
    route = itinerary.daily_routes.get(day)

    if route is None:
        return []

    day_date = itinerary.trip_request.start_date + timedelta(days=day - 1)
    since = datetime.combine(day_date, time.fromisoformat(delay["from_time"]))
    minutes = delay["minutes"]
    end = datetime.combine(day_date, itinerary.trip_request.daily_end_time)

    return [
        Impact("delay", v.poi.id, day, "medium", f"Running {minutes} min late from {since:%H:%M}", (since, end), v.poi.name)
        for v in route.visits
        if v.status not in (VisitStatus.COMPLETED, VisitStatus.SKIPPED) and v.departure_time > since
    ]


def analyse(itinerary: Itinerary, snapshot: ConditionSnapshot, now: datetime,
            lookahead_hours: Optional[int] = None) -> list[Impact]:
    """Impacts on future, not-yet-done stops starting within the look-ahead window, in visit order."""

    if lookahead_hours is None:
        lookahead_hours = snapshot.lookahead_hours if snapshot.lookahead_hours is not None else config.lookahead_hours()

    horizon = now + timedelta(hours=lookahead_hours)
    impacts: list[Impact] = []

    for day, route in sorted(itinerary.daily_routes.items()):
        for visit in route.visits:
            if visit.status in (VisitStatus.COMPLETED, VisitStatus.SKIPPED):
                continue

            if visit.departure_time <= now or visit.arrival_time >= horizon:
                continue

            meta = _meta(visit, snapshot)
            closure = _closure(visit, day, meta, snapshot)

            if closure:
                impacts.append(closure)
                continue  # a closed place needs no weather advice

            # the weather at this stop (Simulation: located events over this place only, spec 9)
            here = snapshot.forecast.at_point(visit.poi.location.latitude, visit.poi.location.longitude)
            for found in (_rain(visit, day, meta, here), _fog(visit, day, meta, here),
                          _peak(visit, day, meta, snapshot.calendar)):
                if found:
                    impacts.append(found)

    if snapshot.delay:
        impacts += _delay_impacts(itinerary, snapshot.delay, now)

    # Rain over two or more stops on the same day is high severity (F3).
    rainy_days: dict[int, int] = {}

    for impact in impacts:
        if impact.kind == "rain":
            rainy_days[impact.day] = rainy_days.get(impact.day, 0) + 1

    for impact in impacts:
        if impact.kind == "rain" and rainy_days[impact.day] >= 2:
            impact.severity = "high"

    return impacts


def actionable(impacts: list[Impact], include_peak: Optional[bool] = None) -> list[Impact]:
    """Medium and high impacts; peak (low) only when the user enabled peak proposals."""

    peak = config.propose_peak() if include_peak is None else include_peak
    return [i for i in impacts if SEVERITY_ORDER[i.severity] >= 1 or (i.kind == "peak" and peak)]


def group_impacts(impacts: list[Impact]) -> list[ImpactGroup]:
    groups: dict[tuple, ImpactGroup] = {}

    for impact in impacts:
        key = (impact.day, impact.kind, impact.poi_id if impact.kind == "closure" else "")
        group = groups.get(key)

        if group is None:
            groups[key] = ImpactGroup(impact.day, impact.kind, [impact], impact.window)
        else:
            group.impacts.append(impact)
            group.window = (min(group.window[0], impact.window[0]), max(group.window[1], impact.window[1]))

    return sorted(groups.values(), key=lambda g: (g.day, g.window[0], g.kind))


def signature(groups: list[ImpactGroup]) -> str:
    """Stable id of 'the same impact', for de-duplication: kind, day, places and hours."""

    parts = [
        f"{g.kind}:day{g.day}:{','.join(sorted(g.poi_ids))}:{g.window[0]:%H}-{g.window[1]:%H}"
        for g in groups
    ]
    return "|".join(sorted(parts))


def severity_of(impacts: list[Impact]) -> str:
    return max((i.severity for i in impacts), key=SEVERITY_ORDER.__getitem__, default="low")


def to_disruptions(impacts: list[Impact]) -> list[Disruption]:
    """The scheduler's Disruption for each impact group (same order as group_impacts)."""

    disruptions = []

    for group in group_impacts(impacts):
        start, end = group.window
        disruptions.append(Disruption(
            reason=f"{group.kind} {start:%H:%M}-{end:%H:%M}",
            affected_poi_ids=group.poi_ids,
            current_time=start,
            new_weather=WeatherCondition.RAIN if group.kind == "rain" else None,
            description=f"day {group.day}: " + "; ".join(i.detail for i in group.impacts),
            delay_minutes=None,
        ))

    return disruptions


def window_text(window: tuple[datetime, datetime]) -> str:
    start, end = window
    return f"{start:%a} {start:%H:%M}-{end:%H:%M}"


def trip_dates(itinerary: Itinerary) -> list[date]:
    return [itinerary.trip_request.start_date + timedelta(days=d - 1) for d in sorted(itinerary.daily_routes)]
