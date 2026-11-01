from __future__ import annotations


from dataclasses import dataclass
import random
from typing import Optional, Sequence

from ..models import (
    POI,
    Route,
    TripRequest,
    Visit,
)
from ..travel import TravelMatrix
from ..scoring import (
    ScoringConfig,
    ScoringWeights,
    calculate_route_score,
)
from ..constraints import validate_route

from ..phase1.insertion import (
    find_best_insertion,
    insert_best_candidate,
)


# configuration

@dataclass
class RepairConfig:
    strategy: str = "greedy"

    max_insertions: Optional[int] = None

    random_probability: float = 0.10

    regret_k: int = 2

    require_improvement: bool = False

    random_seed: Optional[int] = None


# result object

@dataclass
class RepairResult:
    route: Route

    inserted_poi_ids: list[str]

    remaining_poi_ids: list[str]

    feasible: bool

    violations: list[str]

    operator: str

    score: float = 0.0

    insertion_count: int = 0


# basic helpers

def _unique_candidates(
    candidates: Sequence[POI],
    route: Route,
) -> list[POI]:
    seen: set[str] = set()
    result: list[POI] = []

    for poi in candidates:
        if poi.id in seen:
            continue

        if route.contains(poi.id):
            continue

        seen.add(poi.id)
        result.append(poi)

    return result


def _is_protected_poi(
    poi: POI,
    request: TripRequest,
) -> bool:
    return (
        poi.is_locked
        or poi.is_mandatory
        or poi.id in request.must_visit
    )


def _is_mandatory_candidate(
    poi: POI,
    request: TripRequest,
) -> bool:
    """Return True when a POI is required by the trip request."""
    return poi.is_mandatory or poi.id in request.must_visit


def _missing_mandatory_candidates(
    candidates: Sequence[POI],
    route: Route,
    request: TripRequest,
) -> list[POI]:
    """Return missing mandatory candidates, preserving input order."""
    return [
        poi
        for poi in candidates
        if _is_mandatory_candidate(poi, request)
        and not route.contains(poi.id)
    ]


def _calculate_score(
    route: Route,
    weights: Optional[ScoringWeights],
    config: Optional[ScoringConfig],
) -> float:
    return calculate_route_score(
        route=route,
        weights=weights,
        config=config,
    )


def _validate(
    route: Route,
    request: TripRequest,
) -> tuple[bool, list[str]]:
    feasible, violations = validate_route(
        route,
        request,
    )

    return feasible, list(violations)


# single poi insertion

def _try_insert(
    route: Route,
    candidate: POI,
    request: TripRequest,
    travel_matrix: TravelMatrix,
    weights: Optional[ScoringWeights],
    config: Optional[ScoringConfig],
) -> tuple[Optional[Route], float, int]:
    result = find_best_insertion(
        route=route,
        candidate=candidate,
        request=request,
        travel_matrix=travel_matrix,
        weights=weights,
        config=config,
    )

    candidate_route, score, position = result

    if candidate_route is None:
        return None, float("-inf"), -1

    objective = _calculate_score(
        candidate_route,
        weights,
        config,
    )

    return candidate_route, objective, position


# greedy repair

