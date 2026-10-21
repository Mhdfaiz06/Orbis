"""
Deterministic candidate shortlist (runs before the LLM).

Cuts the full region list (194 places for Munnar) down to about 40-60
candidates so the prompt stays small and the LLM ranks only plausible
places. Nothing here invents data: every signal comes from the POI
rows (contract fields plus the optional keys opening_windows,
closed_weekdays, override_source, subcategory, wikidata_id).

Steps, in order:
1. hard filters: open on at least one trip day for long enough,
   entry cost fits the per-day budget, within SHORTLIST_MAX_DISTANCE_KM
   of the trip centre;
2. one place per name (keeps the best of "Photo Point" x3 or
   "Anamudi" / "Anamudi Peak");
3. score = interest/category match + weather + popularity - distance;
4. take must-visits, then the best places matching the user under
   per-category caps (a higher cap for categories the user asked for, a
   low cap for worship sites unless the user asked for them; worship
   sites alternate church / temple / mosque); only if fewer than
   SHORTLIST_MIN match, add at most SHORTLIST_TOPUP_MAX popular places;
5. always add a small reserve of indoor places so a rain replan has
   replacements (KNOWN_ISSUES #20).

Same input -> same output (ties broken by poi_id).
"""

from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from .canned import _category_score, _interest_score, _interest_tokens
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


# Size of the shortlist sent to the LLM.
SHORTLIST_MAX = _env_int("SHORTLIST_MAX", 50)
SHORTLIST_MIN = _env_int("SHORTLIST_MIN", 40)

# At most this many places of one category; categories the user asked
# for (preferred_categories, or worship via religious/heritage interests)
# get the higher cap; worship sites get the low cap otherwise.
SHORTLIST_CATEGORY_CAP = _env_int("SHORTLIST_CATEGORY_CAP", 12)
SHORTLIST_REQUESTED_CATEGORY_CAP = _env_int("SHORTLIST_REQUESTED_CATEGORY_CAP", 25)
SHORTLIST_WORSHIP_CAP = _env_int("SHORTLIST_WORSHIP_CAP", 3)

# Places that match nothing the user asked for, added only when fewer
# than SHORTLIST_MIN places match (popular ones first).
SHORTLIST_TOPUP_MAX = _env_int("SHORTLIST_TOPUP_MAX", 5)

# Indoor places always kept for rain replans.
SHORTLIST_INDOOR_RESERVE = _env_int("SHORTLIST_INDOOR_RESERVE", 4)

# Places further than this from the trip centre are dropped; closer ones
# lose one point per SHORTLIST_DISTANCE_DECAY_KM.
SHORTLIST_MAX_DISTANCE_KM = _env_float("SHORTLIST_MAX_DISTANCE_KM", 40.0)
SHORTLIST_DISTANCE_DECAY_KM = _env_float("SHORTLIST_DISTANCE_DECAY_KM", 15.0)

# Two places count as the same when one normalised name starts with the
# other (e.g. "anamudi" / "anamudi peak") and they are this close.
SHORTLIST_SAME_NAME_RADIUS_KM = _env_float("SHORTLIST_SAME_NAME_RADIUS_KM", 3.0)

# Default opening window when a place has no override (same as the backend adapter).
DEFAULT_OPENING = ("09:00", "18:00")

# Trip centres (town centre coordinates). Unknown destinations use the
# median of the candidate coordinates.
REGION_CENTRES = {
    "munnar": (10.0889, 77.0595),
}

# Interest words that mean the user wants worship / heritage places.
RELIGIOUS_INTERESTS = {
    "religious", "spiritual", "heritage", "culture", "temple", "church",
    "mosque", "pilgrimage", "worship",
}
RELIGIOUS_CATEGORIES = {"religious", "historical"}

WORSHIP_CATEGORY = "religious"

# Indoor reserve preference: museums first, then markets, then the rest.
_RESERVE_CATEGORY_ORDER = {"museum": 0, "shopping": 1}


@dataclass
class Shortlist:
    pois: list[dict]
    reserve_ids: list[str]
    stats: dict = field(default_factory=dict)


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
    t = datetime.strptime(hhmm, "%H:%M")
    return t.hour * 60 + t.minute


