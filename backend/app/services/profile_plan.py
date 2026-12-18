"""Spec 16: applying a traveller profile around the planner, and the profile parts of an itinerary response.

`planner.plan(..., profile=...)` calls `prepare`, `filter_rows`, `shape_candidates` and `tune`; `itinerary_out`
calls `visit_reasons` and `plan_mix`. A plan without a profile never reaches the shaping steps, so old requests plan
exactly as before (tests/backend/test_profile_plan.py has the golden check).
"""

from __future__ import annotations

import logging
from dataclasses import asdict, replace
from datetime import date, datetime, time, timedelta
from functools import lru_cache
from typing import Optional

from ..scheduling import profile as prof
from ..scheduling import reasons as why
from ..scheduling.interests import BY_KEY, CATEGORY_TO_INTEREST, recommender_interests
from ..scheduling.models import POI, TripRequest, windows_on
from ..scheduling.scoring import MAX_LEG_MINUTES, ScoringConfig, ScoringWeights
from .pipeline import AdapterError, parse_hhmm

logger = logging.getLogger(__name__)

MAX_CANDIDATES = 300


def to_profile(body, preferences) -> prof.Profile:
    """Validate the API profile against the trip (dates, windows, interest keys)."""
    try:
        first = date.fromisoformat(preferences.start_date)
    except ValueError as e:
        raise AdapterError(f"Invalid start_date '{preferences.start_date}', expected YYYY-MM-DD.") from e
    trip_dates = {first + timedelta(days=i) for i in range(max(1, preferences.number_of_days))}

    windows: dict[date, list[tuple[time, time]]] = {}
    for day in body.day_windows:
        d = date.fromisoformat(day.date)
        if d not in trip_dates:
            raise AdapterError(f"Day window {day.date} is not a day of the trip.")
        ws = sorted((parse_hhmm(w.start), parse_hhmm(w.end)) for w in day.windows)
        problem = prof.check_windows(ws)
        if problem:
            raise AdapterError(f"{day.date}: {problem}")
        windows[d] = ws

    interests: dict[str, int] = {}
    for item in body.interests:
        interest = BY_KEY.get(item.key)
        if interest is None:
            raise AdapterError(f"Unknown interest '{item.key}'. Expected one of: {', '.join(BY_KEY)}.")
        if not interest.available:
            raise AdapterError(f"Interest '{item.key}' has no data yet.")
        interests[item.key] = item.weight

    members = prof.Members(**body.members.model_dump()) if body.members is not None else None
    return prof.Profile(
        members=members, group_type=body.group_type, districts=list(body.districts), day_windows=windows,
        interests=interests, pace=body.pace, crowd_policy=body.crowd_policy, step_free=body.needs.step_free,
    )


def derived_weights(preferences) -> dict[str, int]:
    """Old requests: each `preferences.interests` category becomes its interest at weight 50."""
    out: dict[str, int] = {}
    for c in preferences.interests:
        key = CATEGORY_TO_INTEREST.get(str(c).lower(), str(c).lower())
        if key in BY_KEY:
            out[key] = 50
    return out


def prepare(preferences, profile: prof.Profile):
    """The UserPreferences the recommender and adapter see: interests, party size, step-free, daily span."""
    update: dict = {}
    if profile.interests:
        cats = recommender_interests(profile.interests)
        if cats:
            update["interests"] = cats
    if profile.members is not None:
        update["group_size"] = profile.members.group_size
    if profile.step_free:
        update["accessibility_required"] = True
    if profile.day_windows:
        update["daily_start_time"] = min(ws[0][0] for ws in profile.day_windows.values()).strftime("%H:%M")
        update["daily_end_time"] = max(ws[-1][1] for ws in profile.day_windows.values()).strftime("%H:%M")
    return preferences.model_copy(update=update) if update else preferences


def _crowd_tools():
    from ..conditions.data import load_calendar, load_defaults, poi_meta
    from ..conditions.evaluate import crowd_level
    defaults = _defaults()
    return defaults, load_calendar(defaults), poi_meta, crowd_level


