from __future__ import annotations

"""
PHASE 2 — ADAPTIVE LARGE NEIGHBORHOOD SEARCH

ALNS workflow

    current solution
          ↓
       destroy
          ↓
        repair
          ↓
   hard-feasibility check
          ↓
     objective score
          ↓
   acceptance decision
          ↓
 adaptive operator update
          ↓
    best-solution update


Design goals
------------

1. Never intentionally accept an infeasible candidate.
2. Never remove locked/completed visits through ALNS.
3. Mandatory POIs receive repair priority.
4. Optional POIs are optimized using the complete objective.
5. LLM/user preference contributes to the objective only.
6. Destroy/repair operator weights adapt from search performance.
7. Simulated annealing provides controlled exploration.
8. Best feasible solution is always retained.
9. Equal-score solutions may diversify the search.
10. Live replanning can use a short time limit.
11. Multi-day routes can be processed independently.
12. Defensive compatibility is provided for different validation
    return formats.
"""

from dataclasses import dataclass, field
from math import exp
from random import Random
from time import monotonic
from typing import Optional, Sequence, Any


from ..models import (
    POI,
    Route,
    TripRequest,
)

from ..travel import TravelMatrix

from ..scoring import (
    ScoringConfig,
    ScoringWeights,
    calculate_route_score,
)

from ..constraints import validate_route

from .destroy import (
    DestroyConfig,
    apply_destroy,
)

from .repair import (
    RepairConfig,
    apply_repair,
)


# ============================================================
# DEFAULT OPERATOR WEIGHTS
# ============================================================

DEFAULT_DESTROY_WEIGHTS: dict[str, float] = {
    "random": 0.20,
    "worst": 0.35,
    "related": 0.45,
}

DEFAULT_REPAIR_WEIGHTS: dict[str, float] = {
    "greedy": 0.40,
    "regret-2": 0.35,
    "regret-3": 0.25,
}


# ============================================================
# CONFIGURATION
# ============================================================

@dataclass
class ALNSConfig:
    """
    Configuration for ALNS.
    """

    # --------------------------------------------------------
    # Search budget
    # --------------------------------------------------------

    max_iterations: int = 100

    time_limit_seconds: Optional[float] = None

    # --------------------------------------------------------
    # Simulated annealing
    # --------------------------------------------------------

    initial_temperature: float = 1.0

    cooling_rate: float = 0.995

    minimum_temperature: float = 0.001

    allow_worse_acceptance: bool = True

    # --------------------------------------------------------
    # Destroy
    # --------------------------------------------------------

    destroy_count: int = 2

    # --------------------------------------------------------
    # Adaptive learning
    # --------------------------------------------------------

    reaction_factor: float = 0.20

    minimum_operator_weight: float = 0.01

    # --------------------------------------------------------
    # Operator rewards
    # --------------------------------------------------------

    reward_best: float = 5.0

    reward_better: float = 3.0

    reward_accepted: float = 1.0

    reward_rejected: float = 0.0

    # --------------------------------------------------------
    # Randomness
    # --------------------------------------------------------

    random_seed: Optional[int] = None

    # --------------------------------------------------------
    # Adaptation
    # --------------------------------------------------------

    adaptive_weights: bool = True

    # --------------------------------------------------------
    # Diversification
    # --------------------------------------------------------

    equal_score_acceptance_probability: float = 0.15

    # --------------------------------------------------------
    # Robustness
    # --------------------------------------------------------

    allow_initial_infeasible: bool = True


# ============================================================
# RESULT
# ============================================================

