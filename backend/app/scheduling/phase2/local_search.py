from __future__ import annotations

"""Phase 3 — Local Search refinement for the tour scheduling module.

This module refines a feasible route produced by Phase 1 / ALNS using
relocate, swap, and 2-opt neighbourhood moves. Every candidate is rebuilt
so travel times, arrival/departure times, waiting times, and route totals
are recalculated before feasibility and objective checks.

Locked and completed visits are treated as immutable anchors: their order,
position, status, and scheduled arrival/departure times must not change.
"""

from dataclasses import dataclass, field
from typing import Optional, Sequence

from ..models import Route, TripRequest, Visit, VisitStatus
from ..travel import TravelMatrix
from ..scoring import (
    ScoringConfig,
    ScoringWeights,
    calculate_route_score,
)
from ..constraints import validate_route
from ..phase1.insertion import rebuild_route

@dataclass
class LocalSearchConfig:
    """Controls the local-search budget and neighbourhoods."""

    max_iterations: int = 100
    operators: tuple[str, ...] = ("relocate", "swap", "2-opt")
    improvement_epsilon: float = 1e-9
    best_improvement: bool = True


@dataclass
class LocalSearchResult:
    """Result and diagnostics returned by :func:`local_search`."""

    best_route: Route
    best_score: float
    iterations: int
    moves_accepted: int
    feasible: bool
    violations: list[str] = field(default_factory=list)
    history: list[float] = field(default_factory=list)
    operator_counts: dict[str, int] = field(default_factory=dict)

    def __iter__(self):
        # Convenient compatibility: route, score = result
        yield self.best_route
        yield self.best_score


def _copy_route(route: Route) -> Route:
    """Copy route containers while retaining the existing Visit/POI objects."""
    return Route(
        visits=list(route.visits),
        total_cost=float(getattr(route, "total_cost", 0.0)),
        total_distance_km=float(getattr(route, "total_distance_km", 0.0)),
        total_travel_time_minutes=int(
            getattr(route, "total_travel_time_minutes", 0)
        ),
        total_waiting_time_minutes=int(
            getattr(route, "total_waiting_time_minutes", 0)
        ),
        score=float(getattr(route, "score", 0.0)),
    )


def _is_protected(visit: Visit) -> bool:
    """Whether a visit must remain fixed during local search."""
    status = getattr(visit, "status", None)
    completed = status == VisitStatus.COMPLETED
    return bool(
        getattr(visit, "locked", False)
        or getattr(visit.poi, "is_locked", False)
        or completed
    )


def _protected_signature(route: Route) -> tuple[tuple, ...]:
    """Capture protected visits' identity, position, status, and times."""
    return tuple(
        (
            index,
            visit.poi.id,
            visit.status,
            visit.arrival_time,
            visit.departure_time,
        )
        for index, visit in enumerate(route.visits)
        if _is_protected(visit)
    )


def _copy_visit_metadata(rebuilt: Route, original: Route) -> None:
    """Restore Visit state flags/status after ``rebuild_route`` creates visits."""
    original_by_id = {visit.poi.id: visit for visit in original.visits}
    for visit in rebuilt.visits:
        old = original_by_id.get(visit.poi.id)
        if old is not None:
            visit.status = old.status
            visit.locked = bool(
                getattr(old, "locked", False)
                or getattr(old.poi, "is_locked", False)
            )


def _score(
    route: Route,
    weights: Optional[ScoringWeights],
    scoring_config: Optional[ScoringConfig],
    previous_route: Optional[Route],
) -> float:
    value = float(
        calculate_route_score(
            route=route,
            weights=weights,
            config=scoring_config,
            previous_route=previous_route,
        )
    )
    route.score = value
    return value


def _movable_segments(route: Route) -> list[tuple[int, int]]:
    """Return inclusive ranges between protected anchors."""
    segments: list[tuple[int, int]] = []
    start = 0
    for index, visit in enumerate(route.visits):
        if _is_protected(visit):
            if start < index:
                segments.append((start, index - 1))
            start = index + 1
    if start < len(route.visits):
        segments.append((start, len(route.visits) - 1))
    return segments


def _candidate_orders(
    route: Route,
    operators: Sequence[str],
):
    """Yield (operator, reordered Visit list) candidates."""
    visits = list(route.visits)
    n = len(visits)

    for operator in operators:
        if operator not in {"relocate", "swap", "2-opt"}:
            raise ValueError(
                f"Unknown local-search operator: {operator!r}. "
                "Choose 'relocate', 'swap', or '2-opt'."
            )

        for left, right in _movable_segments(route):
            if right - left + 1 < 2:
                continue

            if operator == "relocate":
                for source in range(left, right + 1):
                    for target in range(left, right + 1):
                        if source == target:
                            continue
                        candidate = visits.copy()
                        moved = candidate.pop(source)
                        candidate.insert(target, moved)
                        yield operator, candidate

            elif operator == "swap":
                for first in range(left, right + 1):
                    for second in range(first + 1, right + 1):
                        candidate = visits.copy()
                        candidate[first], candidate[second] = (
                            candidate[second], candidate[first]
                        )
                        yield operator, candidate

            else:  # 2-opt: reverse each contiguous subsegment
                for first in range(left, right):
                    for second in range(first + 1, right + 1):
                        candidate = visits.copy()
                        candidate[first : second + 1] = reversed(
                            candidate[first : second + 1]
                        )
                        yield operator, candidate


