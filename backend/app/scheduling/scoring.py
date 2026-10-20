from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from .models import POI, Route, Visit


# ============================================================
# CONFIGURATION
# ============================================================

@dataclass(frozen=True)
class ScoringWeights:
    """
    Configurable objective weights.

    These are deliberately configurable rather than fixed
    project-wide values. The final weights can be tuned after
    testing and validation.
    """

    preference: float = 1.0
    visit_reward: float = 1.0

    travel_time: float = 1.0
    travel_distance: float = 0.5

    waiting_time: float = 0.5
    monetary_cost: float = 0.5

    stability: float = 1.0


@dataclass(frozen=True)
class ScoringConfig:
    """
    Additional parameters used for normalizing scores.

    Normalization prevents one metric such as distance or
    money from dominating simply because it has larger numbers.
    """

    preference_scale: float = 1.0
    visit_reward_scale: float = 1.0

    travel_time_scale: float = 60.0
    travel_distance_scale: float = 10.0

    waiting_time_scale: float = 60.0
    monetary_cost_scale: float = 1000.0

    stability_scale: float = 1.0


# ============================================================
# BASIC METRICS
# ============================================================

def calculate_total_travel_time(route: Route) -> int:
    """
    Total travel time for the route in minutes.
    """

    return sum(
        visit.travel_time_from_previous
        for visit in route.visits
    )


def calculate_total_travel_distance(route: Route) -> float:
    """
    Total travel distance for the route in kilometres.
    """

    return sum(
        visit.travel_distance_from_previous
        for visit in route.visits
    )


def calculate_total_waiting_time(route: Route) -> int:
    """
    Total waiting time caused by arriving before a POI opens.
    """

    return sum(
        visit.waiting_time_minutes
        for visit in route.visits
    )


def calculate_total_cost(route: Route) -> float:
    """
    Total POI entry/visit cost.

    Travel/fuel cost can be added later if the project model
    includes it.
    """

    return sum(
        visit.poi.entry_cost
        for visit in route.visits
    )


def calculate_visit_count(route: Route) -> int:
    """Number of scheduled POIs."""

    return len(route.visits)


# ============================================================
# PREFERENCE SCORE
# ============================================================

def get_poi_preference_score(poi: POI) -> float:
    """
    Read the preference score associated with a POI.

    The score is expected to come from upstream preference
    processing, such as the LLM/user-preference module.

    If no preference score is available, use 0.
    """

    value = getattr(
        poi,
        "preference_score",
        0.0,
    )

    if value is None:
        return 0.0

    return float(value)


def calculate_preference_score(route: Route) -> float:
    """
    Sum preference values of scheduled POIs.
    """

    return sum(
        get_poi_preference_score(visit.poi)
        for visit in route.visits
    )


# ============================================================
# STABILITY
# ============================================================

def calculate_stability_score(
    route: Route,
    previous_route: Optional[Route] = None,
) -> float:
    """
    Measure how much of the previous route remains unchanged.

    This is particularly useful during Phase 2 replanning.

    A value of 1 means the scheduled POI sequence is identical.

    A value of 0 means none of the previous POIs remain in the
    same relative position.

    If there is no previous route, stability is neutral.
    """

    if previous_route is None:
        return 0.0

    if not previous_route.visits:
        return 0.0

    if not route.visits:
        return 0.0

    previous_ids = [
        visit.poi.id
        for visit in previous_route.visits
    ]

    current_ids = [
        visit.poi.id
        for visit in route.visits
    ]

    common = min(
        len(previous_ids),
        len(current_ids),
    )

    if common == 0:
        return 0.0

    same_position = sum(
        1
        for i in range(common)
        if previous_ids[i] == current_ids[i]
    )

    return same_position / len(previous_ids)


# ============================================================
# NORMALIZATION
# ============================================================