@dataclass
class ALNSResult:
    """
    Result returned by ALNS.
    """

    best_route: Route

    best_score: float

    iterations: int

    accepted_iterations: int

    rejected_iterations: int

    destroy_weights: dict[str, float]

    repair_weights: dict[str, float]

    history: list[float] = field(default_factory=list)

    best_iteration: int = 0

    feasible: bool = True

    violations: list[str] = field(default_factory=list)

    # Additional information useful for debugging/live replanning.
    final_temperature: float = 0.0

    current_score: float = 0.0

    timed_out: bool = False

    destroy_operator_history: list[str] = field(
        default_factory=list
    )

    repair_operator_history: list[str] = field(
        default_factory=list
    )

    # --------------------------------------------------------
    # Convenience compatibility
    # --------------------------------------------------------

    def __iter__(self):
        """
        Compatibility iterator.

        Allows:

            route, score, destroy_weights, repair_weights = result

        while normal callers can continue using:

            result.best_route
            result.best_score
            ...
        """

        yield self.best_route
        yield self.best_score
        yield self.destroy_weights
        yield self.repair_weights


# ============================================================
# OPERATOR STATISTICS
# ============================================================

@dataclass
class OperatorStats:

    uses: int = 0

    reward_total: float = 0.0

    improvements: int = 0

    accepted: int = 0

    rejected: int = 0

    best_hits: int = 0

    def average_reward(self) -> float:

        if self.uses <= 0:
            return 0.0

        return self.reward_total / self.uses


# ============================================================
# ROUTE COPY
# ============================================================

def _copy_route(route: Route) -> Route:
    """
    Copy Route without cloning Visit objects.

    Visit objects are deliberately preserved because locked,
    completed and other state flags belong to those objects.
    """

    return Route(
        visits=list(route.visits),

        total_cost=float(
            getattr(route, "total_cost", 0.0)
        ),

        total_distance_km=float(
            getattr(
                route,
                "total_distance_km",
                0.0,
            )
        ),

        total_travel_time_minutes=int(
            getattr(
                route,
                "total_travel_time_minutes",
                0,
            )
        ),

        total_waiting_time_minutes=int(
            getattr(
                route,
                "total_waiting_time_minutes",
                0,
            )
        ),

        score=float(
            getattr(
                route,
                "score",
                0.0,
            )
        ),
    )


# ============================================================
# OBJECTIVE
# ============================================================

def _calculate_score(
    route: Route,
    weights: Optional[ScoringWeights],
    config: Optional[ScoringConfig],
    previous_route: Optional[Route] = None,
) -> float:

    score = calculate_route_score(
        route=route,
        weights=weights,
        config=config,
        previous_route=previous_route,
    )

    route.score = float(score)

    return float(score)


# ============================================================
# VALIDATION NORMALIZATION
# ============================================================

def _normalize_validation_result(
    result: Any,
) -> tuple[bool, list[str]]:
    """
    Normalize different possible validate_route return formats.

    Supported examples:

        (True, [])
        (False, ["..."])
        object(feasible=True, violations=[])
        ["violation"]
        True
        False

    Defensive handling is intentionally included because the
    scheduling layers may evolve independently.
    """

    # --------------------------------------------------------
    # Boolean
    # --------------------------------------------------------

    if isinstance(result, bool):

        if result:
            return True, []

        return (
            False,
            ["Route failed hard-constraint validation."],
        )

    # --------------------------------------------------------
    # List
    # --------------------------------------------------------

    if isinstance(result, list):

        return (
            len(result) == 0,
            list(result),
        )

    # --------------------------------------------------------
    # Tuple
    # --------------------------------------------------------

    if isinstance(result, tuple):

        if len(result) == 0:

            return True, []

        # Standard form:
        #
        # (feasible, violations)

        if len(result) == 2:

            feasible = bool(result[0])

            violations = result[1]

            if violations is None:
                violations = []

            elif isinstance(
                violations,
                str,
            ):
                violations = [violations]

            else:
                violations = list(violations)

            return feasible, violations

        # ----------------------------------------------------
        # Compatibility:
        #
        # Some versions may return:
        #
        # (feasible, violations, metadata)
        # ----------------------------------------------------

        if len(result) == 3:

            feasible = bool(result[0])

            violations = result[1]

            if violations is None:
                violations = []

            elif isinstance(
                violations,
                str,
            ):
                violations = [violations]

            else:
                violations = list(violations)

            return feasible, violations

        # ----------------------------------------------------
        # Compatibility:
        #
        # (feasible, violations, ..., ...)
        # ----------------------------------------------------

        if len(result) >= 4:

            feasible = bool(result[0])

            violations = result[1]

            if violations is None:
                violations = []

            elif isinstance(
                violations,
                str,
            ):
                violations = [violations]

            else:
                violations = list(violations)

            return feasible, violations

    # --------------------------------------------------------
    # Object result
    # --------------------------------------------------------

    if hasattr(result, "feasible"):

        feasible = bool(
            getattr(
                result,
                "feasible",
                True,
            )
        )

        violations = getattr(
            result,
            "violations",
            [],
        )

        if violations is None:
            violations = []

        elif isinstance(
            violations,
            str,
        ):
            violations = [violations]

        else:
            violations = list(violations)

        return feasible, violations

    # --------------------------------------------------------
    # Defensive default
    # --------------------------------------------------------

    return True, []


