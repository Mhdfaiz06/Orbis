from __future__ import annotations

from dataclasses import dataclass
from math import hypot
from random import Random
from typing import Optional, Sequence

from ..models import (
    Disruption,
    Itinerary,
    POI,
    Route,
    TripRequest,
    Visit,
    VisitStatus,
)


# configuration


@dataclass
class DestroyConfig:
    removal_count: int = 2

    removal_fraction: float = 0.20

    max_removals: Optional[int] = None

    allow_mandatory_removal: bool = False

    allow_locked_removal: bool = False

    allow_completed_removal: bool = False

    geographic_weight: float = 0.50
    temporal_weight: float = 0.20
    category_weight: float = 0.30

    preference_weight: float = 0.35
    travel_weight: float = 0.30
    time_weight: float = 0.20
    cost_weight: float = 0.15

    random_seed: Optional[int] = None


@dataclass
class DestroyResult:
    route: Route

    removed_visits: list[Visit]

    removed_poi_ids: list[str]

    operator: str

    reason: str = ""


# basic helpers


def _poi_is_mandatory(
    visit: Visit,
    request: Optional[TripRequest],
) -> bool:
    if visit.poi.is_mandatory:
        return True

    if request is not None:
        return visit.poi.id in set(request.must_visit)

    return False


def _visit_is_protected(
    visit: Visit,
    request: Optional[TripRequest],
    config: DestroyConfig,
) -> bool:
    # locked visit

    if visit.locked and not config.allow_locked_removal:
        return True

    # poi-level lock

    if visit.poi.is_locked and not config.allow_locked_removal:
        return True

    # completed visit

    if (
        visit.status == VisitStatus.COMPLETED
        and not config.allow_completed_removal
    ):
        return True

    # mandatory poi

    if (
        _poi_is_mandatory(visit, request)
        and not config.allow_mandatory_removal
    ):
        return True

    return False


def get_removable_visits(
    route: Route,
    request: Optional[TripRequest] = None,
    config: Optional[DestroyConfig] = None,
) -> list[Visit]:
    if config is None:
        config = DestroyConfig()

    return [
        visit
        for visit in route.visits
        if not _visit_is_protected(
            visit,
            request,
            config,
        )
    ]


def _calculate_removal_count(
    available_count: int,
    config: DestroyConfig,
    requested_count: Optional[int] = None,
) -> int:
    if available_count <= 0:
        return 0

    if requested_count is not None:
        count = requested_count

    elif config.removal_count > 0:
        count = config.removal_count

    else:
        count = max(
            1,
            round(
                available_count
                * config.removal_fraction
            ),
        )

    count = max(1, count)

    if config.max_removals is not None:
        count = min(
            count,
            config.max_removals,
        )

    return min(
        count,
        available_count,
    )


def _route_without_visits(
    route: Route,
    removed_ids: set[str],
) -> Route:
    remaining_visits = [
        visit
        for visit in route.visits
        if visit.poi.id not in removed_ids
    ]

    return Route(
        visits=remaining_visits,
        total_cost=0.0,
        total_distance_km=0.0,
        total_travel_time_minutes=0,
        total_waiting_time_minutes=0,
        score=0.0,
    )


# random removal


def random_removal(
    route: Route,
    request: Optional[TripRequest] = None,
    config: Optional[DestroyConfig] = None,
    count: Optional[int] = None,
    rng: Optional[Random] = None,
) -> DestroyResult:
    if config is None:
        config = DestroyConfig()

    if rng is None:
        rng = Random(config.random_seed)

    removable = get_removable_visits(
        route,
        request,
        config,
    )

    removal_count = _calculate_removal_count(
        len(removable),
        config,
        count,
    )

    if removal_count == 0:
        return DestroyResult(
            route=route,
            removed_visits=[],
            removed_poi_ids=[],
            operator="random_removal",
            reason="No removable visits were available.",
        )

    selected = rng.sample(
        removable,
        removal_count,
    )

    removed_ids = {
        visit.poi.id
        for visit in selected
    }

    new_route = _route_without_visits(
        route,
        removed_ids,
    )

    return DestroyResult(
        route=new_route,
        removed_visits=selected,
        removed_poi_ids=[
            visit.poi.id
            for visit in selected
        ],
        operator="random_removal",
        reason="Random exploration of removable visits.",
    )


# worst removal


def _normalise(
    value: float,
    minimum: float,
    maximum: float,
) -> float:
    if maximum <= minimum:
        return 0.0

    return (
        (value - minimum)
        / (maximum - minimum)
    )


def _estimate_visit_contribution(
    visit: Visit,
) -> float:
    preference = max(
        0.0,
        float(visit.poi.preference_score),
    )

    travel_distance = max(
        0.0,
        float(visit.travel_distance_from_previous),
    )

    travel_time = max(
        0.0,
        float(visit.travel_time_from_previous),
    )

    cost = max(
        0.0,
        float(visit.poi.entry_cost),
    )

    return (
        preference
        - 0.50 * travel_distance
        - 0.10 * travel_time
        - 0.01 * cost
    )


