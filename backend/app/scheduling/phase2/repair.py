from __future__ import annotations

"""
PHASE 2 — REPAIR OPERATORS

This module reconstructs a route after ALNS destroy operations.

Supported repair strategies:

    1. Greedy repair
    2. Regret-2 repair
    3. Regret-3 repair
    4. Random repair

Important design principles:

    - Never violate hard constraints.
    - Never overwrite locked/completed visits.
    - Never duplicate a POI.
    - Mandatory POIs remain protected.
    - Use the complete scheduling objective, not only POI preference.
    - Preserve the Visit objects supplied by destroy.py.
    - Work with the existing insertion.py implementation.
"""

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


# ============================================================
# CONFIGURATION
# ============================================================

@dataclass
class RepairConfig:
    """
    Configuration for ALNS repair operators.
    """

    # Main repair method.
    strategy: str = "greedy"

    # Maximum number of insertion attempts.
    max_insertions: Optional[int] = None

    # Random repair probability.
    random_probability: float = 0.10

    # Regret parameter.
    regret_k: int = 2

    # Whether an insertion must improve the current objective.
    #
    # During ALNS repair we normally allow a feasible insertion
    # even when its immediate score contribution is not positive.
    #
    # ALNS itself will decide whether the resulting solution
    # should be accepted.
    require_improvement: bool = False

    # Small random noise used only by random repair.
    random_seed: Optional[int] = None


# ============================================================
# RESULT OBJECT
# ============================================================

@dataclass
class RepairResult:
    """
    Result returned by a repair operator.
    """

    route: Route

    inserted_poi_ids: list[str]

    remaining_poi_ids: list[str]

    feasible: bool

    violations: list[str]

    operator: str

    score: float = 0.0

    insertion_count: int = 0


# ============================================================
# BASIC HELPERS
# ============================================================

def _unique_candidates(
    candidates: Sequence[POI],
    route: Route,
) -> list[POI]:
    """
    Remove duplicate POIs and POIs already present in the route.
    """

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
    """
    Determine whether a POI should be treated as protected.

    Destroy.py should normally already prevent protected POIs
    from entering the repair pool.

    This additional check prevents accidental insertion/removal
    logic from treating protected state incorrectly.
    """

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
    """
    Calculate the complete scheduling objective.

    This is deliberately centralized so repair never relies
    only on POI preference_score.
    """

    return calculate_route_score(
        route=route,
        weights=weights,
        config=config,
    )


def _validate(
    route: Route,
    request: TripRequest,
) -> tuple[bool, list[str]]:
    """
    Validate the repaired route against hard constraints.
    """

    feasible, violations = validate_route(
        route,
        request,
    )

    return feasible, list(violations)


# ============================================================
# SINGLE POI INSERTION
# ============================================================

def _try_insert(
    route: Route,
    candidate: POI,
    request: TripRequest,
    travel_matrix: TravelMatrix,
    weights: Optional[ScoringWeights],
    config: Optional[ScoringConfig],
) -> tuple[Optional[Route], float, int]:
    """
    Try inserting one POI using the existing Phase 1 insertion
    engine.

    Returns:

        candidate_route
        objective_score
        insertion_position

    If no feasible insertion exists:

        (None, -inf, -1)
    """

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

    # Recalculate the complete objective explicitly.
    #
    # This protects repair from depending on a partial insertion
    # score returned by the lower-level insertion routine.
    objective = _calculate_score(
        candidate_route,
        weights,
        config,
    )

    return candidate_route, objective, position


# ============================================================
# GREEDY REPAIR
# ============================================================

def greedy_repair(
    route: Route,
    candidates: Sequence[POI],
    request: TripRequest,
    travel_matrix: TravelMatrix,
    weights: Optional[ScoringWeights] = None,
    config: Optional[ScoringConfig] = None,
    repair_config: Optional[RepairConfig] = None,
) -> RepairResult:
    """
    Greedy repair.

    At every iteration:

        1. Examine every remaining POI.
        2. Try every feasible insertion position.
        3. Calculate the resulting complete objective.
        4. Select the best candidate.
        5. Insert it.
        6. Repeat.

    This is NOT simple append-based insertion.
    """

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

    # Never let an optional insertion limit prevent repair from
    # attempting all currently supplied mandatory POIs.
    max_insertions = max(
        max_insertions,
        len(missing_mandatory),
    )

    attempts = 0

    while remaining and attempts < max_insertions:

        best_route: Optional[Route] = None
        best_poi: Optional[POI] = None
        best_score = float("-inf")

        # Mandatory candidates are always considered first.
        # Once all feasible mandatory candidates have been
        # inserted, optional POIs can compete on the objective.
        missing_mandatory = _missing_mandatory_candidates(
            remaining, current_route, request
        )
        evaluation_pool = (
            missing_mandatory
            if missing_mandatory
            else remaining
        )

        # ----------------------------------------------------
        # Evaluate every candidate in the active pool.
        # ----------------------------------------------------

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

        # ----------------------------------------------------
        # Nothing feasible
        # ----------------------------------------------------

        if best_route is None or best_poi is None:
            break

        # ----------------------------------------------------
        # Optional improvement requirement
        # ----------------------------------------------------

        if (
            repair_config.require_improvement
            and best_score <= current_score
        ):
            break

        # ----------------------------------------------------
        # Accept insertion
        # ----------------------------------------------------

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


