import copy
import hashlib
import json
import math
import os
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from types import SimpleNamespace

from . import recorded
from .canned import canned_recommendations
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
from .models import POI, RecommendResponse
from .recommendation import MODEL, get_recommendations
from .scoring import calculate_fit_score
from .shortlist import Shortlist, _env_float, _env_int, build_shortlist
from .validator import validate_recommendations

RECOMMENDER_MODES = ("live", "canned")
RECOMMENDER_FALLBACKS = ("none", "canned")

RECOMMENDER_RETRIES = _env_int("RECOMMENDER_RETRIES", 1)

RECOMMEND_SLOT_MINUTES = _env_int("RECOMMEND_SLOT_MINUTES", 75)
RECOMMEND_TRAVEL_MINUTES = _env_int("RECOMMEND_TRAVEL_MINUTES", 15)
RECOMMEND_MIN_SLOT_MINUTES = _env_int("RECOMMEND_MIN_SLOT_MINUTES", 30)
RECOMMEND_MIN_FACTOR = _env_float("RECOMMEND_MIN_FACTOR", 2.0)
RECOMMEND_MAX_FACTOR = _env_float("RECOMMEND_MAX_FACTOR", 3.0)
RECOMMEND_MAX = _env_int("RECOMMEND_MAX", 40)

RECOMMEND_CATEGORY_SHARE = _env_float("RECOMMEND_CATEGORY_SHARE", 0.6)

CONTRACT_FIELDS = tuple(POI.model_fields)

_CACHE: dict = {}
_CACHE_LOCK = threading.Lock()