def _worst_removal_score(
    visit: Visit,
    visits: Sequence[Visit],
    config: DestroyConfig,
) -> float:
    preferences = [
        max(
            0.0,
            float(v.poi.preference_score),
        )
        for v in visits
    ]

    distances = [
        max(
            0.0,
            float(v.travel_distance_from_previous),
        )
        for v in visits
    ]

    travel_times = [
        max(
            0.0,
            float(v.travel_time_from_previous),
        )
        for v in visits
    ]

    costs = [
        max(
            0.0,
            float(v.poi.entry_cost),
        )
        for v in visits
    ]

    preference = max(
        0.0,
        float(visit.poi.preference_score),
    )

    distance = max(
        0.0,
        float(visit.travel_distance_from_previous),
    )

    travel_time = max(
        0.0,
        float(visit.travel_time_from_previous),
    )

    cost = max(
        0.0,
        float(visit.poi.entry_cost),
    )

    # normalised components

    preference_norm = _normalise(
        preference,
        min(preferences),
        max(preferences),
    )

    distance_norm = _normalise(
        distance,
        min(distances),
        max(distances),
    )

    time_norm = _normalise(
        travel_time,
        min(travel_times),
        max(travel_times),
    )

    cost_norm = _normalise(
        cost,
        min(costs),
        max(costs),
    )


    return (
        config.preference_weight
        * (1.0 - preference_norm)
        + config.travel_weight
        * distance_norm
        + config.time_weight
        * time_norm
        + config.cost_weight
        * cost_norm
    )


def worst_removal(
    route: Route,
    request: Optional[TripRequest] = None,
    config: Optional[DestroyConfig] = None,
    count: Optional[int] = None,
) -> DestroyResult:
    if config is None:
        config = DestroyConfig()

    removable = get_removable_visits(
        route,
        request,
        config,
    )

    removal_count = _calculate_removal_count(
        len(removable),
        config,
        count,
    )

    if removal_count == 0:
        return DestroyResult(
            route=route,
            removed_visits=[],
            removed_poi_ids=[],
            operator="worst_removal",
            reason="No removable visits were available.",
        )

    scored = [
        (
            visit,
            _worst_removal_score(
                visit,
                removable,
                config,
            ),
        )
        for visit in removable
    ]

    scored.sort(
        key=lambda item: item[1],
        reverse=True,
    )

    selected = [
        visit
        for visit, _score in scored[:removal_count]
    ]

    removed_ids = {
        visit.poi.id
        for visit in selected
    }

    new_route = _route_without_visits(
        route,
        removed_ids,
    )

    return DestroyResult(
        route=new_route,
        removed_visits=selected,
        removed_poi_ids=[
            visit.poi.id
            for visit in selected
        ],
        operator="worst_removal",
        reason=(
            "Removed visits with the weakest "
            "combined heuristic contribution."
        ),
    )


# related removal


def _category_similarity(
    first: POI,
    second: POI,
) -> float:
    first_categories = {
        category.lower()
        for category in first.categories
    }

    second_categories = {
        category.lower()
        for category in second.categories
    }

    if not first_categories or not second_categories:
        return 0.0

    intersection = (
        first_categories
        & second_categories
    )

    union = (
        first_categories
        | second_categories
    )

    if not union:
        return 0.0

    return len(intersection) / len(union)


def _geographic_similarity(
    first: POI,
    second: POI,
) -> float:
    lat_difference = (
        first.location.latitude
        - second.location.latitude
    )

    lon_difference = (
        first.location.longitude
        - second.location.longitude
    )

    distance = hypot(
        lat_difference,
        lon_difference,
    )

    if distance <= 0.0:
        return 1.0

    return 1.0 / (1.0 + distance * 100.0)


def _temporal_similarity(
    first: Visit,
    second: Visit,
) -> float:
    difference = abs(
        (
            first.arrival_time
            - second.arrival_time
        ).total_seconds()
    ) / 60.0

    if difference <= 0.0:
        return 1.0

    return 1.0 / (
        1.0 + difference / 60.0
    )


def _relatedness(
    first: Visit,
    second: Visit,
    config: DestroyConfig,
) -> float:
    geographic = _geographic_similarity(
        first.poi,
        second.poi,
    )

    temporal = _temporal_similarity(
        first,
        second,
    )

    category = _category_similarity(
        first.poi,
        second.poi,
    )

    return (
        config.geographic_weight
        * geographic
        + config.temporal_weight
        * temporal
        + config.category_weight
        * category
    )