def _trip_weekdays(user_preferences: dict) -> set[int]:
    start = date.fromisoformat(user_preferences["start_date"])
    return {(start + timedelta(days=i)).weekday() for i in range(user_preferences["number_of_days"])}


def fits_trip_days(poi: dict, user_preferences: dict) -> bool:
    """Open on at least one trip day, for at least the visit duration inside the daily window."""

    if _trip_weekdays(user_preferences) <= set(poi.get("closed_weekdays", [])):
        return False

    day_start = _minutes(user_preferences["daily_start_time"])
    day_end = _minutes(user_preferences["daily_end_time"])

    for start, end in poi.get("opening_windows") or [DEFAULT_OPENING]:
        overlap = min(day_end, _minutes(end)) - max(day_start, _minutes(start))

        if overlap >= poi["visit_duration_minutes"]:
            return True

    return False


def has_real_description(poi: dict) -> bool:
    """False for the fetch engine's placeholder 'Name (category label).'"""

    description = poi.get("description", "").strip()

    if not description:
        return False

    return not re.fullmatch(re.escape(poi["name"].strip()) + r"\s*\([^)]*\)\.?", description, re.IGNORECASE)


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


def build_shortlist(user_preferences: dict, pois: list[dict]) -> Shortlist:
    """Return the shortlisted POI rows (input dicts, unchanged) and the indoor reserve ids."""

    must_visit = set(user_preferences.get("must_visit", []))
    tokens = _interest_tokens(user_preferences.get("interests", []))
    preferred = set(user_preferences.get("preferred_categories", []))
    days = max(1, user_preferences["number_of_days"])
    day_budget = user_preferences["budget"] / days
    # entry_cost is per person.
    group = max(1, user_preferences.get("group_size", 1))
    centre = trip_centre(user_preferences, pois)
    requested = set(preferred)

    if wants_worship(user_preferences):
        requested.add(WORSHIP_CATEGORY)

    worship_cap = SHORTLIST_REQUESTED_CATEGORY_CAP if WORSHIP_CATEGORY in requested else SHORTLIST_WORSHIP_CAP

    dropped = {"closed_or_too_short": 0, "over_budget": 0, "too_far": 0, "same_name": 0}
    scored: list[tuple[float, str, dict, int, int]] = []
    must: list[dict] = []

    for poi in pois:
        if _is_must_visit(poi, must_visit):
            must.append(poi)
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
        pop = popularity(poi)
        score = relevance + weather + pop - distance / SHORTLIST_DISTANCE_DECAY_KM
        scored.append((score, poi["poi_id"], poi, relevance, pop))

    scored.sort(key=lambda item: (-item[0], item[1]))

    # One place per name: keep the best-scoring one (must-visits win).
    kept: list[tuple[float, str, dict, int, int]] = []

    for item in scored:
        if any(_same_place(item[2], other) for other in must) or any(
            _same_place(item[2], other[2]) for other in kept
        ):
            dropped["same_name"] += 1
            continue

        kept.append(item)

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

    # Places matching the user first, best score first; worship sites
    # alternate between sub-types so one religion does not fill the cap.
    matching = _alternate_worship([item[2] for item in kept if item[3] > 0])

    for poi in matching:
        take(poi)

    matched = len(selected)
    topup = 0

    # Only when too few places match: a few popular places so the LLM has a choice.
    if matched < SHORTLIST_MIN:
        chosen = {p["poi_id"] for p in selected}

        for _, _, poi, relevance, pop in sorted(kept, key=lambda item: (-item[4], -item[0], item[1])):
            if topup >= SHORTLIST_TOPUP_MAX or len(selected) >= SHORTLIST_MIN:
                break

            if relevance == 0 and pop > 0 and poi["poi_id"] not in chosen and take(poi):
                topup += 1

    # Indoor reserve for rain replans (outside the caps and the size limit).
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
        "per_category": dict(sorted(_count(selected).items())),
        "worship_cap": worship_cap,
    }

    return Shortlist(pois=selected, reserve_ids=reserve_ids, stats=stats)


def _alternate_worship(pois: list[dict]) -> list[dict]:
    """
    Keep the order of non-worship places; refill the worship positions
    round-robin by subcategory (church / temple / mosque / unknown), each
    sub-type in its own score order.
    """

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
