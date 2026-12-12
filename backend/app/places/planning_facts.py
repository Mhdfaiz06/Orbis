"""PlanningFacts: what the recommender and scheduler use from place data (spec 11, section 8), through the existing
interfaces (the POI dicts of data/<region>_pois.json); nothing about the algorithms changes.

- Opening hours -> time windows and open days. When Google's hours and our data's disagree, the stricter window wins
  (later opening, earlier closing, only days both say are open) and the conflict is logged. Hours that are not fresh
  Google hours ("unverified": OpenStreetMap, Wikidata, stale Google) close PLACES_HOURS_MARGIN_MIN (30) minutes early
  in the plan. Places never looked up keep their data-file hours unchanged (no facts record: no new margin).
- Business status: CLOSED_PERMANENTLY is excluded from candidates (and existing plans get a closure proposal from
  the monitor); CLOSED_TEMPORARILY is excluded from new plans too, because Google gives no reopening date.
- Rating + count -> a small ranking bonus from the Bayesian-smoothed rating (v*R + m*C) / (v + m), C = mean rating of
  the pool, m = PLACES_RATING_M (50): bonus = PLACES_RATING_WEIGHT (0.5) x (smoothed - C), on the 0-10 recommender
  score. No rating means no bonus (neutral, not penalised).
- Price level: not used (cut, spec 11 cut order).
- Visit duration: ours (Google has no visit-duration or popular-times data; our crowd model is kept).
"""

from __future__ import annotations

import logging
import os
from collections import Counter
from dataclasses import asdict, dataclass, field
from typing import Iterable, Optional

from .facts import DAYS, PlaceFacts

logger = logging.getLogger(__name__)


def _env_float(name: str, default: float) -> float:
    try:
        return float((os.getenv(name) or "").strip() or default)
    except ValueError:
        return default