def normalize(
    value: float,
    scale: float,
) -> float:
    """
    Convert a raw metric to a roughly comparable scale.

    Values are not clipped because retaining magnitude can be
    useful during optimization.
    """

    if scale <= 0:
        raise ValueError(
            "Normalization scale must be greater than zero."
        )

    return value / scale


# ============================================================
# POSITIVE REWARDS
# ============================================================

def calculate_visit_reward(
    route: Route,
) -> float:
    """
    Reward for successfully scheduling useful POIs.

    Every feasible visit contributes one unit.
    Preference is handled separately.
    """

    return float(
        calculate_visit_count(route)
    )


# ============================================================
# ROUTE SCORE
# ============================================================

def calculate_route_score(
    route: Route,
    weights: Optional[ScoringWeights] = None,
    config: Optional[ScoringConfig] = None,
    previous_route: Optional[Route] = None,
) -> float:
    """
    Calculate the optimization objective for a route.

    Higher score = better route.

    Positive components:
        - preference satisfaction
        - number of useful visits
        - route stability

    Negative components:
        - travel time
        - travel distance
        - waiting time
        - monetary cost

    IMPORTANT:
        This function assumes that the route has already passed
        the hard feasibility checks in constraints.py.
    """

    if weights is None:
        weights = ScoringWeights()

    if config is None:
        config = ScoringConfig()

    # --------------------------------------------------------
    # Positive components
    # --------------------------------------------------------

    preference = normalize(
        calculate_preference_score(route),
        config.preference_scale,
    )

    visit_reward = normalize(
        calculate_visit_reward(route),
        config.visit_reward_scale,
    )

    stability = normalize(
        calculate_stability_score(
            route,
            previous_route,
        ),
        config.stability_scale,
    )

    # --------------------------------------------------------
    # Negative components
    # --------------------------------------------------------

    travel_time = normalize(
        calculate_total_travel_time(route),
        config.travel_time_scale,
    )

    travel_distance = normalize(
        calculate_total_travel_distance(route),
        config.travel_distance_scale,
    )

    waiting_time = normalize(
        calculate_total_waiting_time(route),
        config.waiting_time_scale,
    )

    monetary_cost = normalize(
        calculate_total_cost(route),
        config.monetary_cost_scale,
    )

    # --------------------------------------------------------
    # Final objective
    # --------------------------------------------------------

    score = (
        weights.preference * preference
        + weights.visit_reward * visit_reward
        + weights.stability * stability
        - weights.travel_time * travel_time
        - weights.travel_distance * travel_distance
        - weights.waiting_time * waiting_time
        - weights.monetary_cost * monetary_cost
    )

    return score


# ============================================================
# ROUTE COMPARISON
# ============================================================

def compare_routes(
    candidate: Route,
    current: Route,
    weights: Optional[ScoringWeights] = None,
    config: Optional[ScoringConfig] = None,
    previous_route: Optional[Route] = None,
) -> float:
    """
    Calculate how much better/worse the candidate is.

    Positive value:
        candidate is better.

    Negative value:
        candidate is worse.

    Zero:
        equal score.
    """

    candidate_score = calculate_route_score(
        route=candidate,
        weights=weights,
        config=config,
        previous_route=previous_route,
    )

    current_score = calculate_route_score(
        route=current,
        weights=weights,
        config=config,
        previous_route=previous_route,
    )

    return candidate_score - current_score


# ============================================================
# INSERTION SCORE
# ============================================================

def calculate_insertion_score(
    route_before: Route,
    route_after: Route,
    weights: Optional[ScoringWeights] = None,
    config: Optional[ScoringConfig] = None,
) -> float:
    """
    Calculate the improvement caused by inserting a POI.

    This is useful for Phase 1 insertion.

        positive → insertion improves route
        negative → insertion makes route worse
    """

    before_score = calculate_route_score(
        route_before,
        weights,
        config,
    )

    after_score = calculate_route_score(
        route_after,
        weights,
        config,
    )

    return after_score - before_score