def cache_enabled(flag=None):
    value = flag if flag is not None else os.getenv("RECOMMENDER_CACHE", "0")
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def cache_key(user_preferences, view, minimum, maximum):
    payload = json.dumps(
        {
            "preferences": user_preferences,
            "ids": [p["poi_id"] for p in view],
            "model": MODEL,
            "limits": [minimum, maximum],
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def clear_cache():
    with _CACHE_LOCK:
        _CACHE.clear()


class RecommenderUnavailable(RuntimeError):
    """The live recommender gave no valid reply (after the retry) and no fallback is set."""


@dataclass
class Selection:
    response: RecommendResponse
    # live | canned | canned_fallback
    mode: str
    shortlist: Shortlist
    attempts: int
    min_results: int
    max_results: int
    visits_needed: int
    capped_ids: list
    cache_hit: bool = False

    @property
    def ranking(self) -> dict:
        """poi_id -> validated recommender score, 0..1."""

        return {r.poi_id: r.recommendation_score / 10 for r in self.response.recommended_places}

    @property
    def shortlist_ids(self) -> list:
        return [p["poi_id"] for p in self.shortlist.pois]

    @property
    def reserve_ids(self) -> list:
        return list(self.shortlist.reserve_ids)


def get_mode(mode=None):
    """Resolve the mode from the argument or RECOMMENDER_MODE (default live)."""

    resolved = (mode or os.getenv("RECOMMENDER_MODE") or "live").strip().lower()

    if resolved not in RECOMMENDER_MODES:
        raise ValueError(
            f"Unknown RECOMMENDER_MODE '{resolved}'. "
            f"Expected one of: {', '.join(RECOMMENDER_MODES)}."
        )

    return resolved


def get_fallback(fallback=None):
    """Resolve RECOMMENDER_FALLBACK (default none: fail loudly)."""

    resolved = (fallback or os.getenv("RECOMMENDER_FALLBACK") or "none").strip().lower()

    if resolved not in RECOMMENDER_FALLBACKS:
        raise ValueError(
            f"Unknown RECOMMENDER_FALLBACK '{resolved}'. "
            f"Expected one of: {', '.join(RECOMMENDER_FALLBACKS)}."
        )

    return resolved


def generate(
    user_preferences,
    pois,
    mode=None,
    min_results=None,
    max_results=None,
    stats=None,
    *,
    signal_store=None,
    place_stats=None,
    config_path=None,
    candidate_facts=None,
):
    """Return the unvalidated result dict for the selected mode."""

    if get_mode(mode) == "canned":
        return canned_recommendations(
            user_preferences,
            pois,
            signal_store=signal_store,
            place_stats=place_stats,
            config_path=config_path,
            candidate_facts=candidate_facts,
        )

    saved = recorded.replay(user_preferences, pois)
    if saved is not None:
        return saved

    result = get_recommendations(
        user_preferences,
        pois,
        min_results=min_results,
        max_results=max_results,
        stats=stats,
        candidate_facts=candidate_facts,
    )
    recorded.record(user_preferences, pois, result)
    return result


def _validate_pois(pois, required_fields):
    if not pois:
        raise ValueError("No candidate POIs were provided.")

    for poi in pois:
        if not isinstance(poi, dict):
            raise ValueError("Each POI must be a dictionary.")

        for field in required_fields:
            if field not in poi:
                raise ValueError(f"POI is missing required field '{field}'.")

        if not isinstance(poi["poi_id"], str) or not poi["poi_id"].strip():
            raise ValueError("POI 'poi_id' must be a non-empty string.")
        if not isinstance(poi["name"], str) or not poi["name"].strip():
            raise ValueError(f"POI {poi['poi_id']!r} is missing a valid 'name'.")
        if not isinstance(poi["category"], str) or not poi["category"].strip():
            raise ValueError(f"POI {poi['poi_id']!r} is missing a valid 'category'.")
        for num in ("latitude", "longitude", "entry_cost", "visit_duration_minutes"):
            if num in required_fields:
                v = poi[num]
                if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
                    raise ValueError(f"POI {poi['poi_id']!r} has invalid numeric '{num}'.")
        for flag in ("indoor", "outdoor"):
            if flag in required_fields and not isinstance(poi[flag], bool):
                raise ValueError(f"POI {poi['poi_id']!r} has non-boolean '{flag}'.")


def _contract_view(poi: dict) -> dict:
    """Copy CONTRACT_FIELDS without inventing text when description is missing/None."""

    view = {}
    for key in CONTRACT_FIELDS:
        if key == "description":
            desc = poi.get("description")
            if desc is not None and not isinstance(desc, str):
                raise ValueError(f"POI {poi['poi_id']!r} 'description' must be a string or None.")
            view[key] = desc or ""
        else:
            view[key] = poi[key]
    return view


def _validate_select_preferences(user_preferences) -> None:
    if not isinstance(user_preferences, dict):
        raise ValueError("User preferences must be a dictionary.")

    for field in ("number_of_days", "budget", "daily_start_time", "daily_end_time", "weather_condition"):
        if field not in user_preferences or user_preferences[field] is None:
            raise ValueError(f"User preferences missing required field '{field}'.")

    if isinstance(user_preferences["budget"], bool) or not isinstance(user_preferences["budget"], (int, float)) or user_preferences["budget"] <= 0:
        raise ValueError("User budget must be greater than zero.")
    if isinstance(user_preferences["number_of_days"], bool) or not isinstance(user_preferences["number_of_days"], int) or user_preferences["number_of_days"] < 1:
        raise ValueError("number_of_days must be at least 1.")


def recommend(user_preferences, pois, mode=None) -> RecommendResponse:
    if not isinstance(user_preferences, dict):
        raise ValueError("User preferences must be a dictionary.")

    if "budget" in user_preferences:
        budget = user_preferences["budget"]
        if isinstance(budget, bool) or not isinstance(budget, (int, float)) or budget <= 0:
            raise ValueError("User budget must be greater than zero.")

    required = tuple(f for f in CONTRACT_FIELDS if f != "description")
    _validate_pois(pois, required)

    normalized_pois = [
        {**poi, "description": (poi.get("description") or "")}
        if not isinstance(poi.get("description"), str)
        else poi
        for poi in pois
    ]
    for original, norm in zip(pois, normalized_pois):
        desc = original.get("description")
        if desc is not None and not isinstance(desc, str):
            raise ValueError(f"POI {original['poi_id']!r} 'description' must be a string or None.")

    result = generate(user_preferences, normalized_pois, mode)

    return validate_recommendations(result, normalized_pois, user_preferences)


def slot_minutes(pois=None):
    durations = sorted(p["visit_duration_minutes"] for p in pois or [] if "visit_duration_minutes" in p)

    if not durations:
        return RECOMMEND_SLOT_MINUTES

    middle = len(durations) // 2
    median = durations[middle] if len(durations) % 2 else (durations[middle - 1] + durations[middle]) / 2

    return max(RECOMMEND_MIN_SLOT_MINUTES, math.ceil(median + RECOMMEND_TRAVEL_MINUTES))


def visits_needed(user_preferences, pois=None):
    """Rough number of visits that fit the trip (day length / slot_minutes(pois) per day)."""

    start = datetime.strptime(user_preferences["daily_start_time"], "%H:%M")
    end = datetime.strptime(user_preferences["daily_end_time"], "%H:%M")
    per_day = max(1, int((end - start).total_seconds() // 60) // slot_minutes(pois))

    return per_day * max(1, user_preferences["number_of_days"])


def result_limits(user_preferences, candidates, pois=None):
    """(min, max) number of places to ask for: 2-3x the visits that fit the trip."""

    needed = visits_needed(user_preferences, pois)
    maximum = min(RECOMMEND_MAX, math.ceil(needed * RECOMMEND_MAX_FACTOR), candidates)
    minimum = min(maximum, math.ceil(needed * RECOMMEND_MIN_FACTOR))

    return minimum, maximum


def top_results(response: RecommendResponse, maximum: int) -> RecommendResponse:
    """Keep every mandatory place and the best others, up to maximum (input is sorted)."""

    places = sorted(
        response.recommended_places,
        key=lambda r: (not r.mandatory, -r.recommendation_score, r.poi_id),
    )
    mandatory = [r for r in places if r.mandatory]
    others = [r for r in places if not r.mandatory][: max(0, maximum - len(mandatory))]

    return RecommendResponse(recommended_places=mandatory + others)


def category_cap(user_preferences, pois=None):
    """Max places per category, or None when the user lists fewer than two categories."""

    if len(set(user_preferences.get("preferred_categories", []))) < 2:
        return None

    return max(1, math.ceil(visits_needed(user_preferences, pois) * RECOMMEND_CATEGORY_SHARE))


def diversify(response: RecommendResponse, pois, user_preferences):
    base = category_cap(user_preferences, pois)

    if base is None:
        return response, []

    needed = visits_needed(user_preferences, pois)
    category = {poi["poi_id"]: poi["category"] for poi in pois}
    totals = {}

    for rec in response.recommended_places:
        totals[category[rec.poi_id]] = totals.get(category[rec.poi_id], 0) + 1

    total = len(response.recommended_places)
    caps = {cat: max(base, needed - (total - count)) for cat, count in totals.items()}
    places = sorted(
        response.recommended_places,
        key=lambda r: (not r.mandatory, -r.recommendation_score, r.poi_id),
    )
    counts = {}
    kept, dropped = [], []

    for rec in places:
        cat = category[rec.poi_id]

        if not rec.mandatory and counts.get(cat, 0) >= caps[cat]:
            dropped.append(rec.poi_id)
            continue

        counts[cat] = counts.get(cat, 0) + 1
        kept.append(rec)

    return RecommendResponse(recommended_places=kept), dropped


@contextmanager
def _no_hook(name, input=None):
    yield SimpleNamespace(output=None, meta={})


def _summary(raw):
    places = raw.get("recommended_places", [])
    return {"returned": len(places), "ids": [r.get("poi_id") for r in places]}


def _validated(raw, view, user_preferences, hook, candidate_facts=None):
    with hook("recommend.validate", None) as s:
        try:
            response = validate_recommendations(raw, view, user_preferences, candidate_facts=candidate_facts)
        except ValueError:
            s.meta["rejected"] = True
            raise

        s.output = {
            "accepted": len(response.recommended_places),
            "scores": {r.poi_id: r.recommendation_score for r in response.recommended_places},
        }

    return response


def _canned(
    user_preferences,
    view,
    hook,
    fallback_reason=None,
    *,
    signal_store=None,
    place_stats=None,
    config_path=None,
    candidate_facts=None,
):
    label = "canned_fallback" if fallback_reason else "canned"

    with hook("recommend.llm", {"mode": label, "candidates": len(view)}) as s:
        raw = canned_recommendations(
            user_preferences,
            view,
            signal_store=signal_store,
            place_stats=place_stats,
            config_path=config_path,
            candidate_facts=candidate_facts,
        )
        s.output = _summary(raw)

        if fallback_reason:
            s.meta["fallback"] = True
            s.meta["fallback_reason"] = fallback_reason

    return _validated(raw, view, user_preferences, hook, candidate_facts=candidate_facts), label


def _facts_without_shortlist(user_preferences, pois, *, signal_store=None, place_stats=None, config_path=None):
    cfg = load_gem_config(config_path)
    month = parse_trip_month(user_preferences)
    signal_index = load_signal_index(signal_store)
    stats_map = summarize_place_stats(place_stats, month=month)
    gem_scores = {}
    facts = {}
    for poi in pois:
        pid = poi["poi_id"]
        sig = _lookup_signal(poi, signal_store, signal_index)
        learned = stats_map.get(poi.get("poi_key") or pid) or stats_map.get(pid)
        evaluated = score_candidate_gem(
            poi,
            fit_score=calculate_fit_score(user_preferences, poi),
            signal_row=sig,
            learned_row=learned,
            month=month,
            config=cfg,
            baseline_hazard=_baseline_once(signal_index, month),
        )
        gem_scores[pid] = evaluated["gem_score"]
        facts[pid] = evaluated["facts"]
    return gem_scores, facts


def select(
    user_preferences,
    pois,
    mode=None,
    *,
    fallback=None,
    stage_hook=None,
    shortlist=True,
    use_cache=None,
    signal_store=None,
    place_stats=None,
    config_path=None,
) -> Selection:
    _validate_select_preferences(user_preferences)
    required = tuple(f for f in CONTRACT_FIELDS if f != "description")
    _validate_pois(pois, required)

    mode = get_mode(mode)
    fallback = get_fallback(fallback)
    hook = stage_hook or _no_hook

    with hook("recommend.shortlist", {"candidates": len(pois)}) as s:
        if shortlist:
            selected = build_shortlist(
                user_preferences,
                pois,
                signal_store=signal_store,
                place_stats=place_stats,
                config_path=config_path,
            )
        else:
            gem_scores, facts = _facts_without_shortlist(
                user_preferences,
                pois,
                signal_store=signal_store,
                place_stats=place_stats,
                config_path=config_path,
            )
            selected = Shortlist(
                pois=list(pois),
                reserve_ids=[],
                stats={"input": len(pois), "output": len(pois)},
                gem_scores=gem_scores,
                facts=facts,
            )

        s.output = selected.stats

    view = [_contract_view(poi) for poi in selected.pois]
    minimum, maximum = result_limits(user_preferences, len(view), view)
    needed = visits_needed(user_preferences, view)
    candidate_facts = selected.facts

    def done(response, label, attempts, cache_hit=False):
        diverse, capped = diversify(response, view, user_preferences)

        return Selection(
            response=top_results(diverse, maximum),
            mode=label,
            shortlist=selected,
            attempts=attempts,
            min_results=minimum,
            max_results=maximum,
            visits_needed=needed,
            capped_ids=capped,
            cache_hit=cache_hit,
        )

    if mode == "canned":
        response, label = _canned(
            user_preferences,
            view,
            hook,
            signal_store=signal_store,
            place_stats=place_stats,
            config_path=config_path,
            candidate_facts=candidate_facts,
        )
        return done(response, label, 1)

    caching = cache_enabled(use_cache)
    key = cache_key(user_preferences, view, minimum, maximum) if caching else None

    if caching:
        with _CACHE_LOCK:
            cached = copy.deepcopy(_CACHE.get(key))

        if cached is not None:
            with hook("recommend.llm", {"mode": "live", "attempt": 0, "candidates": len(view)}) as s:
                s.output = _summary(cached)
                s.meta["cache_hit"] = True

            return done(
                _validated(cached, view, user_preferences, hook, candidate_facts=candidate_facts),
                "live",
                0,
                cache_hit=True,
            )

    last_error = None
    attempts = 0

    for attempt in range(1, RECOMMENDER_RETRIES + 2):
        attempts = attempt
        stats = {}

        try:
            with hook(
                "recommend.llm",
                {"mode": "live", "attempt": attempt, "candidates": len(view),
                 "min_results": minimum, "max_results": maximum},
            ) as s:
                try:
                    raw = get_recommendations(
                        user_preferences,
                        view,
                        min_results=minimum,
                        max_results=maximum,
                        stats=stats,
                        candidate_facts=candidate_facts,
                    )
                except ValueError:
                    s.meta["rejected"] = True
                    raise
                finally:
                    s.meta.update(stats)

                s.output = _summary(raw)

                if caching:
                    s.meta["cache_hit"] = False

            response = _validated(raw, view, user_preferences, hook, candidate_facts=candidate_facts)

            if caching:
                with _CACHE_LOCK:
                    _CACHE[key] = copy.deepcopy(raw)
        except ValueError as e:
            last_error = e
            continue
        except RuntimeError as e:
            last_error = e
            break

        return done(response, "live", attempts)

    if fallback == "canned":
        response, label = _canned(
            user_preferences,
            view,
            hook,
            fallback_reason=str(last_error),
            signal_store=signal_store,
            place_stats=place_stats,
            config_path=config_path,
            candidate_facts=candidate_facts,
        )
        return done(response, label, attempts)

    raise RecommenderUnavailable(
        f"Live recommender failed after {attempts} attempt(s): {last_error}. "
        "Set RECOMMENDER_FALLBACK=canned to fall back to the offline ranking."
    ) from last_error
