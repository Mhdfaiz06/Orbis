"""Why each stop is in the plan (spec 16 section 2.3): fixed templates filled from the facts that chose it.

Every reason is built only from data the planner used (interest shares, the must-visit list, the crowd profile at
the planned time, the day's windows, rain windows, leg minutes, entry cost). Nothing comes from a language model,
so a reason cannot claim something untrue; tests/backend/test_reasons.py checks each one against its source.
"""

from __future__ import annotations

from datetime import datetime, time
from typing import Callable, Optional

from .interests import BY_KEY
from .models import Visit, WeatherCondition

MAX_REASONS = 4

ORDER = ("must_visit", "interest", "crowd", "weather", "window", "members", "pace", "on_the_way", "budget",
         "recommended")

TEMPLATES = {
    "must_visit": "You asked for this place",
    "interest": "Since you like {label} ({percent}%)",
    "interest_estimated": "Since you like {label} ({percent}%, matched by name)",
    "crowd_quiet": "Quiet at {at} (usually busy at {busy})",
    "crowd_low": "Usually quiet at {at}",
    "weather": "Indoor, dry spot for the rain at {start}-{end}",
    "window": "Fits your {start}-{end} window",
    "members_short": "Short drive ({minutes} min) for the {who}",
    "members_step_free": "Step-free access",
    "pace_relaxed": "Relaxed pace: longer stay ({minutes} min)",
    "pace_fast": "Fast pace: shorter stay ({minutes} min)",
    "on_the_way": "On the way: {minutes} min from the last stop",
    "budget": "Free entry",
    "recommended": "Ranked for your trip by the recommender",
}

WET = {WeatherCondition.RAIN, WeatherCondition.HEAVY_RAIN, WeatherCondition.STORM}
SHORT_LEG_MINUTES = 35
ON_THE_WAY_MINUTES = 10


def _hhmm(t) -> str:
    return t.strftime("%H:%M")


def build(
    visit: Visit,
    previous: Optional[Visit],
    *,
    poi_row: dict,
    share_by_key: dict[str, float],
    primary: Optional[str],
    must_visit: bool,
    windows: list[tuple[time, time]],
    custom_windows: bool,
    weather_windows: list[tuple[time, time, WeatherCondition]],
    crowd_at: Optional[Callable[[datetime], Optional[dict]]] = None,
    busiest: Optional[tuple[str, str]] = None,
    short_legs_for: Optional[str] = None,
    step_free_needed: bool = False,
    pace: str = "moderate",
    entry_cost_known: bool = False,
) -> list[dict]:
    """Reasons for one visit, most important first, at most four. `busiest`: (level, "HH:MM") of the day's busiest
    open hour for this place, when there is crowd data."""
    out: list[dict] = []

    if must_visit:
        out.append({"kind": "must_visit", "text": TEMPLATES["must_visit"]})

    if primary is not None and primary in share_by_key:
        interest = BY_KEY[primary]
        key = "interest_estimated" if interest.estimated else "interest"
        percent = round(share_by_key[primary] * 100)
        out.append({"kind": "interest", "text": TEMPLATES[key].format(label=interest.label.lower(), percent=percent),
                    "weight": percent})

    if crowd_at is not None:
        here = crowd_at(visit.arrival_time)
        if here is not None and here.get("level") == "low":
            source = here.get("source", "estimate")
            if busiest is not None and busiest[0] == "high":
                text = TEMPLATES["crowd_quiet"].format(at=_hhmm(visit.arrival_time), busy=busiest[1])
            else:
                text = TEMPLATES["crowd_low"].format(at=_hhmm(visit.arrival_time))
            if source == "estimate":
                text += " (crowd data estimated)"
            out.append({"kind": "crowd", "text": text})

    if visit.poi.indoor:
        for start, end, condition in weather_windows:
            if condition in WET and visit.arrival_time.time() < end and visit.departure_time.time() > start:
                out.append({"kind": "weather", "text": TEMPLATES["weather"].format(start=_hhmm(start), end=_hhmm(end))})
                break

    if custom_windows:
        for start, end in windows:
            if start <= visit.arrival_time.time() and visit.departure_time.time() <= end:
                out.append({"kind": "window", "text": TEMPLATES["window"].format(start=_hhmm(start), end=_hhmm(end))})
                break

    if short_legs_for and 0 < visit.travel_time_from_previous <= SHORT_LEG_MINUTES:
        out.append({"kind": "members", "text": TEMPLATES["members_short"].format(
            minutes=visit.travel_time_from_previous, who=short_legs_for)})
    elif step_free_needed and visit.poi.wheelchair_accessible is True:
        out.append({"kind": "members", "text": TEMPLATES["members_step_free"]})

    if pace in ("relaxed", "fast"):
        out.append({"kind": "pace", "text": TEMPLATES[f"pace_{pace}"].format(minutes=visit.visit_duration())})

    if previous is not None and 0 < visit.travel_time_from_previous <= ON_THE_WAY_MINUTES:
        out.append({"kind": "on_the_way", "text": TEMPLATES["on_the_way"].format(
            minutes=visit.travel_time_from_previous)})

    if entry_cost_known and visit.poi.entry_cost == 0:
        out.append({"kind": "budget", "text": TEMPLATES["budget"]})

    if not out:  # it is in the plan because the recommender ranked it for this trip
        out.append({"kind": "recommended", "text": TEMPLATES["recommended"]})

    out.sort(key=lambda r: ORDER.index(r["kind"]))
    return out[:MAX_REASONS]
