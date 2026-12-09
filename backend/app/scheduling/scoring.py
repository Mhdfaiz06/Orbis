from __future__ import annotations

import math
import os
from dataclasses import dataclass
from datetime import datetime
from typing import Callable, Optional

from .models import POI, Route, Visit


MAX_LEG_MINUTES = float(os.getenv("MAX_LEG_MINUTES", "45"))
DAILY_TRAVEL_SHARE_CAP = float(os.getenv("DAILY_TRAVEL_SHARE_CAP", "0.35"))

TimeMultiplier = Callable[[POI, datetime], float]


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

    long_leg: float = 1.0
    travel_share: float = 1.0


@dataclass(frozen=True)
class ScoringConfig:
    preference_scale: float = 1.0
    visit_reward_scale: float = 1.0

    travel_time_scale: float = 60.0
    travel_distance_scale: float = 10.0

    waiting_time_scale: float = 60.0
    monetary_cost_scale: float = 1000.0

    stability_scale: float = 1.0

    max_leg_minutes: float = MAX_LEG_MINUTES
    travel_share_cap: float = DAILY_TRAVEL_SHARE_CAP

    time_multiplier: Optional[TimeMultiplier] = None

    route_bonus: Optional[bool] = None
    co_visits: Optional[dict[tuple[str, str], int]] = None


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


# time-of-day multiplier hook (crowd / peak hours); 1.0 when no hook is set

def time_multiplier(
    poi: POI,
    arrival: datetime,
    config: Optional[ScoringConfig] = None,
) -> float:
    hook = config.time_multiplier if config is not None else None

    if hook is None:
        return 1.0

    return float(hook(poi, arrival))


# route quality: long legs and the share of the day spent driving

def visit_minutes(route: Route) -> int:
    return sum(visit.visit_duration() for visit in route.visits)


def travel_share(route: Route) -> float:
    travel = calculate_total_travel_time(route)
    total = travel + visit_minutes(route)

    return travel / total if total else 0.0


def long_leg_minutes(route: Route, max_leg_minutes: float = MAX_LEG_MINUTES) -> float:
    return sum(
        max(0.0, visit.travel_time_from_previous - max_leg_minutes)
        for visit in route.visits
    )


def travel_share_excess(route: Route, cap: float = DAILY_TRAVEL_SHARE_CAP) -> float:
    return max(0.0, travel_share(route) - cap)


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


def _route_bonus_enabled(config: ScoringConfig) -> bool:
    if config.route_bonus is not None:
        return bool(config.route_bonus)

    return os.getenv("ROUTE_BONUS", "").strip().lower() == "true"


def calculate_route_bonus(
    route: Route,
    config: Optional[ScoringConfig] = None,
) -> float:
    """Tie-breaker bonus for adjacent (a, b) stop pairs in co_visits when ROUTE_BONUS is enabled."""

    if config is None:
        config = ScoringConfig()

    if not _route_bonus_enabled(config) or not config.co_visits:
        return 0.0

    bonus = 0.0
    for prev_visit, next_visit in zip(route.visits, route.visits[1:]):
        count = config.co_visits.get((prev_visit.poi.id, next_visit.poi.id), 0)
        if count > 0:
            bonus += min(0.1, 0.02 * math.log1p(count))

    return bonus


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

    if config.time_multiplier is None:
        preference_total = calculate_preference_score(route)
        visit_total = calculate_visit_reward(route)
    else:
        factors = [time_multiplier(v.poi, v.arrival_time, config) for v in route.visits]
        preference_total = sum(f * get_poi_preference_score(v.poi) for f, v in zip(factors, route.visits))
        visit_total = sum(factors)

    preference = normalize(
        preference_total,
        config.preference_scale,
    )

    visit_reward = normalize(
        visit_total,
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

    long_legs = normalize(
        long_leg_minutes(route, config.max_leg_minutes),
        config.travel_time_scale,
    )

    share_excess = travel_share_excess(route, config.travel_share_cap)

    # final objective

    score = (
        weights.preference * preference
        + weights.visit_reward * visit_reward
        + weights.stability * stability
        - weights.travel_time * travel_time
        - weights.travel_distance * travel_distance
        - weights.waiting_time * waiting_time
        - weights.monetary_cost * monetary_cost
        - weights.long_leg * long_legs
        - weights.travel_share * share_excess
    )

    bonus = calculate_route_bonus(route, config)
    if bonus:
        score += bonus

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