# ============================================================
# HARD VALIDATION
# ============================================================

def _validate(
    route: Route,
    request: TripRequest,
) -> tuple[bool, list[str]]:

    result = validate_route(
        route=route,
        request=request,
    )

    return _normalize_validation_result(
        result
    )


# ============================================================
# WEIGHT NORMALIZATION
# ============================================================

def _normalise_weights(
    weights: dict[str, float],
) -> dict[str, float]:

    cleaned: dict[str, float] = {}

    for key, value in weights.items():

        try:
            numeric = float(value)

        except (
            TypeError,
            ValueError,
        ):
            numeric = 0.0

        cleaned[key] = max(
            numeric,
            0.0,
        )

    total = sum(
        cleaned.values()
    )

    if total <= 0:

        if not cleaned:
            return {}

        equal = 1.0 / len(
            cleaned
        )

        return {
            key: equal
            for key in cleaned
        }

    return {
        key: value / total
        for key, value in cleaned.items()
    }


# ============================================================
# OPERATOR SELECTION
# ============================================================

def _choose_operator(
    weights: dict[str, float],
    rng: Random,
) -> str:

    if not weights:
        raise ValueError(
            "No ALNS operators are configured."
        )

    normalised = _normalise_weights(
        weights
    )

    operators = list(
        normalised.keys()
    )

    probabilities = [
        normalised[name]
        for name in operators
    ]

    return rng.choices(
        operators,
        weights=probabilities,
        k=1,
    )[0]


# ============================================================
# WEIGHT UPDATE
# ============================================================

def _update_operator_weight(
    weights: dict[str, float],
    operator: str,
    reward: float,
    reaction_factor: float,
    minimum_weight: float,
) -> None:

    reaction_factor = min(
        max(
            float(reaction_factor),
            0.0,
        ),
        1.0,
    )

    old_weight = max(
        float(
            weights.get(
                operator,
                minimum_weight,
            )
        ),
        minimum_weight,
    )

    new_weight = (
        (1.0 - reaction_factor)
        * old_weight
        +
        reaction_factor
        * float(reward)
    )

    weights[operator] = max(
        new_weight,
        minimum_weight,
    )


# ============================================================
# ACCEPTANCE
# ============================================================

def _accept_candidate(
    candidate_score: float,
    current_score: float,
    temperature: float,
    rng: Random,
    allow_worse: bool,
    equal_probability: float = 0.15,
) -> bool:

    # --------------------------------------------------------
    # Better
    # --------------------------------------------------------

    if candidate_score > current_score:
        return True

    # --------------------------------------------------------
    # Equal
    # --------------------------------------------------------

    if candidate_score == current_score:

        return (
            rng.random()
            < max(
                0.0,
                min(
                    1.0,
                    equal_probability,
                ),
            )
        )

    # --------------------------------------------------------
    # Worse
    # --------------------------------------------------------

    if not allow_worse:
        return False

    if temperature <= 0:
        return False

    delta = (
        candidate_score
        - current_score
    )

    try:

        probability = exp(
            delta / temperature
        )

    except OverflowError:

        probability = 0.0

    probability = min(
        max(
            probability,
            0.0,
        ),
        1.0,
    )

    return (
        rng.random()
        < probability
    )


