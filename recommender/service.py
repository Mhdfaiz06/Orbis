"""
In-process entry point for the recommender.

RECOMMENDER_MODE selects the path:

    live   - Gemini ranks the candidate list (needs GEMINI_API_KEY)
    canned - deterministic offline rules (demo fallback)

The validator runs on both paths.

recommend(...)  ranks exactly the POIs it is given (used by the
                standalone FastAPI app in main.py).
select(...)     the backend chain: deterministic shortlist -> LLM
                (one retry on an invalid reply) -> validator -> diversity
                cap -> top results. After the retry it raises RecommenderUnavailable
                (HTTP 502), unless RECOMMENDER_FALLBACK=canned, in which
                case the canned ranking is used and labelled
                mode="canned_fallback".
"""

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

from .canned import canned_recommendations
from .models import POI, RecommendResponse
from .recommendation import MODEL, get_recommendations
from .shortlist import Shortlist, _env_float, _env_int, build_shortlist
from .validator import validate_recommendations

RECOMMENDER_MODES = ("live", "canned")
RECOMMENDER_FALLBACKS = ("none", "canned")

# Invalid live replies are retried this many times before failing.
RECOMMENDER_RETRIES = _env_int("RECOMMENDER_RETRIES", 1)

# Rough minutes per stop (visit + travel) used to estimate how many
# visits fit in a day; the LLM is asked for MIN..MAX times that many
# places so the scheduler can choose.
RECOMMEND_SLOT_MINUTES = _env_int("RECOMMEND_SLOT_MINUTES", 75)
# With a candidate list, a stop = the median candidate visit duration plus this
# travel allowance (Munnar OSRM legs are mostly 5-20 min), never below the minimum.
RECOMMEND_TRAVEL_MINUTES = _env_int("RECOMMEND_TRAVEL_MINUTES", 15)
RECOMMEND_MIN_SLOT_MINUTES = _env_int("RECOMMEND_MIN_SLOT_MINUTES", 30)
RECOMMEND_MIN_FACTOR = _env_float("RECOMMEND_MIN_FACTOR", 2.0)
RECOMMEND_MAX_FACTOR = _env_float("RECOMMEND_MAX_FACTOR", 3.0)
RECOMMEND_MAX = _env_int("RECOMMEND_MAX", 40)

# When the user lists two or more preferred categories, no single category
# may hold more than this share of the estimated visits (must-visits exempt).
RECOMMEND_CATEGORY_SHARE = _env_float("RECOMMEND_CATEGORY_SHARE", 0.6)

CONTRACT_FIELDS = tuple(POI.model_fields)

# RECOMMENDER_CACHE=1: reuse a live Gemini reply for the same preferences,
# shortlist and model (in-memory, per process). The cached reply is
# validated again on every hit.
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
    # Estimated visits for the trip (from the shortlist's visit durations).
    visits_needed: int
    # Places dropped by the diversity cap (lowest-scored of an over-full category).
    capped_ids: list
    # The live reply came from RECOMMENDER_CACHE (validated again).
    cache_hit: bool = False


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


def generate(user_preferences, pois, mode=None, min_results=None, max_results=None, stats=None):
    """Return the unvalidated result dict for the selected mode."""

    if get_mode(mode) == "canned":
        return canned_recommendations(user_preferences, pois)

    return get_recommendations(
        user_preferences, pois, min_results=min_results, max_results=max_results, stats=stats
    )


def recommend(user_preferences, pois, mode=None) -> RecommendResponse:
    """
    Rank the given POIs and validate the result against them.

    Raises RuntimeError if the LLM call fails and ValueError if the
    reply is invalid (unknown ids, bad scores, missing must-visits).
    """

    if not pois:
        raise ValueError("No candidate POIs were provided.")

    result = generate(user_preferences, pois, mode)

    return validate_recommendations(result, pois, user_preferences)