def greedy_repair(
    route: Route,
    candidates: Sequence[POI],
    request: TripRequest,
    travel_matrix: TravelMatrix,
    weights: Optional[ScoringWeights] = None,
    config: Optional[ScoringConfig] = None,
    repair_config: Optional[RepairConfig] = None,
) -> RepairResult:
    repair_config = repair_config or RepairConfig(
        strategy="greedy"
    )

    current_route = route
    remaining = _unique_candidates(
        candidates,
        current_route,
    )

    inserted: list[str] = []

    current_score = _calculate_score(
        current_route,
        weights,
        config,
    )

    missing_mandatory = _missing_mandatory_candidates(
        remaining, current_route, request
    )

    configured_max = repair_config.max_insertions
    max_insertions = (
        configured_max
        if configured_max is not None
        else len(remaining)
    )

    max_insertions = max(
        max_insertions,
        len(missing_mandatory),
    )

    attempts = 0

    while remaining and attempts < max_insertions:
        best_route: Optional[Route] = None
        best_poi: Optional[POI] = None
        best_score = float("-inf")

        missing_mandatory = _missing_mandatory_candidates(
            remaining, current_route, request
        )
        evaluation_pool = (
            missing_mandatory
            if missing_mandatory
            else remaining
        )


        for poi in evaluation_pool:
            candidate_route, candidate_score, _ = _try_insert(
                route=current_route,
                candidate=poi,
                request=request,
                travel_matrix=travel_matrix,
                weights=weights,
                config=config,
            )

            if candidate_route is None:
                continue

            if candidate_score > best_score:
                best_route = candidate_route
                best_poi = poi
                best_score = candidate_score

        # nothing feasible

        if best_route is None or best_poi is None:
            break

        # optional improvement requirement

        if (
            repair_config.require_improvement
            and best_score <= current_score
        ):
            break

        # accept insertion

        current_route = best_route
        current_score = best_score

        inserted.append(best_poi.id)

        remaining = [
            poi
            for poi in remaining
            if poi.id != best_poi.id
        ]

        attempts += 1

    feasible, violations = _validate(
        current_route,
        request,
    )

    current_route.score = current_score

    return RepairResult(
        route=current_route,
        inserted_poi_ids=inserted,
        remaining_poi_ids=[
            poi.id
            for poi in remaining
        ],
        feasible=feasible,
        violations=violations,
        operator="greedy",
        score=current_score,
        insertion_count=len(inserted),
    )


# insertion options for regret

def _get_insertion_options(
    route: Route,
    candidates: Sequence[POI],
    request: TripRequest,
    travel_matrix: TravelMatrix,
    weights: Optional[ScoringWeights],
    config: Optional[ScoringConfig],
) -> dict[str, list[tuple[float, POI, Route, int]]]:
    options: dict[
        str,
        list[tuple[float, POI, Route, int]]
    ] = {}

    for poi in candidates:
        candidate_route, score, position = _try_insert(
            route=route,
            candidate=poi,
            request=request,
            travel_matrix=travel_matrix,
            weights=weights,
            config=config,
        )

        if candidate_route is None:
            continue

        options[poi.id] = [
            (
                score,
                poi,
                candidate_route,
                position,
            )
        ]

    return options


# regret calculation

def _regret_value(
    scores: list[float],
    k: int,
) -> float:
    if not scores:
        return float("-inf")

    ordered = sorted(
        scores,
        reverse=True,
    )

    best = ordered[0]

    regret = 0.0

    for index in range(1, k):
        if index < len(ordered):
            regret += (
                best
                - ordered[index]
            )

        else:
            regret += 1_000_000.0

    return regret


# regret repair