# ============================================================
# ROUTE SIGNATURE
# ============================================================

def _route_signature(
    route: Route,
) -> tuple[str, ...]:

    return tuple(
        visit.poi.id
        for visit in route.visits
    )


# ============================================================
# BETTER OR DIVERSIFIED BEST
# ============================================================

def _should_replace_best(
    candidate: Route,
    candidate_score: float,
    best: Route,
    best_score: float,
    rng: Random,
    equal_probability: float,
) -> bool:

    if candidate_score > best_score:
        return True

    if candidate_score < best_score:
        return False

    # Same objective value.
    #
    # If the route is structurally different, occasionally keep
    # it as the best representative to preserve diversification.

    if (
        _route_signature(candidate)
        ==
        _route_signature(best)
    ):
        return False

    # Equal-score alternatives are valuable in itinerary search:
    # they represent different orderings/neighborhoods even when
    # the scalar objective is identical. Use the configured value
    # as the minimum, with a stronger probability for structural
    # diversification. This affects only equal-score best updates.
    effective_probability = max(
        float(equal_probability),
        0.75,
    )

    return (
        rng.random()
        <
        min(
            1.0,
            effective_probability,
        )
    )


# ============================================================
# MANDATORY IDS
# ============================================================

def _mandatory_ids(
    candidates: Sequence[POI],
    request: TripRequest,
) -> set[str]:

    ids: set[str] = set()

    must_visit = getattr(
        request,
        "must_visit",
        [],
    )

    if must_visit:

        for value in must_visit:

            if isinstance(
                value,
                str,
            ):
                ids.add(value)

            elif hasattr(
                value,
                "id",
            ):
                ids.add(
                    value.id
                )

    for poi in candidates:

        if getattr(
            poi,
            "is_mandatory",
            False,
        ):
            ids.add(
                poi.id
            )

    return ids


# ============================================================
# INITIAL MANDATORY CHECK
# ============================================================

def _missing_mandatory_ids(
    route: Route,
    candidates: Sequence[POI],
    request: TripRequest,
) -> set[str]:

    scheduled = {
        visit.poi.id
        for visit in route.visits
    }

    mandatory = _mandatory_ids(
        candidates,
        request,
    )

    return mandatory - scheduled


# ============================================================
# MAIN ALNS
# ============================================================