def slot_minutes(pois=None):
    """
    Minutes per stop: median visit duration of the candidates + travel
    allowance; RECOMMEND_SLOT_MINUTES when no durations are known.
    """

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
    """
    Apply the category cap: keep the best-scored places of each category up
    to the cap; must-visits always stay (and count towards it).

    Returns (response, dropped poi_ids). The scheduler then cannot fill a
    trip with one category when the user asked for several.

    The cap never drops a place that is needed to fill the trip: per
    category it is max(share x visits, visits - places of the other
    categories). Example: a 3-day heritage + religious + museum trip in
    Munnar (no historical places, 2 museums) keeps 19 worship sites, not 13,
    so day 3 is not left empty.
    """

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


def _validated(raw, view, user_preferences, hook):
    with hook("recommend.validate", None) as s:
        try:
            response = validate_recommendations(raw, view, user_preferences)
        except ValueError:
            s.meta["rejected"] = True
            raise

        s.output = {
            "accepted": len(response.recommended_places),
            "scores": {r.poi_id: r.recommendation_score for r in response.recommended_places},
        }

    return response


def _canned(user_preferences, view, hook, fallback_reason=None):
    label = "canned_fallback" if fallback_reason else "canned"

    with hook("recommend.llm", {"mode": label, "candidates": len(view)}) as s:
        raw = canned_recommendations(user_preferences, view)
        s.output = _summary(raw)

        if fallback_reason:
            s.meta["fallback"] = True
            s.meta["fallback_reason"] = fallback_reason

    return _validated(raw, view, user_preferences, hook), label


def select(
    user_preferences, pois, mode=None, *, fallback=None, stage_hook=None, shortlist=True, use_cache=None
) -> Selection:
    """
    Shortlist, rank and validate.

    stage_hook(name, input) is a context manager yielding an object with
    mutable .output and .meta (the backend passes its trace span); it is
    called for recommend.shortlist, recommend.llm (once per attempt) and
    recommend.validate. Rejected attempts set meta.rejected=True.

    Raises ValueError if a canned result fails validation and
    RecommenderUnavailable if live mode gives no valid reply.
    """

    if not pois:
        raise ValueError("No candidate POIs were provided.")

    mode = get_mode(mode)
    fallback = get_fallback(fallback)
    hook = stage_hook or _no_hook

    with hook("recommend.shortlist", {"candidates": len(pois)}) as s:
        if shortlist:
            selected = build_shortlist(user_preferences, pois)
        else:
            selected = Shortlist(pois=list(pois), reserve_ids=[], stats={"input": len(pois), "output": len(pois)})

        s.output = selected.stats

    # The recommender only ever sees the contract fields.
    view = [{key: poi[key] for key in CONTRACT_FIELDS} for poi in selected.pois]
    minimum, maximum = result_limits(user_preferences, len(view), view)
    needed = visits_needed(user_preferences, view)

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
        response, label = _canned(user_preferences, view, hook)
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

            return done(_validated(cached, view, user_preferences, hook), "live", 0, cache_hit=True)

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
                        user_preferences, view, min_results=minimum, max_results=maximum, stats=stats
                    )
                except ValueError:
                    # Malformed or ungrounded reply (bad JSON, unknown id, renamed POI).
                    s.meta["rejected"] = True
                    raise
                finally:
                    s.meta.update(stats)

                s.output = _summary(raw)

                if caching:
                    s.meta["cache_hit"] = False

            response = _validated(raw, view, user_preferences, hook)

            if caching:
                with _CACHE_LOCK:
                    _CACHE[key] = copy.deepcopy(raw)
        except ValueError as e:
            last_error = e
            continue
        except RuntimeError as e:
            # Gemini unreachable or key missing: retrying the same call will not help.
            last_error = e
            break

        return done(response, "live", attempts)

    if fallback == "canned":
        response, label = _canned(user_preferences, view, hook, fallback_reason=str(last_error))
        return done(response, label, attempts)

    raise RecommenderUnavailable(
        f"Live recommender failed after {attempts} attempt(s): {last_error}. "
        "Set RECOMMENDER_FALLBACK=canned to fall back to the offline ranking."
    ) from last_error