@dataclass
class PlanningFacts:
    poi_id: str
    windows: Optional[list[list[str]]] = None     # [["09:00", "17:00"]] for the scheduler, None = keep ours
    closed_weekdays: Optional[list[int]] = None  # 0 = Monday
    hours_source: Optional[str] = None
    hours_verified: bool = False
    hours_fetched_at: Optional[str] = None
    status: Optional[str] = None
    status_source: Optional[str] = None
    rating: Optional[float] = None
    rating_count: Optional[int] = None
    price_level: Optional[str] = None
    excluded: Optional[str] = None               # closed_permanently | closed_temporarily
    tags: list[str] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def _minutes(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def _hhmm(minutes: int) -> str:
    minutes = max(0, min(minutes, 24 * 60))
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def week_windows(hours: dict) -> tuple[list[list[str]], list[int]]:
    """Weekly periods -> (the windows of the most common open day, closed weekdays). Overnight periods end at 24:00."""
    by_day: dict[int, list[tuple[str, str]]] = {}
    for p in hours.get("periods") or []:
        if p.get("day") not in DAYS:
            continue
        close = p["close"] if p["close"] > p["open"] or p["close"] == "24:00" else "24:00"
        by_day.setdefault(DAYS.index(p["day"]), []).append((p["open"], close))
    if not by_day:
        return [], []
    common = Counter(tuple(sorted(w)) for w in by_day.values()).most_common(1)[0][0]
    return [list(w) for w in common], [d for d in range(7) if d not in by_day]


def stricter(a: list[list[str]], b: list[list[str]]) -> list[list[str]]:
    """The overlap of two window lists (later opening, earlier closing); empty when they never overlap."""
    out = []
    for o1, c1 in a:
        for o2, c2 in b:
            start, end = max(_minutes(o1), _minutes(o2)), min(_minutes(c1), _minutes(c2))
            if end > start:
                out.append([_hhmm(start), _hhmm(end)])
    return out


def with_margin(windows: list[list[str]], margin_min: int) -> list[list[str]]:
    """Close `margin_min` earlier, never below one hour of opening."""
    out = []
    for o, c in windows:
        end = max(_minutes(o) + 60, _minutes(c) - margin_min)
        out.append([o, _hhmm(min(end, _minutes(c)))])
    return out


def planning_facts(facts: PlaceFacts, base: dict, margin_min: Optional[int] = None) -> PlanningFacts:
    margin = int(margin_min if margin_min is not None else _env_float("PLACES_HOURS_MARGIN_MIN", 30))
    pf = PlanningFacts(poi_id=facts.poi_id)
    hours = facts.fields.get("opening_hours")
    if hours is not None and hours.source != "data_file":
        windows, closed = week_windows(hours.value)
        if windows:
            pf.hours_source, pf.hours_fetched_at = hours.source, hours.fetched_at
            pf.hours_verified = hours.source == "google" and not hours.stale
            ours = base.get("opening_windows")
            if ours:
                strict = stricter(windows, ours)
                if strict and strict != windows:
                    pf.conflicts.append(f"hours: {hours.source} {windows} vs data file {ours}; using {strict}")
                    logger.info("place %s hours conflict: %s vs %s, using %s", facts.poi_id, windows, ours, strict)
                    windows = strict
                closed = sorted(set(closed) | {int(d) for d in base.get("closed_weekdays") or []})
            if not pf.hours_verified:
                windows = with_margin(windows, margin)
                pf.tags.append("unverified")
            pf.windows, pf.closed_weekdays = windows, closed
    status = facts.fields.get("status")
    if status is not None:
        pf.status, pf.status_source = status.value, status.source
        if status.value == "CLOSED_PERMANENTLY":
            pf.excluded = "closed_permanently"
        elif status.value == "CLOSED_TEMPORARILY":
            pf.excluded = "closed_temporarily"
    if facts.get("rating") is not None:
        pf.rating = float(facts.get("rating"))
        pf.rating_count = int(facts.get("rating_count") or 0)
    pf.price_level = facts.get("price_level")
    return pf


def smoothed_rating(rating: float, count: int, pool_mean: float, m: float) -> float:
    """Bayesian average: few ratings pull towards the pool mean."""
    return (count * rating + m * pool_mean) / (count + m)


def rating_bonuses(facts: Iterable[PlanningFacts], m: Optional[float] = None,
                   weight: Optional[float] = None) -> dict[str, float]:
    m = m if m is not None else _env_float("PLACES_RATING_M", 50)
    weight = weight if weight is not None else _env_float("PLACES_RATING_WEIGHT", 0.5)
    rated = [f for f in facts if f.rating is not None]
    if not rated:
        return {}
    mean = sum(f.rating for f in rated) / len(rated)
    return {f.poi_id: round(weight * (smoothed_rating(f.rating, f.rating_count or 0, mean, m) - mean), 4) for f in rated}


def apply_to_pois(pois: list[dict], facts: dict[str, PlanningFacts]) -> tuple[list[dict], dict[str, str]]:
    """New POI dicts with the facts applied, and the excluded ids with their reason. Inputs are not changed."""
    bonus = rating_bonuses(facts.values())
    out, excluded = [], {}
    for poi in pois:
        pf = facts.get(poi["poi_id"])
        if pf is None:
            out.append(poi)
            continue
        if pf.excluded:
            excluded[poi["poi_id"]] = pf.excluded
            continue
        new = dict(poi)
        if pf.windows:
            new["opening_windows"] = [list(w) for w in pf.windows]
            new["closed_weekdays"] = list(pf.closed_weekdays or [])
        if poi["poi_id"] in bonus:
            new["rating_bonus"] = bonus[poi["poi_id"]]
        out.append(new)
    return out, excluded


def snapshot(pf: PlanningFacts) -> dict:
    """What a plan stores per stop (place_data): the facts used, with source and fetched_at."""
    return {"hours": pf.windows, "closed_weekdays": pf.closed_weekdays, "hours_source": pf.hours_source,
            "hours_verified": pf.hours_verified, "fetched_at": pf.hours_fetched_at, "status": pf.status,
            "status_source": pf.status_source, "rating": pf.rating, "rating_count": pf.rating_count,
            "tags": list(pf.tags)}