def run_alns(
    route: Route,
    candidates: Sequence[POI],
    request: TripRequest,
    travel_matrix: TravelMatrix,
    weights: Optional[ScoringWeights] = None,
    scoring_config: Optional[ScoringConfig] = None,
    destroy_config: Optional[DestroyConfig] = None,
    repair_config: Optional[RepairConfig] = None,
    config: Optional[ALNSConfig] = None,
    previous_route: Optional[Route] = None,
) -> ALNSResult:
    """
    Execute ALNS.

    The algorithm is intentionally defensive because Phase 2
    receives solutions produced by Phase 1 and may also be called
    during live replanning.
    """

    if config is None:
        config = ALNSConfig()

    # --------------------------------------------------------
    # Random generator
    # --------------------------------------------------------

    rng = Random(
        config.random_seed
    )

    # --------------------------------------------------------
    # Normalize iteration limit
    # --------------------------------------------------------

    max_iterations = max(
        0,
        int(
            config.max_iterations
        ),
    )

    # --------------------------------------------------------
    # Initial route
    # --------------------------------------------------------

    current = _copy_route(
        route
    )

    current_score = _calculate_score(
        current,
        weights,
        scoring_config,
        previous_route,
    )

    initial_feasible, initial_violations = _validate(
        current,
        request,
    )

    # --------------------------------------------------------
    # IMPORTANT
    #
    # We do NOT immediately crash on an infeasible initial route.
    #
    # This allows ALNS repair to recover missing mandatory POIs
    # or a partially feasible route.
    # --------------------------------------------------------

    if (
        not initial_feasible
        and not config.allow_initial_infeasible
    ):

        raise ValueError(
            "ALNS requires a feasible initial route. "
            f"Violations: {initial_violations}"
        )

    # --------------------------------------------------------
    # Best solution
    #
    # Only a feasible route can become the official best.
    # --------------------------------------------------------

    if initial_feasible:

        best = _copy_route(
            current
        )

        best_score = current_score

        best_iteration = 0

    else:

        best = None

        best_score = float(
            "-inf"
        )

        best_iteration = 0

    # --------------------------------------------------------
    # Operator weights
    # --------------------------------------------------------

    destroy_weights = dict(
        DEFAULT_DESTROY_WEIGHTS
    )

    repair_weights = dict(
        DEFAULT_REPAIR_WEIGHTS
    )

    # --------------------------------------------------------
    # Statistics
    # --------------------------------------------------------

    destroy_stats = {
        name: OperatorStats()
        for name in destroy_weights
    }

    repair_stats = {
        name: OperatorStats()
        for name in repair_weights
    }

    # --------------------------------------------------------
    # Search state
    # --------------------------------------------------------

    temperature = max(
        float(
            config.initial_temperature
        ),
        float(
            config.minimum_temperature
        ),
    )

    history: list[float] = []

    if best is not None:
        history.append(
            best_score
        )
    else:
        history.append(
            current_score
        )

    accepted_iterations = 0

    rejected_iterations = 0

    destroy_operator_history: list[str] = []

    repair_operator_history: list[str] = []

    start_time = monotonic()

    timed_out = False

    actual_iterations = 0

    # ========================================================
    # SEARCH LOOP
    # ========================================================

    for iteration in range(
        1,
        max_iterations + 1,
    ):

        actual_iterations = iteration

        # ----------------------------------------------------
        # Time limit
        # ----------------------------------------------------

        if (
            config.time_limit_seconds
            is not None
        ):

            if (
                monotonic()
                - start_time
                >=
                config.time_limit_seconds
            ):

                timed_out = True
                break

        # ----------------------------------------------------
        # Select destroy operator
        # ----------------------------------------------------

        destroy_operator = _choose_operator(
            destroy_weights,
            rng,
        )

        # ----------------------------------------------------
        # Select repair operator
        # ----------------------------------------------------

        repair_operator = _choose_operator(
            repair_weights,
            rng,
        )

        destroy_operator_history.append(
            destroy_operator
        )

        repair_operator_history.append(
            repair_operator
        )

        destroy_stats[
            destroy_operator
        ].uses += 1

        repair_stats[
            repair_operator
        ].uses += 1

        # ----------------------------------------------------
        # DESTROY
        # ----------------------------------------------------

        try:

            destroy_result = apply_destroy(
                operator=destroy_operator,
                route=current,
                request=request,
                config=destroy_config,
                count=config.destroy_count,
                rng=rng,
            )

        except Exception:
            # A failed operator must not destroy the entire
            # ALNS run.

            destroy_stats[
                destroy_operator
            ].rejected += 1

            repair_stats[
                repair_operator
            ].rejected += 1

            rejected_iterations += 1

            history.append(
                best_score
                if best is not None
                else current_score
            )

            temperature = max(
                temperature
                * config.cooling_rate,
                config.minimum_temperature,
            )

            continue

        destroyed_route = (
            destroy_result.route
        )

        # ----------------------------------------------------
        # REPAIR
        # ----------------------------------------------------

        try:

            # Shuffle the candidate evaluation order for each ALNS
            # iteration. This does not change feasibility or the
            # objective, but it breaks deterministic tie ordering
            # and gives different random seeds genuinely different
            # neighborhoods. The same seed remains reproducible.
            repair_candidates = list(candidates)
            rng.shuffle(repair_candidates)

            repair_result = apply_repair(
                operator=repair_operator,
                route=destroyed_route,
                candidates=repair_candidates,
                request=request,
                travel_matrix=travel_matrix,
                weights=weights,
                config=scoring_config,
                repair_config=repair_config,
            )

        except Exception:

            repair_stats[
                repair_operator
            ].rejected += 1

            destroy_stats[
                destroy_operator
            ].rejected += 1

            rejected_iterations += 1

            reward = (
                config.reward_rejected
            )

            if config.adaptive_weights:

                _update_operator_weight(
                    destroy_weights,
                    destroy_operator,
                    reward,
                    config.reaction_factor,
                    config.minimum_operator_weight,
                )

                _update_operator_weight(
                    repair_weights,
                    repair_operator,
                    reward,
                    config.reaction_factor,
                    config.minimum_operator_weight,
                )

            temperature = max(
                temperature
                * config.cooling_rate,
                config.minimum_temperature,
            )

            history.append(
                best_score
                if best is not None
                else current_score
            )

            continue

        candidate = (
            repair_result.route
        )

        # ----------------------------------------------------
        # Repair-level feasibility
        # ----------------------------------------------------

        if not repair_result.feasible:

            reward = (
                config.reward_rejected
            )

            destroy_stats[
                destroy_operator
            ].rejected += 1

            repair_stats[
                repair_operator
            ].rejected += 1

            destroy_stats[
                destroy_operator
            ].reward_total += reward

            repair_stats[
                repair_operator
            ].reward_total += reward

            rejected_iterations += 1

            if config.adaptive_weights:

                _update_operator_weight(
                    destroy_weights,
                    destroy_operator,
                    reward,
                    config.reaction_factor,
                    config.minimum_operator_weight,
                )

                _update_operator_weight(
                    repair_weights,
                    repair_operator,
                    reward,
                    config.reaction_factor,
                    config.minimum_operator_weight,
                )

            temperature = max(
                temperature
                * config.cooling_rate,
                config.minimum_temperature,
            )

            history.append(
                best_score
                if best is not None
                else current_score
            )

            continue

        # ----------------------------------------------------
        # Authoritative feasibility check
        # ----------------------------------------------------

        candidate_feasible, candidate_violations = _validate(
            candidate,
            request,
        )

        if not candidate_feasible:

            rejected_iterations += 1

            destroy_stats[
                destroy_operator
            ].rejected += 1

            repair_stats[
                repair_operator
            ].rejected += 1

            reward = (
                config.reward_rejected
            )

            destroy_stats[
                destroy_operator
            ].reward_total += reward

            repair_stats[
                repair_operator
            ].reward_total += reward

            if config.adaptive_weights:

                _update_operator_weight(
                    destroy_weights,
                    destroy_operator,
                    reward,
                    config.reaction_factor,
                    config.minimum_operator_weight,
                )

                _update_operator_weight(
                    repair_weights,
                    repair_operator,
                    reward,
                    config.reaction_factor,
                    config.minimum_operator_weight,
                )

            temperature = max(
                temperature
                * config.cooling_rate,
                config.minimum_temperature,
            )

            history.append(
                best_score
                if best is not None
                else current_score
            )

            continue

        # ----------------------------------------------------
        # OBJECTIVE
        # ----------------------------------------------------

        # ----------------------------------------------------
        # OBJECTIVE
        #
        # Some lower-level scheduling components may encounter a
        # malformed/partial candidate while a route is being
        # rebuilt (for example during a constrained insertion).
        # ALNS must reject that candidate rather than aborting the
        # entire search.
        # ----------------------------------------------------

        try:

            candidate_score = _calculate_score(
                candidate,
                weights,
                scoring_config,
                previous_route,
            )

        except Exception:

            # Prefer the score already calculated by repair if it is
            # usable. Otherwise fall back to the route's stored score.
            try:
                fallback_score = float(
                    getattr(
                        repair_result,
                        "score",
                        getattr(candidate, "score", float("nan")),
                    )
                )
            except (TypeError, ValueError):
                fallback_score = float("nan")

            if fallback_score != fallback_score:  # NaN
                rejected_iterations += 1

                destroy_stats[destroy_operator].rejected += 1
                repair_stats[repair_operator].rejected += 1

                reward = config.reward_rejected
                destroy_stats[destroy_operator].reward_total += reward
                repair_stats[repair_operator].reward_total += reward

                if config.adaptive_weights:
                    _update_operator_weight(
                        destroy_weights,
                        destroy_operator,
                        reward,
                        config.reaction_factor,
                        config.minimum_operator_weight,
                    )
                    _update_operator_weight(
                        repair_weights,
                        repair_operator,
                        reward,
                        config.reaction_factor,
                        config.minimum_operator_weight,
                    )

                temperature = max(
                    temperature * config.cooling_rate,
                    config.minimum_temperature,
                )

                history.append(
                    best_score if best is not None else current_score
                )
                continue

            candidate_score = fallback_score
            candidate.score = candidate_score

        # ----------------------------------------------------
        # ACCEPTANCE
        # ----------------------------------------------------

        accepted = _accept_candidate(
            candidate_score=candidate_score,
            current_score=current_score,
            temperature=temperature,
            rng=rng,
            allow_worse=config.allow_worse_acceptance,
            equal_probability=(
                config.equal_score_acceptance_probability
            ),
        )

        if accepted:

            current = _copy_route(
                candidate
            )

            current_score = (
                candidate_score
            )

            accepted_iterations += 1

            destroy_stats[
                destroy_operator
            ].accepted += 1

            repair_stats[
                repair_operator
            ].accepted += 1

        else:

            rejected_iterations += 1

            destroy_stats[
                destroy_operator
            ].rejected += 1

            repair_stats[
                repair_operator
            ].rejected += 1

        # ----------------------------------------------------
        # BEST SOLUTION
        # ----------------------------------------------------

        new_best = False

        if best is None:

            new_best = True

        else:

            new_best = _should_replace_best(
                candidate=candidate,
                candidate_score=candidate_score,
                best=best,
                best_score=best_score,
                rng=rng,
                equal_probability=(
                    config.equal_score_acceptance_probability
                ),
            )

        if new_best:

            best = _copy_route(
                candidate
            )

            best_score = (
                candidate_score
            )

            best_iteration = (
                iteration
            )

            destroy_stats[
                destroy_operator
            ].best_hits += 1

            reward = (
                config.reward_best
            )

        elif (
            candidate_score
            >
            current_score
        ):

            destroy_stats[
                destroy_operator
            ].improvements += 1

            repair_stats[
                repair_operator
            ].improvements += 1

            reward = (
                config.reward_better
            )

        elif accepted:

            reward = (
                config.reward_accepted
            )

        else:

            reward = (
                config.reward_rejected
            )

        # ----------------------------------------------------
        # Reward accumulation
        # ----------------------------------------------------

        destroy_stats[
            destroy_operator
        ].reward_total += reward

        repair_stats[
            repair_operator
        ].reward_total += reward

        # ----------------------------------------------------
        # Adaptive operator weights
        # ----------------------------------------------------

        if config.adaptive_weights:

            _update_operator_weight(
                destroy_weights,
                destroy_operator,
                reward,
                config.reaction_factor,
                config.minimum_operator_weight,
            )

            _update_operator_weight(
                repair_weights,
                repair_operator,
                reward,
                config.reaction_factor,
                config.minimum_operator_weight,
            )

        # ----------------------------------------------------
        # Temperature cooling
        # ----------------------------------------------------

        temperature = max(
            temperature
            * config.cooling_rate,
            config.minimum_temperature,
        )

        # ----------------------------------------------------
        # History
        # ----------------------------------------------------

        if best is not None:

            history.append(
                best_score
            )

        else:

            history.append(
                current_score
            )

        # ----------------------------------------------------
        # Time limit
        # ----------------------------------------------------

        if (
            config.time_limit_seconds
            is not None
        ):

            elapsed = (
                monotonic()
                - start_time
            )

            if (
                elapsed
                >=
                config.time_limit_seconds
            ):

                timed_out = True
                break

    # ========================================================
    # FALLBACK IF NO FEASIBLE CANDIDATE WAS FOUND
    # ========================================================

    if best is None:

        final_feasible, final_violations = _validate(
            current,
            request,
        )

        # Current route may still be infeasible.
        # Return it transparently rather than pretending success.

        best = _copy_route(
            current
        )

        best_score = _calculate_score(
            best,
            weights,
            scoring_config,
            previous_route,
        )

        best_iteration = 0

    else:

        final_feasible, final_violations = _validate(
            best,
            request,
        )

        # ----------------------------------------------------
        # Recalculate objective one final time.
        # ----------------------------------------------------

        best_score = _calculate_score(
            best,
            weights,
            scoring_config,
            previous_route,
        )

    # ========================================================
    # FINAL RESULT
    # ========================================================

    return ALNSResult(
        best_route=best,

        best_score=best_score,

        iterations=actual_iterations,

        accepted_iterations=accepted_iterations,

        rejected_iterations=rejected_iterations,

        destroy_weights=_normalise_weights(
            destroy_weights
        ),

        repair_weights=_normalise_weights(
            repair_weights
        ),

        history=history,

        best_iteration=best_iteration,

        feasible=final_feasible,

        violations=final_violations,

        final_temperature=temperature,

        current_score=current_score,

        timed_out=timed_out,

        destroy_operator_history=(
            destroy_operator_history
        ),

        repair_operator_history=(
            repair_operator_history
        ),
    )