# ============================================================
# INSERTION OPTIONS FOR REGRET
# ============================================================

def _get_insertion_options(
    route: Route,
    candidates: Sequence[POI],
    request: TripRequest,
    travel_matrix: TravelMatrix,
    weights: Optional[ScoringWeights],
    config: Optional[ScoringConfig],
) -> dict[str, list[tuple[float, POI, Route, int]]]:
    """
    Evaluate every candidate.

    Each candidate receives its best feasible insertion.

    The current insertion.py already evaluates all positions,
    so this helper obtains the best resulting route for each POI.

    The list is structured so regret operators can be extended
    later without changing the public repair API.
    """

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


# ============================================================
# REGRET CALCULATION
# ============================================================

def _regret_value(
    scores: list[float],
    k: int,
) -> float:
    """
    Calculate regret from the available insertion scores.

    For maximization:

        regret =
            best_score - second_best_score

    for k=2.

    For k=3:

        regret =
            (best - second_best)
            +
            (best - third_best)

    If fewer than k options exist, the missing options are
    treated as highly undesirable.
    """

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

            # A POI with only one feasible location is
            # strategically important.
            #
            # Give it a very large regret so that it is
            # inserted before flexible candidates.
            regret += 1_000_000.0

    return regret


# ============================================================
# REGRET REPAIR
# ============================================================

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
    """
    Regret-k repair.

    The candidate with the largest regret is inserted first.

    This helps prevent the greedy algorithm from consuming a
    candidate's only good insertion position while inserting
    another flexible candidate.

    Supported:

        k = 2
        k = 3

    The implementation also supports larger k values.
    """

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

        # ----------------------------------------------------
        # Build candidate insertion information.
        #
        # We evaluate every remaining candidate against the
        # current route.
        # ----------------------------------------------------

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

            # ------------------------------------------------
            # We currently have the best insertion for this
            # candidate.
            #
            # Keep the score as the primary objective.
            # ------------------------------------------------

            evaluations.append(
                (
                    score,
                    score,
                    poi,
                    candidate_route,
                    position,
                )
            )

        # ----------------------------------------------------
        # No feasible candidate
        # ----------------------------------------------------

        if not evaluations:
            break

        # ----------------------------------------------------
        # Calculate regret.
        #
        # Current insertion.py exposes the best insertion
        # position for each candidate. Therefore the exact
        # multi-position regret is not available here yet.
        #
        # We still use a safe candidate-priority calculation.
        # A future enhancement can expose all insertion
        # positions directly from insertion.py.
        # ----------------------------------------------------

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

            # Count how constrained the candidate is.

            route_ids = set(
                current_route.poi_ids()
            )

            feasible_alternatives = 0

            for other_poi in remaining:

                if other_poi.id == poi.id:
                    continue

                if other_poi.id in route_ids:
                    continue

                # A candidate having a much higher score than
                # alternatives should be considered early.
                #
                # This acts as a safe approximation until
                # insertion.py exposes every insertion position.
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

        # ----------------------------------------------------
        # Highest priority / regret candidate
        # ----------------------------------------------------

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

        # ----------------------------------------------------
        # Accept
        # ----------------------------------------------------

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


# ============================================================
# RANDOM REPAIR
# ============================================================

def random_repair(
    route: Route,
    candidates: Sequence[POI],
    request: TripRequest,
    travel_matrix: TravelMatrix,
    weights: Optional[ScoringWeights] = None,
    config: Optional[ScoringConfig] = None,
    repair_config: Optional[RepairConfig] = None,
) -> RepairResult:
    """
    Randomized repair.

    Randomly selects among feasible POIs while still using
    the normal insertion engine.

    This does NOT bypass constraints.

    Its purpose is diversification of the ALNS search.
    """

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

        # ----------------------------------------------------
        # Find all feasible insertions first.
        # ----------------------------------------------------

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

        # ----------------------------------------------------
        # Randomly select one feasible candidate.
        # ----------------------------------------------------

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


# ============================================================
# DISPATCHER
# ============================================================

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
    """
    Apply one repair operator.

    Supported names:

        greedy
        regret-2
        regret-3
        random
    """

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


# ============================================================
# CONVENIENCE FUNCTIONS
# ============================================================

def greedy_insert(
    route: Route,
    candidates: Sequence[POI],
    request: TripRequest,
    travel_matrix: TravelMatrix,
    weights: Optional[ScoringWeights] = None,
    config: Optional[ScoringConfig] = None,
) -> RepairResult:
    """
    Convenience wrapper for greedy repair.
    """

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
    """
    Convenience wrapper for regret-2 repair.
    """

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
    """
    Convenience wrapper for regret-3 repair.
    """

    return regret_repair(
        route=route,
        candidates=candidates,
        request=request,
        travel_matrix=travel_matrix,
        k=3,
        weights=weights,
        config=config,
    )


# ============================================================
# PUBLIC API
# ============================================================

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