def _evaluate_candidate(
    ordered_visits: list[Visit],
    current_route: Route,
    request: TripRequest,
    travel_matrix: TravelMatrix,
    weights: Optional[ScoringWeights],
    scoring_config: Optional[ScoringConfig],
    previous_route: Optional[Route],
) -> tuple[Optional[Route], Optional[float]]:
    """Rebuild, preserve metadata, validate, and score one candidate."""
    rebuilt = rebuild_route(
        visits=ordered_visits,
        request=request,
        travel_matrix=travel_matrix,
    )
    if rebuilt is None:
        return None, None

    _copy_visit_metadata(rebuilt, current_route)

    # Do not permit any change to a locked/completed visit's position or time.
    if _protected_signature(rebuilt) != _protected_signature(current_route):
        return None, None

    validation = validate_route(route=rebuilt, request=request)
    if isinstance(validation, tuple):
        feasible = bool(validation[0])
        violations = validation[1] if len(validation) > 1 else []
    elif isinstance(validation, bool):
        feasible, violations = validation, []
    else:
        violations = list(validation or [])
        feasible = not violations

    if not feasible:
        return None, None

    try:
        candidate_score = _score(
            rebuilt,
            weights,
            scoring_config,
            previous_route,
        )
    except Exception:
        # A malformed candidate should not terminate the search.
        return None, None

    return rebuilt, candidate_score


def local_search(
    route: Route,
    request: TripRequest,
    travel_matrix: TravelMatrix,
    weights: Optional[ScoringWeights] = None,
    scoring_config: Optional[ScoringConfig] = None,
    previous_route: Optional[Route] = None,
    config: Optional[LocalSearchConfig] = None,
) -> LocalSearchResult:
    """Improve a route using feasible relocate, swap, and 2-opt moves.

    The search uses best-improvement by default: it examines the configured
    neighbourhood and accepts the best feasible move whose score improves by
    more than ``improvement_epsilon``. It stops at a local optimum or when
    ``max_iterations`` accepted improvement rounds have been performed.

    Note: the current route should normally be the feasible ``best_route``
    returned by ALNS. If it is infeasible, this function returns it unchanged
    with its validation violations rather than claiming a successful result.
    """
    if config is None:
        config = LocalSearchConfig()

    current = _copy_route(route)
    initial_validation = validate_route(route=current, request=request)
    if isinstance(initial_validation, tuple):
        initially_feasible = bool(initial_validation[0])
        initial_violations = list(
            initial_validation[1] if len(initial_validation) > 1 else []
        )
    elif isinstance(initial_validation, bool):
        initially_feasible, initial_violations = initial_validation, []
    else:
        initial_violations = list(initial_validation or [])
        initially_feasible = not initial_violations

    if not initially_feasible:
        return LocalSearchResult(
            best_route=current,
            best_score=float(getattr(current, "score", 0.0)),
            iterations=0,
            moves_accepted=0,
            feasible=False,
            violations=initial_violations,
            history=[float(getattr(current, "score", 0.0))],
            operator_counts={},
        )

    current_score = _score(current, weights, scoring_config, previous_route)
    history = [current_score]
    operator_counts = {name: 0 for name in config.operators}
    accepted_moves = 0
    iterations = 0
    max_iterations = max(0, int(config.max_iterations))

    while iterations < max_iterations:
        iterations += 1
        best_candidate: Optional[Route] = None
        best_candidate_score = current_score
        best_operator: Optional[str] = None

        for operator, order in _candidate_orders(current, config.operators):
            # Identical sequences cannot improve anything.
            if [v.poi.id for v in order] == [v.poi.id for v in current.visits]:
                continue

            candidate, candidate_score = _evaluate_candidate(
                ordered_visits=order,
                current_route=current,
                request=request,
                travel_matrix=travel_matrix,
                weights=weights,
                scoring_config=scoring_config,
                previous_route=previous_route,
            )
            if candidate is None or candidate_score is None:
                continue

            if candidate_score > best_candidate_score + config.improvement_epsilon:
                best_candidate = candidate
                best_candidate_score = candidate_score
                best_operator = operator
                if not config.best_improvement:
                    break

        if best_candidate is None:
            # No strictly improving feasible neighbour was found.
            iterations -= 1
            break

        current = best_candidate
        current_score = best_candidate_score
        accepted_moves += 1
        if best_operator is not None:
            operator_counts[best_operator] = operator_counts.get(best_operator, 0) + 1
        history.append(current_score)

    final_validation = validate_route(route=current, request=request)
    if isinstance(final_validation, tuple):
        feasible = bool(final_validation[0])
        violations = list(final_validation[1] if len(final_validation) > 1 else [])
    elif isinstance(final_validation, bool):
        feasible, violations = final_validation, []
    else:
        violations = list(final_validation or [])
        feasible = not violations

    return LocalSearchResult(
        best_route=current,
        best_score=current_score,
        iterations=iterations,
        moves_accepted=accepted_moves,
        feasible=feasible,
        violations=violations,
        history=history,
        operator_counts=operator_counts,
    )


# Alternate descriptive name for callers that prefer an explicit verb.
improve_route = local_search


__all__ = [
    "LocalSearchConfig",
    "LocalSearchResult",
    "local_search",
    "improve_route",
]
