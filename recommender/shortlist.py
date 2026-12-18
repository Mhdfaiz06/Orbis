from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass, field
from typing import Optional
from datetime import date, datetime, timedelta

from .canned import _category_score, _interest_score, _interest_tokens
from .gem import (  # noqa: I001
    _baseline_once,
    month_baseline_hazard,
    _lookup_signal,
    load_gem_config,
    load_signal_index,
    parse_trip_month,
    score_candidate_gem,
    summarize_place_stats,
)
from .scoring import calculate_fit_score
from .weather_scoring import calculate_weather_score


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)

    if raw is None or raw.strip() == "":
        return default

    try:
        return int(raw)
    except ValueError as e:
        raise ValueError(f"{name} must be an integer, got '{raw}'.") from e


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)

    if raw is None or raw.strip() == "":
        return default

    try:
        return float(raw)
    except ValueError as e:
        raise ValueError(f"{name} must be a number, got '{raw}'.") from e


SHORTLIST_MAX = _env_int("SHORTLIST_MAX", 50)
SHORTLIST_MIN = _env_int("SHORTLIST_MIN", 40)

SHORTLIST_CATEGORY_CAP = _env_int("SHORTLIST_CATEGORY_CAP", 12)
SHORTLIST_REQUESTED_CATEGORY_CAP = _env_int("SHORTLIST_REQUESTED_CATEGORY_CAP", 25)
SHORTLIST_WORSHIP_CAP = _env_int("SHORTLIST_WORSHIP_CAP", 3)

SHORTLIST_TOPUP_MAX = _env_int("SHORTLIST_TOPUP_MAX", 5)

SHORTLIST_INDOOR_RESERVE = _env_int("SHORTLIST_INDOOR_RESERVE", 4)

SHORTLIST_MAX_DISTANCE_KM = _env_float("SHORTLIST_MAX_DISTANCE_KM", 40.0)
SHORTLIST_DISTANCE_DECAY_KM = _env_float("SHORTLIST_DISTANCE_DECAY_KM", 15.0)

SHORTLIST_SAME_NAME_RADIUS_KM = _env_float("SHORTLIST_SAME_NAME_RADIUS_KM", 3.0)

DEFAULT_OPENING = ("09:00", "18:00")

REGION_CENTRES = {
    "munnar": (10.0889, 77.0595),
}

RELIGIOUS_INTERESTS = {
    "religious", "spiritual", "heritage", "culture", "temple", "church",
    "mosque", "pilgrimage", "worship",
}
RELIGIOUS_CATEGORIES = {"religious", "historical"}

WORSHIP_CATEGORY = "religious"

_RESERVE_CATEGORY_ORDER = {"museum": 0, "shopping": 1}

MAX_RELEVANCE = 5


@dataclass
class Shortlist:
    pois: list[dict]
    reserve_ids: list[str]
    stats: dict = field(default_factory=dict)
    relevance: dict[str, float] = field(default_factory=dict)
    gem_scores: dict[str, float] = field(default_factory=dict)
    facts: dict[str, dict] = field(default_factory=dict)


def normalise_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", name.lower()).strip()


def haversine_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(h))


