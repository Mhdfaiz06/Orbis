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

import math
import os
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from types import SimpleNamespace

from .canned import canned_recommendations
from .models import POI, RecommendResponse
from .recommendation import get_recommendations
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
RECOMMEND_MIN_FACTOR = _env_float("RECOMMEND_MIN_FACTOR", 2.0)
RECOMMEND_MAX_FACTOR = _env_float("RECOMMEND_MAX_FACTOR", 3.0)
RECOMMEND_MAX = _env_int("RECOMMEND_MAX", 40)

# When the user lists two or more preferred categories, no single category
# may hold more than this share of the estimated visits (must-visits exempt).
RECOMMEND_CATEGORY_SHARE = _env_float("RECOMMEND_CATEGORY_SHARE", 0.6)

CONTRACT_FIELDS = tuple(POI.model_fields)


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
    # Places dropped by the diversity cap (lowest-scored of an over-full category).
    capped_ids: list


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


def visits_needed(user_preferences):
    """Rough number of visits that fit the trip (RECOMMEND_SLOT_MINUTES per stop)."""

    start = datetime.strptime(user_preferences["daily_start_time"], "%H:%M")
    end = datetime.strptime(user_preferences["daily_end_time"], "%H:%M")
    per_day = max(1, int((end - start).total_seconds() // 60) // RECOMMEND_SLOT_MINUTES)

    return per_day * max(1, user_preferences["number_of_days"])


def result_limits(user_preferences, candidates):
    """(min, max) number of places to ask for: 2-3x the visits that fit the trip."""

    needed = visits_needed(user_preferences)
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


def category_cap(user_preferences):
    """Max places per category, or None when the user lists fewer than two categories."""

    if len(set(user_preferences.get("preferred_categories", []))) < 2:
        return None

    return max(1, math.ceil(visits_needed(user_preferences) * RECOMMEND_CATEGORY_SHARE))


def diversify(response: RecommendResponse, pois, user_preferences):
    """
    Apply the category cap: keep the best-scored places of each category up
    to the cap; must-visits always stay (and count towards it).

    Returns (response, dropped poi_ids). The scheduler then cannot fill a
    trip with one category when the user asked for several.
    """

    cap = category_cap(user_preferences)

    if cap is None:
        return response, []

    category = {poi["poi_id"]: poi["category"] for poi in pois}
    places = sorted(
        response.recommended_places,
        key=lambda r: (not r.mandatory, -r.recommendation_score, r.poi_id),
    )
    counts = {}
    kept, dropped = [], []

    for rec in places:
        cat = category[rec.poi_id]

        if not rec.mandatory and counts.get(cat, 0) >= cap:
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


def select(user_preferences, pois, mode=None, *, fallback=None, stage_hook=None, shortlist=True) -> Selection:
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
    minimum, maximum = result_limits(user_preferences, len(view))

    def done(response, label, attempts):
        diverse, capped = diversify(response, view, user_preferences)

        return Selection(
            response=top_results(diverse, maximum),
            mode=label,
            shortlist=selected,
            attempts=attempts,
            min_results=minimum,
            max_results=maximum,
            capped_ids=capped,
        )

    if mode == "canned":
        response, label = _canned(user_preferences, view, hook)
        return done(response, label, 1)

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

            response = _validated(raw, view, user_preferences, hook)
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
