from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from .models import POI, Route, Visit


# configuration

@dataclass(frozen=True)
class ScoringWeights:
    preference: float = 1.0
    visit_reward: float = 1.0

    travel_time: float = 1.0
    travel_distance: float = 0.5

    waiting_time: float = 0.5
    monetary_cost: float = 0.5

    stability: float = 1.0


@dataclass(frozen=True)
class ScoringConfig:
    preference_scale: float = 1.0
    visit_reward_scale: float = 1.0

    travel_time_scale: float = 60.0
    travel_distance_scale: float = 10.0

    waiting_time_scale: float = 60.0
    monetary_cost_scale: float = 1000.0

    stability_scale: float = 1.0


# basic metrics

def calculate_total_travel_time(route: Route) -> int:
    return sum(
        visit.travel_time_from_previous
        for visit in route.visits
    )


def calculate_total_travel_distance(route: Route) -> float:
    return sum(
        visit.travel_distance_from_previous
        for visit in route.visits
    )


def calculate_total_waiting_time(route: Route) -> int:
    return sum(
        visit.waiting_time_minutes
        for visit in route.visits
    )


def calculate_total_cost(route: Route) -> float:
    return sum(
        visit.poi.entry_cost
        for visit in route.visits
    )


def calculate_visit_count(route: Route) -> int:
    """Number of scheduled POIs."""

    return len(route.visits)


# preference score

def get_poi_preference_score(poi: POI) -> float:
    value = getattr(
        poi,
        "preference_score",
        0.0,
    )

    if value is None:
        return 0.0

    return float(value)


def calculate_preference_score(route: Route) -> float:
    return sum(
        get_poi_preference_score(visit.poi)
        for visit in route.visits
    )


# stability

def calculate_stability_score(
    route: Route,
    previous_route: Optional[Route] = None,
) -> float:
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


# normalization

def normalize(
    value: float,
    scale: float,
) -> float:
    if scale <= 0:
        raise ValueError(
            "Normalization scale must be greater than zero."
        )

    return value / scale


# positive rewards

def calculate_visit_reward(
    route: Route,
) -> float:
    return float(
        calculate_visit_count(route)
    )


# route score

def calculate_route_score(
    route: Route,
    weights: Optional[ScoringWeights] = None,
    config: Optional[ScoringConfig] = None,
    previous_route: Optional[Route] = None,
) -> float:
    if weights is None:
        weights = ScoringWeights()

    if config is None:
        config = ScoringConfig()

    # positive components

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

    # negative components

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

    # final objective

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


# route comparison

def compare_routes(
    candidate: Route,
    current: Route,
    weights: Optional[ScoringWeights] = None,
    config: Optional[ScoringConfig] = None,
    previous_route: Optional[Route] = None,
) -> float:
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


# insertion score

def calculate_insertion_score(
    route_before: Route,
    route_after: Route,
    weights: Optional[ScoringWeights] = None,
    config: Optional[ScoringConfig] = None,
) -> float:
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
