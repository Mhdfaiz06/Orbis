"""Pure itinerary evaluation metrics (no backend imports)."""

from __future__ import annotations

import math
import statistics
from typing import Any


def _itinerary(plan: dict[str, Any]) -> dict[str, Any]:
    inner = plan.get("itinerary")
    if isinstance(inner, dict):
        return inner
    return plan


def visit_ids(plan: dict[str, Any]) -> list[str]:
    """Return all scheduled POI IDs in chronological order across all days."""
    days = _itinerary(plan).get("days", [])
    return [
        visit["poi_id"]
        for day in days
        for visit in day.get("visits", [])
        if "poi_id" in visit
    ]


def stop_count(plan: dict[str, Any]) -> int:
    """Return total number of scheduled stops in the itinerary."""
    return len(visit_ids(plan))


def travel_minutes(plan: dict[str, Any]) -> int:
    """Return total travel minutes across all days."""
    it = _itinerary(plan)
    days = it.get("days", [])
    visits = [v for d in days for v in d.get("visits", [])]
    if visits and any("travel_minutes" in v for v in visits):
        return int(sum(v.get("travel_minutes", 0) for v in visits))
    totals = it.get("totals")
    if isinstance(totals, dict) and "travel_minutes" in totals:
        return int(totals["travel_minutes"])
    return int(sum(d.get("totals", {}).get("travel_minutes", 0) for d in days))


def plan_value(plan: dict[str, Any]) -> float:
    """Return total recommendation value across all scheduled stops."""
    it = _itinerary(plan)
    visits = [v for d in it.get("days", []) for v in d.get("visits", [])]
    if visits and any("recommendation_score" in v or "score" in v for v in visits):
        return float(
            sum(v.get("recommendation_score", v.get("score", 0.0)) for v in visits)
        )
    if it.get("score") is not None:
        return float(it["score"])
    return float(len(visits))


def stability(before: dict[str, Any], after: dict[str, Any]) -> float:
    """Fraction of unique stops from `before` retained in `after`."""
    before_set = set(visit_ids(before))
    after_set = set(visit_ids(after))
    if not before_set:
        return 1.0 if not after_set else 0.0
    return len(before_set & after_set) / len(before_set)


def compare(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    """Compare an updated plan `after` against the baseline `before`."""
    val_before = plan_value(before)
    val_after = plan_value(after)
    trav_before = travel_minutes(before)
    trav_after = travel_minutes(after)
    stops_before = stop_count(before)
    stops_after = stop_count(after)
    it_after = _itinerary(after)

    return {
        "stability": round(stability(before, after), 6),
        "value_before": round(val_before, 4),
        "value_after": round(val_after, 4),
        "value_delta": round(val_after - val_before, 4),
        "value_retained": round(val_after / val_before, 6) if val_before > 0 else 1.0,
        "travel_before": trav_before,
        "travel_after": trav_after,
        "travel_delta": trav_after - trav_before,
        "stops_before": stops_before,
        "stops_after": stops_after,
        "stops_delta": stops_after - stops_before,
        "feasible": bool(it_after.get("feasible", True)),
    }


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate numeric and boolean trial metrics into summary statistics."""
    if not rows:
        return {"count": 0}

    summary: dict[str, Any] = {"count": len(rows)}
    keys: list[str] = []
    for row in rows:
        for k in row:
            if k not in keys:
                keys.append(k)

    for key in keys:
        vals = [r[key] for r in rows if key in r and r[key] is not None]
        if not vals:
            continue
        if all(isinstance(v, bool) for v in vals):
            true_count = sum(1 for v in vals if v)
            summary[key] = {
                "true_count": true_count,
                "count": len(vals),
                "rate": round(true_count / len(vals), 6),
            }
        elif all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in vals):
            fvals = [float(v) for v in vals if not math.isnan(float(v))]
            if not fvals:
                continue
            summary[key] = {
                "mean": round(statistics.mean(fvals), 4),
                "median": round(statistics.median(fvals), 4),
                "min": round(min(fvals), 4),
                "max": round(max(fvals), 4),
                "std": round(statistics.stdev(fvals), 4) if len(fvals) > 1 else 0.0,
            }

    return summary
