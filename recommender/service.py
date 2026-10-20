"""
In-process entry point for the recommender.

The backend calls recommend(...) directly; the FastAPI app in
main.py uses the same function. RECOMMENDER_MODE selects the path:

    live   - Gemini ranks the candidate list (needs GEMINI_API_KEY)
    canned - deterministic offline rules (demo fallback)

The validator runs on both paths.
"""

import os

from .canned import canned_recommendations
from .models import RecommendResponse
from .recommendation import get_recommendations
from .validator import validate_recommendations

RECOMMENDER_MODES = ("live", "canned")


def get_mode(mode=None):
    """Resolve the mode from the argument or RECOMMENDER_MODE (default live)."""

    resolved = (mode or os.getenv("RECOMMENDER_MODE") or "live").strip().lower()

    if resolved not in RECOMMENDER_MODES:
        raise ValueError(
            f"Unknown RECOMMENDER_MODE '{resolved}'. "
            f"Expected one of: {', '.join(RECOMMENDER_MODES)}."
        )

    return resolved


def generate(user_preferences, pois, mode=None):
    """Return the unvalidated result dict for the selected mode."""

    if get_mode(mode) == "canned":
        return canned_recommendations(user_preferences, pois)

    return get_recommendations(user_preferences, pois)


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
