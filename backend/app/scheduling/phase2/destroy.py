"""
ALNS Destroy Operators
======================

Phase 2 of the tour-planning scheduler.

Destroy operators remove a configurable subset of removable
visits from an existing route/itinerary so that the repair
operators can rebuild that part of the solution.

Important design rules
----------------------

1. Locked visits are never removed.
2. Mandatory POIs are protected by default.
3. Completed visits are never removed.
4. Random removal provides exploration.
5. Worst removal considers objective contribution rather
   than simply removing low LLM-score POIs.
6. Related removal considers geographic, temporal and
   category similarity.
7. Number of removals is configurable.
8. Live replanning can restrict destruction to an affected chunk.
9. Removed visits are returned to the caller so repair.py can
   restore/reinsert them.
10. Destroy does NOT decide whether the resulting solution is
    better. The ALNS objective handles that after repair.
"""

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


# ============================================================
# CONFIGURATION
# ============================================================


@dataclass
class DestroyConfig:
    """
    Configuration for ALNS destroy operators.
    """

    # Number of POIs to remove when no explicit value is given.
    removal_count: int = 2

    # Fractional removal can be used when the route is large.
    # Example: 0.20 = remove approximately 20%.
    removal_fraction: float = 0.20

    # Maximum number of POIs that a destroy operation can remove.
    max_removals: Optional[int] = None

    # Do not remove mandatory POIs by default.
    allow_mandatory_removal: bool = False

    # Do not remove locked visits by default.
    allow_locked_removal: bool = False

    # Completed visits should normally remain fixed.
    allow_completed_removal: bool = False

    # Related-removal weights.
    geographic_weight: float = 0.50
    temporal_weight: float = 0.20
    category_weight: float = 0.30

    # Worst-removal weights.
    #
    # Preference score is only one component.
    # A high preference POI can still be removed if its
    # contribution to the current route is poor.
    preference_weight: float = 0.35
    travel_weight: float = 0.30
    time_weight: float = 0.20
    cost_weight: float = 0.15

    # Random seed can be supplied for reproducible testing.
    random_seed: Optional[int] = None


@dataclass
class DestroyResult:
    """
    Result returned by a destroy operator.

    The original Visit objects are preserved so repair.py can
    reinsert them later.
    """

    route: Route

    removed_visits: list[Visit]

    removed_poi_ids: list[str]

    operator: str

    reason: str = ""


# ============================================================
# BASIC HELPERS
# ============================================================


def _poi_is_mandatory(
    visit: Visit,
    request: Optional[TripRequest],
) -> bool:
    """
    Determine whether a visit is protected as mandatory.
    """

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
    """
    Apply the hard protection rules.

    A protected visit must never be selected by a destroy
    operator unless the corresponding configuration explicitly
    allows it.
    """

    # --------------------------------------------------------
    # Locked visit
    # --------------------------------------------------------

    if visit.locked and not config.allow_locked_removal:
        return True

    # --------------------------------------------------------
    # POI-level lock
    # --------------------------------------------------------

    if visit.poi.is_locked and not config.allow_locked_removal:
        return True

    # --------------------------------------------------------
    # Completed visit
    # --------------------------------------------------------

    if (
        visit.status == VisitStatus.COMPLETED
        and not config.allow_completed_removal
    ):
        return True

    # --------------------------------------------------------
    # Mandatory POI
    # --------------------------------------------------------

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
    """
    Return only visits that are legally removable.

    This is the central safety filter used by every destroy
    operator.
    """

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
    """
    Calculate how many visits should be removed.
    """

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
    """
    Create a shallow route copy without the selected visits.

    The Visit objects themselves are preserved so repair.py can
    reuse them.
    """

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


# ============================================================
# RANDOM REMOVAL
# ============================================================


def random_removal(
    route: Route,
    request: Optional[TripRequest] = None,
    config: Optional[DestroyConfig] = None,
    count: Optional[int] = None,
    rng: Optional[Random] = None,
) -> DestroyResult:
    """
    Randomly remove removable POIs.

    Purpose:
        Exploration.

    Random removal intentionally does not use the LLM
    preference score to decide which POI is removed.

    This allows ALNS to occasionally explore solutions that
    would not be reached by a purely greedy strategy.
    """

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


# ============================================================
# WORST REMOVAL
# ============================================================


