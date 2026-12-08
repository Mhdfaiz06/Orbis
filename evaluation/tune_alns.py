"""ALNS iteration count sweep (30, 100, 300, 1000) on offline Munnar plans."""

from __future__ import annotations

import statistics
import time
from typing import Any, Sequence

from .adapter import make_plan
from .metrics import plan_value, stop_count, travel_minutes

ITERATION_GRID: tuple[int, ...] = (30, 100, 300, 1000)


def _choose_iterations(rows: list[dict[str, Any]]) -> tuple[int, str]:
    """Select the smallest iteration count that achieves >=99% of peak score & value."""
    if not rows:
        return 30, "default fallback"

    feasible_rows = [r for r in rows if r["feasible_rate"] >= 1.0] or rows
    best_score = max(r["mean_score"] for r in feasible_rows)
    best_value = max(r["mean_value"] for r in feasible_rows)

    for row in sorted(feasible_rows, key=lambda r: r["iterations"]):
        score_ok = best_score <= 0 or row["mean_score"] >= 0.99 * best_score
        value_ok = best_value <= 0 or row["mean_value"] >= 0.99 * best_value
        if score_ok and value_ok:
            return int(row["iterations"]), (
                f"Smallest budget within 1% of peak score ({best_score:.2f}) and value ({best_value:.2f}) "
                f"without plateau overhead."
            )

    best_row = max(feasible_rows, key=lambda r: (r["mean_value"], r["mean_score"], -r["iterations"]))
    return int(best_row["iterations"]), "Highest mean value and score."


def tune_alns(
    iterations_list: Sequence[int] = ITERATION_GRID,
    n_trials: int = 5,
    seed: int = 0,
    measure_timing: bool = False,
) -> dict[str, Any]:
    """Evaluate ALNS over `iterations_list` on `n_trials` deterministic Munnar profiles."""
    rows: list[dict[str, Any]] = []

    for iters in iterations_list:
        values: list[float] = []
        scores: list[float] = []
        travels: list[int] = []
        stops: list[int] = []
        feasible_count = 0
        timings_ms: list[float] = []

        for offset in range(n_trials):
            t0 = time.perf_counter()
            plan = make_plan(seed + offset, alns_iterations=int(iters))
            dt_ms = (time.perf_counter() - t0) * 1000.0
            timings_ms.append(dt_ms)

            values.append(plan_value(plan))
            scores.append(float(plan.get("score") or 0.0))
            travels.append(travel_minutes(plan))
            stops.append(stop_count(plan))
            if plan.get("feasible", True):
                feasible_count += 1

        row: dict[str, Any] = {
            "iterations": int(iters),
            "n_trials": n_trials,
            "mean_value": round(statistics.mean(values), 4),
            "mean_score": round(statistics.mean(scores), 4),
            "mean_travel_minutes": round(statistics.mean(travels), 4),
            "mean_stops": round(statistics.mean(stops), 4),
            "feasible_rate": round(feasible_count / n_trials, 6) if n_trials else 0.0,
        }
        if measure_timing:
            row["mean_ms"] = round(statistics.mean(timings_ms), 1)
        rows.append(row)

    chosen, rationale = _choose_iterations(rows)
    return {
        "n_trials": n_trials,
        "seed": seed,
        "rows": rows,
        "chosen_alns_iterations": chosen,
        "rationale": rationale,
    }


def main() -> None:
    report = tune_alns(measure_timing=True)
    print(f"ALNS tuning ({report['n_trials']} trials, seed={report['seed']}):")
    for row in report["rows"]:
        print(
            f"  iters={row['iterations']:>4} | val={row['mean_value']:.2f} | "
            f"score={row['mean_score']:.2f} | travel={row['mean_travel_minutes']:.1f}m | "
            f"stops={row['mean_stops']:.2f} | feasible={row['feasible_rate']:.0%} | "
            f"ms={row.get('mean_ms', 0.0):.1f}"
        )
    print(f"Chosen ALNS_ITERATIONS = {report['chosen_alns_iterations']} ({report['rationale']})")


if __name__ == "__main__":
    main()