@lru_cache(maxsize=1)
def _defaults():
    from ..conditions.data import load_defaults
    return load_defaults()


def _hours(row: dict) -> list[tuple[time, time]]:
    ws = row.get("opening_windows") or [["09:00", "18:00"]]
    return [(parse_hhmm(a), parse_hhmm(b)) for a, b in ws]


def busiest_and_quietest(row: dict, day: date, windows: list[tuple[time, time]]):
    """(lowest level, highest level) of the crowd profile over the hours this place is open inside the day's windows,
    or None without crowd data. Levels: low < medium < high."""
    defaults, calendar, poi_meta, crowd_level = _crowd_tools()
    meta = poi_meta(row, defaults)
    if not meta.get("crowd_profile"):
        return None
    order = {"low": 0, "medium": 1, "high": 2}
    seen = []
    for o_start, o_end in _hours(row):
        for w_start, w_end in windows:
            start, end = max(o_start, w_start), min(o_end, w_end)
            t = datetime.combine(day, start)
            while t.time() < end and t.date() == day:
                c = crowd_level(meta, t, calendar)
                if c is not None:
                    seen.append(c["level"])
                t += timedelta(minutes=30)
    if not seen:
        return None
    return min(seen, key=order.get), max(seen, key=order.get)


def filter_rows(rows: list[dict], profile: prof.Profile, must_names: set[str], first_day: date,
                windows: list[tuple[time, time]]) -> tuple[list[dict], list[str]]:
    """Hard filters before the recommender: interests at 100, crowd policy "avoid", step-free. Must-visit places
    (by name) always stay."""
    out, removed_crowd, removed_step = [], 0, 0
    names = {n.strip().lower() for n in must_names}
    for row in rows:
        keep = row["name"].strip().lower() in names
        if not keep and not prof.passes_filter(row, profile.interests):
            continue
        if not keep and profile.step_free and row.get("wheelchair_accessible") is False:
            removed_step += 1
            continue
        if not keep and profile.crowd_policy == "avoid":
            span = busiest_and_quietest(row, first_day, windows)
            if span is not None and span[0] == "high":
                removed_crowd += 1
                continue
        out.append(row)
    notes = []
    if removed_crowd:
        notes.append(f"Left out {removed_crowd} place(s) that are crowded at every open hour (crowd data estimated).")
    if removed_step:
        notes.append(f"Left out {removed_step} place(s) that are not step-free.")
    return out, notes