def related_removal(
    route: Route,
    request: Optional[TripRequest] = None,
    config: Optional[DestroyConfig] = None,
    count: Optional[int] = None,
    rng: Optional[Random] = None,
) -> DestroyResult:
    if config is None:
        config = DestroyConfig()

    if rng is None:
        rng = Random(config.random_seed)

    removable = get_removable_visits(
        route,
        request,
        config,
    )

    removal_count = _calculate_removal_count(
        len(removable),
        config,
        count,
    )

    if removal_count == 0:
        return DestroyResult(
            route=route,
            removed_visits=[],
            removed_poi_ids=[],
            operator="related_removal",
            reason="No removable visits were available.",
        )


    seed = rng.choice(removable)

    selected = [seed]

    remaining = [
        visit
        for visit in removable
        if visit.poi.id != seed.poi.id
    ]


    while (
        remaining
        and len(selected) < removal_count
    ):
        best_visit = max(
            remaining,
            key=lambda candidate: max(
                _relatedness(
                    candidate,
                    selected_visit,
                    config,
                )
                for selected_visit in selected
            ),
        )

        selected.append(best_visit)

        remaining = [
            visit
            for visit in remaining
            if visit.poi.id != best_visit.poi.id
        ]

    removed_ids = {
        visit.poi.id
        for visit in selected
    }

    new_route = _route_without_visits(
        route,
        removed_ids,
    )

    return DestroyResult(
        route=new_route,
        removed_visits=selected,
        removed_poi_ids=[
            visit.poi.id
            for visit in selected
        ],
        operator="related_removal",
        reason=(
            "Removed a geographically, temporally, "
            "or categorically related group."
        ),
    )


# affected-chunk filter


def get_affected_visits(
    route: Route,
    disruption: Disruption,
    request: Optional[TripRequest] = None,
    config: Optional[DestroyConfig] = None,
) -> list[Visit]:
    if config is None:
        config = DestroyConfig()

    affected_ids = set(
        disruption.affected_poi_ids
    )

    if not affected_ids:
        return get_removable_visits(
            route,
            request,
            config,
        )

    affected_positions = [
        index
        for index, visit in enumerate(route.visits)
        if visit.poi.id in affected_ids
    ]

    if not affected_positions:
        return []


    first = max(
        0,
        min(affected_positions) - 1,
    )

    last = min(
        len(route.visits) - 1,
        max(affected_positions) + 1,
    )

    chunk = route.visits[
        first : last + 1
    ]

    return [
        visit
        for visit in chunk
        if not _visit_is_protected(
            visit,
            request,
            config,
        )
    ]


def destroy_affected_chunk(
    route: Route,
    disruption: Disruption,
    request: Optional[TripRequest] = None,
    config: Optional[DestroyConfig] = None,
) -> DestroyResult:
    if config is None:
        config = DestroyConfig()

    affected = get_affected_visits(
        route,
        disruption,
        request,
        config,
    )

    if not affected:
        return DestroyResult(
            route=route,
            removed_visits=[],
            removed_poi_ids=[],
            operator="affected_chunk_removal",
            reason=(
                "No removable visits were found in "
                "the affected region."
            ),
        )

    removal_count = _calculate_removal_count(
        len(affected),
        config,
    )

    selected = affected[
        :removal_count
    ]

    removed_ids = {
        visit.poi.id
        for visit in selected
    }

    new_route = _route_without_visits(
        route,
        removed_ids,
    )

    return DestroyResult(
        route=new_route,
        removed_visits=selected,
        removed_poi_ids=[
            visit.poi.id
            for visit in selected
        ],
        operator="affected_chunk_removal",
        reason=(
            "Destroyed only the locally affected "
            "part of the route."
        ),
    )


# operator dispatch


DESTROY_OPERATORS = {
    "random": random_removal,
    "random_removal": random_removal,
    "worst": worst_removal,
    "worst_removal": worst_removal,
    "related": related_removal,
    "related_removal": related_removal,
}


def apply_destroy(
    operator: str,
    route: Route,
    request: Optional[TripRequest] = None,
    config: Optional[DestroyConfig] = None,
    count: Optional[int] = None,
    rng: Optional[Random] = None,
) -> DestroyResult:
    if operator not in DESTROY_OPERATORS:
        raise ValueError(
            f"Unknown destroy operator: {operator}. "
            f"Available operators: "
            f"{sorted(DESTROY_OPERATORS)}"
        )

    destroy_function = DESTROY_OPERATORS[
        operator
    ]

    if operator in {
        "random",
        "random_removal",
        "related",
        "related_removal",
    }:
        return destroy_function(
            route=route,
            request=request,
            config=config,
            count=count,
            rng=rng,
        )

    return destroy_function(
        route=route,
        request=request,
        config=config,
        count=count,
    )


__all__ = [
    "DestroyConfig",
    "DestroyResult",
    "get_removable_visits",
    "random_removal",
    "worst_removal",
    "related_removal",
    "get_affected_visits",
    "destroy_affected_chunk",
    "DESTROY_OPERATORS",
    "apply_destroy",
]