def regret_repair(
    route: Route,
    candidates: Sequence[POI],
    request: TripRequest,
    travel_matrix: TravelMatrix,
    k: int = 2,
    weights: Optional[ScoringWeights] = None,
    config: Optional[ScoringConfig] = None,
    repair_config: Optional[RepairConfig] = None,
) -> RepairResult:
    if k < 2:
        raise ValueError(
            "Regret repair requires k >= 2."
        )

    repair_config = repair_config or RepairConfig(
        strategy=f"regret-{k}",
        regret_k=k,
    )

    current_route = route

    remaining = _unique_candidates(
        candidates,
        current_route,
    )

    inserted: list[str] = []

    missing_mandatory = _missing_mandatory_candidates(
        remaining, current_route, request
    )

    configured_max = repair_config.max_insertions
    max_insertions = (
        configured_max
        if configured_max is not None
        else len(remaining)
    )

    max_insertions = max(
        max_insertions,
        len(missing_mandatory),
    )

    attempts = 0

    while remaining and attempts < max_insertions:
        evaluations: list[
            tuple[
                float,
                float,
                POI,
                Route,
                int,
            ]
        ] = []

        missing_mandatory = _missing_mandatory_candidates(
            remaining, current_route, request
        )
        evaluation_pool = (
            missing_mandatory
            if missing_mandatory
            else remaining
        )

        for poi in evaluation_pool:
            candidate_route, score, position = _try_insert(
                route=current_route,
                candidate=poi,
                request=request,
                travel_matrix=travel_matrix,
                weights=weights,
                config=config,
            )

            if candidate_route is None:
                continue


            evaluations.append(
                (
                    score,
                    score,
                    poi,
                    candidate_route,
                    position,
                )
            )

        # no feasible candidate

        if not evaluations:
            break


        ranked: list[
            tuple[
                float,
                float,
                POI,
                Route,
                int,
            ]
        ] = []

        for (
            best_score,
            _,
            poi,
            candidate_route,
            position,
        ) in evaluations:
            route_ids = set(
                current_route.poi_ids()
            )

            feasible_alternatives = 0

            for other_poi in remaining:
                if other_poi.id == poi.id:
                    continue

                if other_poi.id in route_ids:
                    continue

                feasible_alternatives += 1

            constraint_bonus = (
                1.0
                / max(
                    1,
                    feasible_alternatives,
                )
            )

            priority = (
                constraint_bonus * 1_000_000.0
                + best_score
            )

            ranked.append(
                (
                    priority,
                    best_score,
                    poi,
                    candidate_route,
                    position,
                )
            )

        # highest priority / regret candidate

        ranked.sort(
            key=lambda item: (
                item[0],
                item[1],
            ),
            reverse=True,
        )

        (
            _priority,
            best_score,
            selected_poi,
            selected_route,
            _position,
        ) = ranked[0]

        # accept

        current_route = selected_route

        inserted.append(
            selected_poi.id
        )

        remaining = [
            poi
            for poi in remaining
            if poi.id != selected_poi.id
        ]

        attempts += 1

    final_score = _calculate_score(
        current_route,
        weights,
        config,
    )

    feasible, violations = _validate(
        current_route,
        request,
    )

    current_route.score = final_score

    return RepairResult(
        route=current_route,
        inserted_poi_ids=inserted,
        remaining_poi_ids=[
            poi.id
            for poi in remaining
        ],
        feasible=feasible,
        violations=violations,
        operator=f"regret-{k}",
        score=final_score,
        insertion_count=len(inserted),
    )


# random repair

def random_repair(
    route: Route,
    candidates: Sequence[POI],
    request: TripRequest,
    travel_matrix: TravelMatrix,
    weights: Optional[ScoringWeights] = None,
    config: Optional[ScoringConfig] = None,
    repair_config: Optional[RepairConfig] = None,
) -> RepairResult:
    repair_config = repair_config or RepairConfig(
        strategy="random"
    )

    rng = random.Random(
        repair_config.random_seed
    )

    current_route = route

    remaining = _unique_candidates(
        candidates,
        current_route,
    )

    inserted: list[str] = []

    max_insertions = (
        repair_config.max_insertions
        if repair_config.max_insertions is not None
        else len(remaining)
    )

    attempts = 0

    while remaining and attempts < max_insertions:
        feasible_options: list[
            tuple[POI, Route, float]
        ] = []


        for poi in remaining:
            candidate_route, score, _ = _try_insert(
                route=current_route,
                candidate=poi,
                request=request,
                travel_matrix=travel_matrix,
                weights=weights,
                config=config,
            )

            if candidate_route is None:
                continue

            feasible_options.append(
                (
                    poi,
                    candidate_route,
                    score,
                )
            )

        if not feasible_options:
            break


        selected_poi, selected_route, _score = (
            rng.choice(
                feasible_options
            )
        )

        current_route = selected_route

        inserted.append(
            selected_poi.id
        )

        remaining = [
            poi
            for poi in remaining
            if poi.id != selected_poi.id
        ]

        attempts += 1

    final_score = _calculate_score(
        current_route,
        weights,
        config,
    )

    feasible, violations = _validate(
        current_route,
        request,
    )

    current_route.score = final_score

    return RepairResult(
        route=current_route,
        inserted_poi_ids=inserted,
        remaining_poi_ids=[
            poi.id
            for poi in remaining
        ],
        feasible=feasible,
        violations=violations,
        operator="random",
        score=final_score,
        insertion_count=len(inserted),
    )