def trip_centre(user_preferences: dict, pois: list[dict]) -> tuple[float, float]:
    key = normalise_name(user_preferences.get("destination", "")).replace(" ", "_")

    if key in REGION_CENTRES:
        return REGION_CENTRES[key]

    lats = sorted(p["latitude"] for p in pois)
    lons = sorted(p["longitude"] for p in pois)
    return lats[len(lats) // 2], lons[len(lons) // 2]


def wants_worship(user_preferences: dict) -> bool:
    tokens = _interest_tokens(user_preferences.get("interests", []))
    categories = set(user_preferences.get("preferred_categories", []))
    return bool(tokens & RELIGIOUS_INTERESTS or categories & RELIGIOUS_CATEGORIES)


def _minutes(hhmm: str) -> int:
    if hhmm == "24:00":  # "open until midnight" in place facts (places/planning_facts.py)
        return 24 * 60
    t = datetime.strptime(hhmm, "%H:%M")
    return t.hour * 60 + t.minute


def _trip_weekdays(user_preferences: dict) -> set[int]:
    start = date.fromisoformat(user_preferences["start_date"])
    return {(start + timedelta(days=i)).weekday() for i in range(user_preferences["number_of_days"])}


def _in_yearly_range(day: date, start: str, end: str) -> bool:
    if len(start) == 10 and len(end) == 10:
        return date.fromisoformat(start) <= day <= date.fromisoformat(end)

    here = (day.month, day.day)
    lo = tuple(int(x) for x in start.split("-"))
    hi = tuple(int(x) for x in end.split("-"))
    return lo <= here <= hi if lo <= hi else (here >= lo or here <= hi)


def _closure_on_day(day: date, closures: list[dict]) -> Optional[dict]:
    for closure in closures:
        if _in_yearly_range(day, closure["from"], closure["to"]):
            return closure
    return None


def seasonal_closure_reason(poi: dict, user_preferences: dict) -> Optional[str]:
    """Why seasonal closures rule the place out for every trip day, or None if at least one trip day is open."""

    start = date.fromisoformat(user_preferences["start_date"])
    days = [start + timedelta(days=i) for i in range(max(1, user_preferences["number_of_days"]))]
    closures = poi.get("seasonal_closures", [])
    if not closures:
        return None

    hits = [_closure_on_day(d, closures) for d in days]
    if all(hits):
        closure = hits[0]
        reason = f" ({closure['reason']})" if closure.get("reason") else ""
        return f"Closed {closure['from']} to {closure['to']}{reason}, on {days[0].isoformat()}"

    return None


def trip_day_fit(poi: dict, user_preferences: dict) -> tuple[bool, Optional[str]]:
    """(fits, reason): fits_trip_days plus the reason when it does not, for search results."""

    closure = seasonal_closure_reason(poi, user_preferences)

    if closure:
        return False, closure

    start = date.fromisoformat(user_preferences["start_date"])
    days = [start + timedelta(days=i) for i in range(max(1, user_preferences["number_of_days"]))]
    closures = poi.get("seasonal_closures", [])
    closed_weekdays = set(poi.get("closed_weekdays", []))

    if all(_closure_on_day(d, closures) is not None or d.weekday() in closed_weekdays for d in days):
        return False, "Closed on every day of the trip"

    if not _fits_daily_window(poi, user_preferences):
        return False, "Not open long enough inside your daily hours"

    return True, None


def fits_trip_days(poi: dict, user_preferences: dict) -> bool:
    """Open on at least one trip day, for at least the visit duration inside the daily window."""

    return trip_day_fit(poi, user_preferences)[0]


def _fits_daily_window(poi: dict, user_preferences: dict) -> bool:
    day_start = _minutes(user_preferences["daily_start_time"])
    day_end = _minutes(user_preferences["daily_end_time"])

    for start, end in poi.get("opening_windows") or [DEFAULT_OPENING]:
        overlap = min(day_end, _minutes(end)) - max(day_start, _minutes(start))

        if overlap >= poi["visit_duration_minutes"]:
            return True

    return False


def has_real_description(poi: dict) -> bool:
    """False for None, empty descriptions, or placeholder 'Name (category label).'"""

    description = (poi.get("description") or "").strip()

    if not description:
        return False

    name = (poi.get("name") or "").strip()
    if not name:
        return True

    return not re.fullmatch(re.escape(name) + r"\s*\([^)]*\)\.?", description, re.IGNORECASE)


def popularity(poi: dict) -> int:
    """0-3: has a Wikidata id, a real description, a curated override."""

    return (
        int(bool(poi.get("wikidata_id")))
        + int(has_real_description(poi))
        + int(bool(poi.get("override_source")))
    )


def _is_must_visit(poi: dict, must_visit: set[str]) -> bool:
    return poi["poi_id"] in must_visit or poi["name"] in must_visit


def _same_place(a: dict, b: dict) -> bool:
    na, nb = normalise_name(a["name"]), normalise_name(b["name"])

    if na == nb:
        return True

    shorter, longer = sorted((na, nb), key=len)

    return (
        longer.startswith(shorter + " ")
        and haversine_km((a["latitude"], a["longitude"]), (b["latitude"], b["longitude"]))
        <= SHORTLIST_SAME_NAME_RADIUS_KM
    )


class _SamePlaceIndex:
    """`_same_place` against many places without comparing every pair (a district has thousands of places): exact
    normalised names in one map, word prefixes in another; the distance rule is the same."""

    def __init__(self) -> None:
        self.exact: dict[str, list[dict]] = {}
        self.prefix: dict[str, list[tuple[str, dict]]] = {}

    def add(self, poi: dict) -> None:
        name = normalise_name(poi["name"])
        self.exact.setdefault(name, []).append(poi)
        words = name.split(" ")
        for i in range(1, len(words)):
            self.prefix.setdefault(" ".join(words[:i]), []).append((name, poi))

    def matches(self, poi: dict) -> bool:
        name = normalise_name(poi["name"])
        if name in self.exact:
            return True
        here = (poi["latitude"], poi["longitude"])
        # a kept name that starts with this one plus a space
        for longer, other in self.prefix.get(name, ()):
            if longer.startswith(name + " ") and haversine_km(here, (other["latitude"], other["longitude"])) <= SHORTLIST_SAME_NAME_RADIUS_KM:
                return True
        # a kept name that this one starts with
        words = name.split(" ")
        for i in range(1, len(words)):
            shorter = " ".join(words[:i])
            for other in self.exact.get(shorter, ()):
                if haversine_km(here, (other["latitude"], other["longitude"])) <= SHORTLIST_SAME_NAME_RADIUS_KM:
                    return True
        return False


def build_shortlist(
    user_preferences: dict,
    pois: list[dict],
    *,
    signal_store=None,
    place_stats=None,
    config_path=None,
) -> Shortlist:
    """Return the shortlisted POI rows (input dicts, unchanged) and the indoor reserve ids."""

    cfg = load_gem_config(config_path)
    month = parse_trip_month(user_preferences)
    signal_index = load_signal_index(signal_store)
    stats_map = summarize_place_stats(place_stats, month=month)

    must_visit = set(user_preferences.get("must_visit", []))
    tokens = _interest_tokens(user_preferences.get("interests", []))
    preferred = set(user_preferences.get("preferred_categories", []))
    days = max(1, user_preferences["number_of_days"])
    day_budget = user_preferences["budget"] / days
    group = max(1, user_preferences.get("group_size", 1))
    centre = trip_centre(user_preferences, pois)
    requested = set(preferred)

    if wants_worship(user_preferences):
        requested.add(WORSHIP_CATEGORY)

    worship_cap = SHORTLIST_REQUESTED_CATEGORY_CAP if WORSHIP_CATEGORY in requested else SHORTLIST_WORSHIP_CAP

    dropped = {"closed_or_too_short": 0, "over_budget": 0, "too_far": 0, "same_name": 0, "hazard": 0}
    scored: list[tuple[float, str, dict, int, int]] = []
    must: list[dict] = []
    gem_scores: dict[str, float] = {}
    facts_by_id: dict[str, dict] = {}
    hazard_blocked: list[tuple[float, str]] = []

    for poi in pois:
        pid = poi["poi_id"]
        sig = _lookup_signal(poi, signal_store, signal_index)
        learned = stats_map.get(poi.get("poi_key") or pid) or stats_map.get(pid)
        fit = calculate_fit_score(user_preferences, poi)
        evaluated = score_candidate_gem(
            poi,
            fit_score=fit,
            signal_row=sig,
            learned_row=learned,
            month=month,
            config=cfg,
            baseline_hazard=_baseline_once(signal_index, month),
        )
        gem_scores[pid] = evaluated["gem_score"]
        facts_by_id[pid] = evaluated["facts"]

        if _is_must_visit(poi, must_visit):
            must.append(poi)
            continue

        if evaluated["hard_hazard_blocked"]:
            dropped["hazard"] += 1
            # the planner names the ones the traveller asked for in the plan notes (must-visits are never blocked)
            hazard_blocked.append((fit or 0.0, poi["name"]))
            continue

        if not fits_trip_days(poi, user_preferences):
            dropped["closed_or_too_short"] += 1
            continue

        if poi["entry_cost"] * group > day_budget:
            dropped["over_budget"] += 1
            continue

        distance = haversine_km(centre, (poi["latitude"], poi["longitude"]))

        if distance > SHORTLIST_MAX_DISTANCE_KM:
            dropped["too_far"] += 1
            continue

        interest, _ = _interest_score(poi, tokens)
        relevance = interest + _category_score(poi, preferred)
        weather = calculate_weather_score(
            user_preferences["weather_condition"], poi["indoor"], poi["outdoor"]
        )
        # learned visits reach the shortlist through the Gem Score (gem.py, P); the scheduler adds the learned bonus
        # (learning/affinity.py) instead, so each stage counts them once, like the rating (R here, rating_bonus there)
        pop = popularity(poi)
        gem = evaluated["gem_score"]
        score = relevance + weather + pop + (gem * MAX_RELEVANCE) - distance / SHORTLIST_DISTANCE_DECAY_KM
        scored.append((score, pid, poi, relevance, pop))

    scored.sort(key=lambda item: (-item[0], item[1]))

    kept: list[tuple[float, str, dict, int, int]] = []
    seen = _SamePlaceIndex()

    for poi in must:
        seen.add(poi)

    for item in scored:
        if seen.matches(item[2]):
            dropped["same_name"] += 1
            continue

        kept.append(item)
        seen.add(item[2])

    selected: list[dict] = list(must)
    per_category: dict[str, int] = {}

    def cap_for(category: str) -> int:
        if category == WORSHIP_CATEGORY:
            return worship_cap

        return SHORTLIST_REQUESTED_CATEGORY_CAP if category in requested else SHORTLIST_CATEGORY_CAP

    def take(poi: dict) -> bool:
        category = poi["category"]

        if len(selected) >= SHORTLIST_MAX or per_category.get(category, 0) >= cap_for(category):
            return False

        per_category[category] = per_category.get(category, 0) + 1
        selected.append(poi)
        return True

    for poi in must:
        per_category[poi["category"]] = per_category.get(poi["category"], 0) + 1

    matching = _alternate_worship([item[2] for item in kept if item[3] > 0])

    for poi in matching:
        take(poi)

    matched = len(selected)
    topup = 0

    if matched < SHORTLIST_MIN:
        chosen = {p["poi_id"] for p in selected}

        for _, _, poi, relevance, pop in sorted(kept, key=lambda item: (-item[4], -item[0], item[1])):
            if topup >= SHORTLIST_TOPUP_MAX or len(selected) >= SHORTLIST_MIN:
                break

            if relevance == 0 and pop > 0 and poi["poi_id"] not in chosen and take(poi):
                topup += 1

    chosen = {p["poi_id"] for p in selected}
    indoor = sorted(
        (item for item in kept if item[2]["indoor"]),
        key=lambda item: (_RESERVE_CATEGORY_ORDER.get(item[2]["category"], 2), -item[4], -item[0], item[1]),
    )
    reserve_ids: list[str] = []

    for _, poi_id, poi, _, _ in indoor:
        if len(reserve_ids) >= SHORTLIST_INDOOR_RESERVE:
            break

        if poi_id not in chosen:
            selected.append(poi)
            chosen.add(poi_id)

        reserve_ids.append(poi_id)

    stats = {
        "input": len(pois),
        "output": len(selected),
        "must_visit": len(must),
        "matching": matched - len(must),
        "topup": topup,
        "reserve": len(reserve_ids),
        "dropped": dropped,
        "hazard_blocked": [name for _, name in sorted(hazard_blocked, key=lambda x: (-x[0], x[1]))],
        "per_category": dict(sorted(_count(selected).items())),
        "worship_cap": worship_cap,
    }

    relevance = {item[1]: item[3] / MAX_RELEVANCE for item in kept}
    relevance.update({poi["poi_id"]: 1.0 for poi in must})
    chosen_relevance = {p["poi_id"]: relevance.get(p["poi_id"], 0.0) for p in selected}
    chosen_gems = {p["poi_id"]: gem_scores.get(p["poi_id"], 0.0) for p in selected}
    chosen_facts = {p["poi_id"]: facts_by_id[p["poi_id"]] for p in selected if p["poi_id"] in facts_by_id}

    return Shortlist(
        pois=selected,
        reserve_ids=reserve_ids,
        stats=stats,
        relevance=chosen_relevance,
        gem_scores=chosen_gems,
        facts=chosen_facts,
    )


def _alternate_worship(pois: list[dict]) -> list[dict]:
    queues: dict[str, list[dict]] = {}

    for poi in pois:
        if poi["category"] == WORSHIP_CATEGORY:
            queues.setdefault(poi.get("subcategory") or "", []).append(poi)

    order = sorted(queues, key=lambda sub: pois.index(queues[sub][0]))
    rotation: list[dict] = []

    while any(queues.values()):
        for sub in order:
            if queues[sub]:
                rotation.append(queues[sub].pop(0))

    it = iter(rotation)
    return [next(it) if poi["category"] == WORSHIP_CATEGORY else poi for poi in pois]


def _count(pois: list[dict]) -> dict[str, int]:
    counts: dict[str, int] = {}

    for poi in pois:
        counts[poi["category"]] = counts.get(poi["category"], 0) + 1

    return counts