def _normalise(
    value: float,
    minimum: float,
    maximum: float,
) -> float:
    """
    Min-max normalisation.
    """

    if maximum <= minimum:
        return 0.0

    return (
        (value - minimum)
        / (maximum - minimum)
    )


def _estimate_visit_contribution(
    visit: Visit,
) -> float:
    """
    Estimate how useful a visit currently is.

    This is intentionally independent from the final ALNS
    objective. It provides a destroy heuristic.

    Higher value means the visit is more valuable/useful.
    """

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

    # A POI with high preference and low travel burden is
    # generally contributing positively to the current route.
    #
    # The exact final trade-off remains the responsibility of
    # scoring.py / ALNS.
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
    """
    Calculate a heuristic 'badness' score.

    Higher score means the visit is a stronger candidate for
    removal.

    Importantly, this does NOT simply use:

        1 - LLM score

    Instead it considers preference, travel burden, time
    burden and cost.
    """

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

    # --------------------------------------------------------
    # Normalised components
    # --------------------------------------------------------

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

    # --------------------------------------------------------
    # Higher preference = less likely to be removed.
    #
    # Therefore use (1 - preference_norm).
    # --------------------------------------------------------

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
    """
    Remove visits with the weakest current contribution.

    The LLM preference score participates in this calculation,
    but it is NOT the only factor.

    A highly preferred POI can still become a destroy candidate
    when it causes a significant travel/time/cost burden.
    """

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

    # Highest badness first.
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


# ============================================================
# RELATED REMOVAL
# ============================================================


def _category_similarity(
    first: POI,
    second: POI,
) -> float:
    """
    Calculate category similarity between two POIs.
    """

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
    """
    Approximate geographic similarity using latitude and
    longitude.

    This is a relative heuristic. Real road-network distance
    should be supplied by travel.py when available.
    """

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

    # Smooth decay.
    return 1.0 / (1.0 + distance * 100.0)


def _temporal_similarity(
    first: Visit,
    second: Visit,
) -> float:
    """
    Estimate temporal closeness between two visits.
    """

    difference = abs(
        (
            first.arrival_time
            - second.arrival_time
        ).total_seconds()
    ) / 60.0

    if difference <= 0.0:
        return 1.0

    # Similarity decreases as the time gap increases.
    return 1.0 / (
        1.0 + difference / 60.0
    )


def _relatedness(
    first: Visit,
    second: Visit,
    config: DestroyConfig,
) -> float:
    """
    Calculate how related two visits are.

    Higher value = more related.
    """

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
    """
    Remove a group of related POIs.

    The first POI is selected randomly from removable visits.

    Additional POIs are selected according to their
    geographic, temporal and category relatedness to the seed.

    This allows repair.py to rebuild an entire local region of
    the itinerary rather than changing isolated POIs.
    """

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

    # --------------------------------------------------------
    # Select a seed.
    # --------------------------------------------------------

    seed = rng.choice(removable)

    selected = [seed]

    remaining = [
        visit
        for visit in removable
        if visit.poi.id != seed.poi.id
    ]

    # --------------------------------------------------------
    # Select visits most related to the current destroyed
    # group.
    # --------------------------------------------------------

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


# ============================================================
# AFFECTED-CHUNK FILTER
# ============================================================


def get_affected_visits(
    route: Route,
    disruption: Disruption,
    request: Optional[TripRequest] = None,
    config: Optional[DestroyConfig] = None,
) -> list[Visit]:
    """
    Return removable visits belonging to the disruption's
    affected region.

    This is used for live/local replanning.

    Example:

        Route:
            BEACH -> MUSEUM -> FORT -> GALLERY -> PARK

        Disruption:
            affected_poi_ids = ["FORT"]

    The caller can use this function to restrict a destroy
    operator to the affected chunk instead of destroying the
    entire route.
    """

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

    # --------------------------------------------------------
    # Determine a local chunk around the affected POIs.
    #
    # We include the affected visits and their neighbouring
    # visits. Locked/completed/mandatory visits are filtered
    # afterwards.
    # --------------------------------------------------------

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
    """
    Destroy only the locally affected part of a route.

    This is the main entry point for disruption-aware
    replanning.

    Protected visits remain untouched.
    """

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


# ============================================================
# OPERATOR DISPATCH
# ============================================================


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
    """
    Generic dispatcher used by ALNS.

    Example:

        result = apply_destroy(
            operator="related",
            route=route,
            request=request,
            config=config,
        )

    The ALNS controller can later choose the operator
    according to adaptive operator weights.
    """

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