def stops_wanted(request: TripRequest, profile: prof.Profile) -> int:
    """Stops the quota pool is sized for: the calibrated capacity of each day's hours at this pace (at least 2 a
    day). Fill-ins (shape_candidates) cover days with room to spare."""
    total = 0
    for i in range(request.number_of_days):
        d = request.start_date + timedelta(days=i)
        minutes = sum((datetime.combine(d, b) - datetime.combine(d, a)).seconds // 60 for a, b in windows_on(request, d))
        total += max(2, prof.capacity_estimate(minutes, profile.pace))
    return total


def shape_candidates(pois: list[POI], rows: dict[str, dict], profile: prof.Profile, request: TripRequest,
                     to_poi) -> tuple[list[POI], dict[str, int], list[str]]:
    """Interest quota pool (spec 16 2.2): the scheduler gets, per interest, about its share of the stops plus a
    little slack, scored by share-weighted match; must-visit places always stay. `to_poi(row)` builds a scheduler POI
    for a place the recommender did not rank."""
    if not profile.interests:
        return pois, {}, []
    s = prof.shares(profile.interests)
    keep = {p.id for p in pois if p.is_mandatory}
    have = {p.id: p for p in pois}
    ranked = {p.id: p.preference_score for p in pois}

    def score(row):
        return prof.preference(row, s) * 10 + ranked.get(row["poi_id"], 0.0) * 0.3

    # one row per place name: the data can hold the same place twice (an OSM node and a way), and a plan must not
    # visit "Meenmutty Falls" on two days
    seen_names: set[str] = {p.name.strip().lower() for p in pois if p.is_mandatory}
    unique = []
    for row in sorted(rows.values(), key=score, reverse=True):
        name = row["name"].strip().lower()
        if name in seen_names:
            continue
        seen_names.add(name)
        unique.append(row)
    eligible = unique[:MAX_CANDIDATES]
    wanted = stops_wanted(request, profile)
    pool_rows, quotas, notes = prof.quota_pool(eligible, profile.interests, wanted, score, keep)
    out = []
    for row in pool_rows:
        poi = have.get(row["poi_id"]) or to_poi(row)
        # the pool sizes carry the shares; inside the pool every place counts the same, so the scheduler does not
        # crowd out a smaller interest with places that also match a bigger one
        poi.preference_score = 8.0 if not poi.is_mandatory else max(poi.preference_score, 10.0)
        out.append(poi)
    # Fill-ins: more places that match a chosen interest, worth half as much, so a day is not left half empty when
    # the quota places are far apart or closed (18 Dec: family plans ended at 13:00). Never a place that matches no
    # chosen interest.
    in_pool = {r["poi_id"] for r in pool_rows}
    for row in [r for r in eligible if r["poi_id"] not in in_pool and prof.preference(r, s) > 0][:wanted]:
        poi = have.get(row["poi_id"]) or to_poi(row)
        # scaled by the interest's share, so fill-ins lean the same way as the quotas
        poi.preference_score = round(4.0 * min(1.0, prof.preference(row, s) / max(s.values())), 3)
        out.append(poi)
    for p in pois:
        if p.is_mandatory and p.id not in {o.id for o in out}:
            out.append(p)
    return out, quotas, notes


def tune(pois: list[POI], request: TripRequest, profile: prof.Profile, crowd_hook=None):
    """Pace and members (spec 16 sections 2.1 and 3): stay lengths, stops a day, rest after drives, leg cap, travel
    share, reward weights, and the quiet-time multiplier. Returns (pois, request, weights, scoring config)."""
    pace = prof.PACE_PROFILES[profile.pace]
    for p in pois:
        if not p.is_locked:
            p.visit_duration_minutes = max(15, int(round(p.visit_duration_minutes * pace.stay_scale / 5.0)) * 5)
    short = profile.members is not None and profile.members.needs_short_legs
    request = replace(
        request,
        day_windows=dict(profile.day_windows),
        max_visits_per_day=pace.max_stops_per_day,
        buffer_minutes=pace.buffer_minutes + (prof.FAMILY_REST_MINUTES if short else 0),
    )
    weights = ScoringWeights(visit_reward=pace.visit_reward_weight, travel_time=pace.travel_time_weight)
    config = ScoringConfig(
        max_leg_minutes=min(MAX_LEG_MINUTES, prof.FAMILY_MAX_LEG_MINUTES) if short else MAX_LEG_MINUTES,
        travel_share_cap=pace.travel_share_cap,
        time_multiplier=crowd_hook if profile.crowd_policy == "quiet_times" else None,
    )
    return pois, request, weights, config


def crowd_hook(rows: list[dict]):
    """The scheduler's time multiplier from the crowd profiles (quiet hours score higher)."""
    from ..conditions.evaluate import scoring_multiplier
    defaults, calendar, poi_meta, _ = _crowd_tools()
    metas = {r["poi_id"]: poi_meta(r, defaults) for r in rows}
    return scoring_multiplier(metas, calendar)


def profile_to_dict(profile: prof.Profile, derived: bool = False) -> dict:
    d = asdict(profile)
    d["day_windows"] = [{"date": k.isoformat(), "windows": [{"start": a.strftime("%H:%M"), "end": b.strftime("%H:%M")}
                                                            for a, b in v]} for k, v in sorted(profile.day_windows.items())]
    d["interests"] = [{"key": k, "weight": w} for k, w in profile.interests.items()]
    d["derived"] = derived
    return d


def _row_of(poi: POI) -> dict:
    return {"poi_id": poi.id, "name": poi.name, "category": (poi.categories or [""])[0],
            "description": poi.description or "", "indoor": poi.indoor, "outdoor": poi.outdoor,
            "opening_windows": [[w.start.strftime("%H:%M"), w.end.strftime("%H:%M")] for w in poi.opening_windows],
            "closed_weekdays": [d for d in range(7) if d not in poi.operating_days]}


def stored_weights(stored) -> dict[str, int]:
    p = (stored.selection or {}).get("profile")
    if p and p.get("interests"):
        return {i["key"]: int(i["weight"]) for i in p["interests"]}
    prefs = stored.preferences or {}
    out = {}
    for c in prefs.get("interests", []):
        key = CATEGORY_TO_INTEREST.get(str(c).lower(), str(c).lower())
        if key in BY_KEY:
            out[key] = 50
    return out


def plan_mix(stored) -> list[dict]:
    stops = [_row_of(v.poi) for r in stored.itinerary.daily_routes.values() for v in r.visits]
    weights = stored_weights(stored)
    return prof.mix(stops, weights) if weights else []


def visit_reasons(stored) -> dict[str, list[dict]]:
    """poi_id -> reasons, recomputed from the current version (times change with edits)."""
    try:
        return _visit_reasons(stored)
    except Exception as e:  # reasons explain a plan; they must never break showing it
        logger.warning("reasons not built: %s", e)
        return {}


def _visit_reasons(stored) -> dict[str, list[dict]]:
    p = (stored.selection or {}).get("profile") or {}
    weights = stored_weights(stored)
    s = prof.shares(weights)
    request = stored.itinerary.trip_request
    members = p.get("members") or {}
    who = None
    if members.get("children") or members.get("infants"):
        who = "children"
    elif members.get("elders"):
        who = "elders"
    defaults = calendar = None
    try:
        defaults, calendar, poi_meta, crowd_level = _crowd_tools()
    except Exception as e:  # no condition data: no crowd reasons
        logger.info("no crowd data for reasons: %s", e)
    out: dict[str, list[dict]] = {}
    custom = bool(request.day_windows)
    for day, route in sorted(stored.itinerary.daily_routes.items()):
        d = request.start_date + timedelta(days=day - 1)
        windows = windows_on(request, d)
        prev = None
        for v in route.visits:
            row = _row_of(v.poi)
            crowd_at = busiest = None
            if defaults is not None:
                meta = poi_meta(row, defaults)
                if meta.get("crowd_profile"):
                    crowd_at = (lambda m: (lambda at: crowd_level(m, at, calendar)))(meta)
                    span = busiest_and_quietest(row, d, windows)
                    if span is not None:
                        busiest = (span[1], _busiest_time(meta, d, row, windows, crowd_level, calendar))
            out[v.poi.id] = why.build(
                v, prev, poi_row=row, share_by_key=s, primary=prof.primary_interest(row, s),
                must_visit=v.poi.is_mandatory, windows=windows, custom_windows=custom,
                weather_windows=list(request.weather_windows), crowd_at=crowd_at, busiest=busiest,
                short_legs_for=who, step_free_needed=bool((p.get("step_free"))), pace=p.get("pace", "moderate"),
                entry_cost_known=v.poi.id in stored.known_cost_ids,
            )
            prev = v
    return out


def _busiest_time(meta, day, row, windows, crowd_level, calendar) -> str:
    order = {"low": 0, "medium": 1, "high": 2}
    best, best_at = -1, "12:00"
    for o_start, o_end in _hours(row):
        for w_start, w_end in windows:
            t = datetime.combine(day, max(o_start, w_start))
            end = min(o_end, w_end)
            while t.time() < end and t.date() == day:
                c = crowd_level(meta, t, calendar)
                if c is not None and order[c["level"]] > best:
                    best, best_at = order[c["level"]], t.strftime("%H:%M")
                t += timedelta(minutes=30)
    return best_at