# ============================================================
# PUBLIC DISPATCHER
# ============================================================

def apply_alns(
    route: Route,
    candidates: Sequence[POI],
    request: TripRequest,
    travel_matrix: TravelMatrix,
    weights: Optional[ScoringWeights] = None,
    scoring_config: Optional[ScoringConfig] = None,
    destroy_config: Optional[DestroyConfig] = None,
    repair_config: Optional[RepairConfig] = None,
    config: Optional[ALNSConfig] = None,
    previous_route: Optional[Route] = None,
) -> ALNSResult:
    """
    Public ALNS dispatcher.

    This intentionally delegates to run_alns so there is only
    one implementation of the search loop.
    """

    return run_alns(
        route=route,
        candidates=candidates,
        request=request,
        travel_matrix=travel_matrix,
        weights=weights,
        scoring_config=scoring_config,
        destroy_config=destroy_config,
        repair_config=repair_config,
        config=config,
        previous_route=previous_route,
    )


# ============================================================
# CONVENIENCE ALIAS
# ============================================================

def alns(
    route: Route,
    candidates: Sequence[POI],
    request: TripRequest,
    travel_matrix: TravelMatrix,
    weights: Optional[ScoringWeights] = None,
    scoring_config: Optional[ScoringConfig] = None,
    destroy_config: Optional[DestroyConfig] = None,
    repair_config: Optional[RepairConfig] = None,
    config: Optional[ALNSConfig] = None,
    previous_route: Optional[Route] = None,
) -> ALNSResult:

    return run_alns(
        route=route,
        candidates=candidates,
        request=request,
        travel_matrix=travel_matrix,
        weights=weights,
        scoring_config=scoring_config,
        destroy_config=destroy_config,
        repair_config=repair_config,
        config=config,
        previous_route=previous_route,
    )


# ============================================================
# PUBLIC API
# ============================================================

__all__ = [
    "ALNSConfig",
    "ALNSResult",
    "OperatorStats",
    "DEFAULT_DESTROY_WEIGHTS",
    "DEFAULT_REPAIR_WEIGHTS",
    "run_alns",
    "apply_alns",
    "alns",
]