# dispatcher

def apply_repair(
    operator: str,
    route: Route,
    candidates: Sequence[POI],
    request: TripRequest,
    travel_matrix: TravelMatrix,
    weights: Optional[ScoringWeights] = None,
    config: Optional[ScoringConfig] = None,
    repair_config: Optional[RepairConfig] = None,
) -> RepairResult:
    name = operator.lower().strip()

    if name in {
        "greedy",
        "greedy_repair",
    }:
        return greedy_repair(
            route=route,
            candidates=candidates,
            request=request,
            travel_matrix=travel_matrix,
            weights=weights,
            config=config,
            repair_config=repair_config,
        )

    if name in {
        "regret-2",
        "regret2",
        "regret_2",
        "regret-2-repair",
    }:
        return regret_repair(
            route=route,
            candidates=candidates,
            request=request,
            travel_matrix=travel_matrix,
            k=2,
            weights=weights,
            config=config,
            repair_config=repair_config,
        )

    if name in {
        "regret-3",
        "regret3",
        "regret_3",
        "regret-3-repair",
    }:
        return regret_repair(
            route=route,
            candidates=candidates,
            request=request,
            travel_matrix=travel_matrix,
            k=3,
            weights=weights,
            config=config,
            repair_config=repair_config,
        )

    if name in {
        "random",
        "random_repair",
    }:
        return random_repair(
            route=route,
            candidates=candidates,
            request=request,
            travel_matrix=travel_matrix,
            weights=weights,
            config=config,
            repair_config=repair_config,
        )

    raise ValueError(
        f"Unknown repair operator: {operator}. "
        f"Supported operators: "
        f"greedy, regret-2, regret-3, random."
    )


# convenience functions

def greedy_insert(
    route: Route,
    candidates: Sequence[POI],
    request: TripRequest,
    travel_matrix: TravelMatrix,
    weights: Optional[ScoringWeights] = None,
    config: Optional[ScoringConfig] = None,
) -> RepairResult:
    return greedy_repair(
        route=route,
        candidates=candidates,
        request=request,
        travel_matrix=travel_matrix,
        weights=weights,
        config=config,
    )


def regret_2_insert(
    route: Route,
    candidates: Sequence[POI],
    request: TripRequest,
    travel_matrix: TravelMatrix,
    weights: Optional[ScoringWeights] = None,
    config: Optional[ScoringConfig] = None,
) -> RepairResult:
    return regret_repair(
        route=route,
        candidates=candidates,
        request=request,
        travel_matrix=travel_matrix,
        k=2,
        weights=weights,
        config=config,
    )


def regret_3_insert(
    route: Route,
    candidates: Sequence[POI],
    request: TripRequest,
    travel_matrix: TravelMatrix,
    weights: Optional[ScoringWeights] = None,
    config: Optional[ScoringConfig] = None,
) -> RepairResult:
    return regret_repair(
        route=route,
        candidates=candidates,
        request=request,
        travel_matrix=travel_matrix,
        k=3,
        weights=weights,
        config=config,
    )


# public api

__all__ = [
    "RepairConfig",
    "RepairResult",
    "greedy_repair",
    "regret_repair",
    "random_repair",
    "apply_repair",
    "greedy_insert",
    "regret_2_insert",
    "regret_3_insert",
]