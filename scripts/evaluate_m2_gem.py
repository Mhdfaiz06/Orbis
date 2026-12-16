"""Reproducible M2/M4 ranking evaluation on Munnar POIs.

Computes two offline comparisons using strictly repository datasets and deterministic simulation:
  1. Interest-only baseline vs. cold-start Gem Score (S seasonal demand estimate, F user fit, D hazard).
  2. Cold-start Gem Score (no place_stats) vs. Gem Score with simulated learning activity
     (generated via ``scripts/simulate_trips.py`` + ``learning/aggregate.py``, ``simulated=True``).

Never fabricates Google ratings or claims simulated activity represents real ORBiS user telemetry.

Usage:
    python scripts/evaluate_m2_gem.py
    python scripts/evaluate_m2_gem.py --write-results
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.app.services.poi_repository import load_region_pois  # noqa: E402
from backend.app.signals import JsonSignalStore  # noqa: E402
from learning.aggregate import place_stats as aggregate_place_stats  # noqa: E402
from recommender.canned import _category_score, _interest_score, _interest_tokens  # noqa: E402
from recommender.gem import (  # noqa: E402
    load_gem_config,
    parse_trip_month,
    rank_by_gem,
    summarize_place_stats,
)
from recommender.scoring import calculate_budget_score, calculate_fit_score  # noqa: E402
from recommender.weather_scoring import calculate_weather_score  # noqa: E402
from scripts.simulate_trips import simulate  # noqa: E402

RESULTS_PATH = REPO_ROOT / "evaluation" / "results.json"
HIGH_HAZARD_THRESHOLD = 0.65
SIMULATED_TRIPS = 80
SIMULATED_SEED = 7


def interest_only_rank(user_preferences: dict[str, Any], pois: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Baseline M0/V1 ranking using preference interest/category/budget/weather without Gem signals."""

    tokens = _interest_tokens(user_preferences.get("interests") or [])
    preferred = set(user_preferences.get("preferred_categories") or [])
    must_visit = set(user_preferences.get("must_visit") or [])
    rows: list[dict[str, Any]] = []

    for poi in pois:
        mandatory = poi["poi_id"] in must_visit or poi["name"] in must_visit
        interest_match, _ = _interest_score(poi, tokens)
        cat_match = _category_score(poi, preferred)
        relevant = interest_match > 0 or cat_match > 0 or (not tokens and not preferred and not must_visit)
        if not relevant and not mandatory:
            continue
        budget_match = calculate_budget_score(user_preferences["budget"], poi["entry_cost"])
        weather_match = calculate_weather_score(
            user_preferences["weather_condition"], poi["indoor"], poi["outdoor"]
        )
        total = interest_match + cat_match + (2 if mandatory else 0) + 1 + budget_match + weather_match
        rows.append({"poi": poi, "score": total})

    rows.sort(key=lambda r: (-r["score"], r["poi"]["poi_id"]))
    return rows


def _spearman_rho(ids_a: list[str], ids_b: list[str]) -> Optional[float]:
    """Compute Spearman rank correlation over items common to both ordered rankings."""

    common = [pid for pid in ids_a if pid in set(ids_b)]
    n = len(common)
    if n < 2:
        return None
    rank_a = {pid: idx + 1 for idx, pid in enumerate(pid for pid in ids_a if pid in common)}
    b_filtered = [pid for pid in ids_b if pid in common]
    rank_b = {pid: idx + 1 for idx, pid in enumerate(b_filtered)}
    d2 = sum((rank_a[pid] - rank_b[pid]) ** 2 for pid in common)
    rho = 1.0 - (6.0 * d2) / (n * (n * n - 1))
    return round(rho, 4)


def _season_entry(signal_index: dict[str, dict], pid: str, month: Optional[int]) -> dict[str, Any]:
    sig = signal_index.get(pid) or {}
    if month is None:
        return {}
    for row in sig.get("season") or []:
        if isinstance(row, dict) and row.get("month") == month:
            return row
    return {}


def _top_k_quality(
    ranked_pois: list[dict[str, Any]],
    *,
    prefs: dict[str, Any],
    signal_index: dict[str, dict],
    month: Optional[int],
    learned_summary: Optional[dict[str, dict[str, Any]]] = None,
    k: int = 10,
) -> dict[str, Any]:
    """Compute objective top-k fit, hazard, demand, and (optional) learned-popularity metrics."""

    top = ranked_pois[:k]
    if not top:
        return {
            "top_k": 0,
            "mean_fit": None,
            "mean_hazard": None,
            "high_hazard_count": 0,
            "mean_demand_index": None,
            "mean_learned_popularity": None,
        }

    fits = [calculate_fit_score(prefs, p) for p in top]
    hazards: list[float] = []
    demands: list[float] = []
    high_hazard_count = 0
    learned_vals: list[float] = []

    for poi in top:
        pid = poi["poi_id"]
        m_row = _season_entry(signal_index, pid, month)
        h = m_row.get("hazard")
        d = m_row.get("demand_index")
        if isinstance(h, (int, float)):
            hazards.append(float(h))
            if float(h) >= HIGH_HAZARD_THRESHOLD:
                high_hazard_count += 1
        if isinstance(d, (int, float)):
            demands.append(float(d))
        if learned_summary is not None:
            key = poi.get("poi_key") or pid
            entry = learned_summary.get(key) or learned_summary.get(pid) or {}
            learned_vals.append(float(entry.get("learned") or 0.0))

    return {
        "top_k": len(top),
        "mean_fit": round(sum(fits) / len(fits), 4),
        "mean_hazard": round(sum(hazards) / len(hazards), 4) if hazards else None,
        "high_hazard_count": high_hazard_count,
        "mean_demand_index": round(sum(demands) / len(demands), 4) if demands else None,
        "mean_learned_popularity": round(sum(learned_vals) / len(learned_vals), 4) if learned_vals else None,
    }


def _describe_gem_change(
    *,
    category: str,
    old_rank: int,
    new_rank: Optional[int],
    hazard: Optional[float],
    demand: Optional[float],
    hard_limit: float,
) -> str:
    if new_rank is None:
        return f"Excluded before ranking because measured climate hazard {hazard} >= {hard_limit} hard limit."
    shift = old_rank - new_rank
    if shift > 0:
        return (
            f"Rose {shift} places ({old_rank} -> {new_rank}): low climate hazard ({hazard}) and "
            f"seasonal demand ({demand}) favored indoor/low-risk {category}."
        )
    return (
        f"Dropped {abs(shift)} places ({old_rank} -> {new_rank}): penalized by higher weather hazard "
        f"({hazard}) relative to lower-risk options."
    )


def _describe_learning_change(entry: dict[str, Any], before_rank: int, after_rank: int) -> str:
    shift = before_rank - after_rank
    direction = f"Rose {shift}" if shift > 0 else f"Shifted {shift}"
    return (
        f"{direction} places ({before_rank} -> {after_rank}) after simulated trips: "
        f"visits={entry['simulated_visits']}, adds={entry['simulated_adds']}, "
        f"learned={entry['learned_popularity']} (n_trips={entry['n_trips']})."
    )


def run_evaluation() -> dict[str, Any]:
    data_dir = REPO_ROOT / "data"
    pois = load_region_pois("munnar", data_dir)
    signal_store = JsonSignalStore(data_dir / "signals_snapshot.json")
    cfg = load_gem_config()
    signal_index = signal_store.load_all()

    with_rating = sum(1 for p in pois if (signal_index.get(p["poi_id"]) or {}).get("rating") is not None)
    with_season = sum(1 for p in pois if (signal_index.get(p["poi_id"]) or {}).get("season"))

    scenarios = [
        {
            "name": "munnar_october_tea_and_nature",
            "preferences": {
                "destination": "Munnar",
                "start_date": "2026-10-10",
                "number_of_days": 3,
                "budget": 5000,
                "currency": "INR",
                "daily_start_time": "09:00",
                "daily_end_time": "18:00",
                "travel_mode": "driving",
                "interests": ["tea", "nature", "history"],
                "preferred_categories": ["museum", "nature", "historical"],
                "must_visit": [],
                "group_size": 2,
                "accessibility_required": False,
                "weather_condition": "clear",
            },
        },
        {
            "name": "munnar_july_monsoon_nature_and_museums",
            "preferences": {
                "destination": "Munnar",
                "start_date": "2026-07-15",
                "number_of_days": 2,
                "budget": 5000,
                "currency": "INR",
                "daily_start_time": "09:00",
                "daily_end_time": "18:00",
                "travel_mode": "driving",
                "interests": ["tea", "nature", "waterfalls"],
                "preferred_categories": ["nature", "museum"],
                "must_visit": [],
                "group_size": 2,
                "accessibility_required": False,
                "weather_condition": "clear",
            },
        },
    ]

    scenario_reports: list[dict[str, Any]] = []
    learning_reports: list[dict[str, Any]] = []

    for scenario in scenarios:
        prefs = scenario["preferences"]
        month = parse_trip_month(prefs) or 10
        baseline = interest_only_rank(prefs, pois)
        gem_cold = rank_by_gem(prefs, pois, signal_store=signal_store, place_stats=None)

        base_ids = [item["poi"]["poi_id"] for item in baseline]
        gem_ids = [item["poi"]["poi_id"] for item in gem_cold]
        old_pos = {pid: idx + 1 for idx, pid in enumerate(base_ids)}
        new_pos = {pid: idx + 1 for idx, pid in enumerate(gem_ids)}
        gem_by_id = {item["poi"]["poi_id"]: item for item in gem_cold}

        changes: list[dict[str, Any]] = []
        abs_shifts: list[int] = []
        for pid, old_rank in old_pos.items():
            if pid not in new_pos:
                poi_obj = next(x["poi"] for x in baseline if x["poi"]["poi_id"] == pid)
                sig = signal_index.get(pid) or {}
                m_row = _season_entry(signal_index, pid, month)
                hazard_val = m_row.get("hazard")
                changes.append({
                    "poi_id": pid,
                    "name": poi_obj["name"],
                    "category": poi_obj["category"],
                    "old_rank": old_rank,
                    "new_rank": None,
                    "status": f"excluded (hazard {hazard_val} >= {cfg['hard_hazard_limit']})",
                    "rating": sig.get("rating"),
                    "rating_count": sig.get("rating_count"),
                    "demand_index": m_row.get("demand_index"),
                    "hazard": hazard_val,
                    "learned_visits": None,
                    "reason": _describe_gem_change(
                        category=poi_obj["category"],
                        old_rank=old_rank,
                        new_rank=None,
                        hazard=hazard_val,
                        demand=m_row.get("demand_index"),
                        hard_limit=cfg["hard_hazard_limit"],
                    ),
                })
                continue
            new_rank = new_pos[pid]
            if new_rank != old_rank:
                abs_shifts.append(abs(old_rank - new_rank))
                entry = gem_by_id[pid]
                changes.append({
                    "poi_id": pid,
                    "name": entry["poi"]["name"],
                    "category": entry["poi"]["category"],
                    "old_rank": old_rank,
                    "new_rank": new_rank,
                    "shift": old_rank - new_rank,
                    "gem_score": entry["gem_score"],
                    "parts": entry["parts"],
                    "rating": entry["facts"]["rating"],
                    "rating_count": entry["facts"]["rating_count"],
                    "demand_index": entry["facts"]["demand_index"],
                    "hazard": entry["facts"]["hazard"],
                    "learned_visits": entry["facts"]["learned_visits"],
                    "season_note": entry["facts"]["season_note"],
                    "reason": _describe_gem_change(
                        category=entry["poi"]["category"],
                        old_rank=old_rank,
                        new_rank=new_rank,
                        hazard=entry["facts"]["hazard"],
                        demand=entry["facts"]["demand_index"],
                        hard_limit=cfg["hard_hazard_limit"],
                    ),
                })

        interest_metrics = _top_k_quality(
            [x["poi"] for x in baseline],
            prefs=prefs,
            signal_index=signal_index,
            month=month,
        )
        gem_metrics = _top_k_quality(
            [x["poi"] for x in gem_cold],
            prefs=prefs,
            signal_index=signal_index,
            month=month,
        )
        rho = _spearman_rho(base_ids, gem_ids)
        top10_overlap = len(set(base_ids[:10]) & set(gem_ids[:10]))

        scenario_reports.append({
            "scenario": scenario["name"],
            "month": month,
            "baseline_candidates": len(baseline),
            "gem_candidates": len(gem_cold),
            "excluded_by_hard_hazard": len(old_pos) - len(set(old_pos) & set(new_pos)),
            "rank_changes_count": len(changes),
            "top10_overlap_count": top10_overlap,
            "spearman_rho": rho,
            "mean_abs_rank_shift": round(sum(abs_shifts) / len(abs_shifts), 2) if abs_shifts else 0.0,
            "interest_only_metrics": interest_metrics,
            "gem_cold_start_metrics": gem_metrics,
            "sample_changes": sorted(changes, key=lambda c: -abs((c.get("shift") or 999)))[:10],
        })

        # Part 2: Reproducible simulated before-learning vs after-learning evaluation.
        sim_start = datetime(2026, month, 10, 9, 0)
        sim_now = datetime(2026, month, 20, 9, 0)
        sim_events = simulate(trips=SIMULATED_TRIPS, region="munnar", seed=SIMULATED_SEED, start=sim_start)
        sim_stats = aggregate_place_stats(sim_events, sim_now)
        learned_summary = summarize_place_stats(sim_stats, month=month)

        gem_after = rank_by_gem(prefs, pois, signal_store=signal_store, place_stats=sim_stats)
        after_ids = [item["poi"]["poi_id"] for item in gem_after]
        pos_before = {pid: idx + 1 for idx, pid in enumerate(gem_ids)}
        pos_after = {pid: idx + 1 for idx, pid in enumerate(after_ids)}
        before_by_id = {item["poi"]["poi_id"]: item for item in gem_cold}
        after_by_id = {item["poi"]["poi_id"]: item for item in gem_after}
        stats_by_key = {row["poi_key"]: row for row in sim_stats}

        learn_changes: list[dict[str, Any]] = []
        learn_shifts: list[int] = []
        for pid, r_before in pos_before.items():
            r_after = pos_after[pid]
            if r_before != r_after:
                learn_shifts.append(abs(r_before - r_after))
                raw_row = stats_by_key.get(pid) or {}
                l_info = learned_summary.get(pid) or {}
                item_after = after_by_id[pid]
                change_entry = {
                    "poi_id": pid,
                    "name": item_after["poi"]["name"],
                    "category": item_after["poi"]["category"],
                    "before_rank": r_before,
                    "after_rank": r_after,
                    "shift": r_before - r_after,
                    "before_gem_score": before_by_id[pid]["gem_score"],
                    "after_gem_score": item_after["gem_score"],
                    "parts_after": item_after["parts"],
                    "simulated_adds": round(float(raw_row.get("adds") or 0.0), 2),
                    "simulated_visits": round(float(raw_row.get("visits") or 0.0), 2),
                    "simulated_removes": round(float(raw_row.get("removes") or 0.0), 2),
                    "simulated_skips": round(float(raw_row.get("skips") or 0.0), 2),
                    "learned_popularity": l_info.get("learned"),
                    "n_trips": l_info.get("n_trips", 0),
                }
                change_entry["reason"] = _describe_learning_change(change_entry, r_before, r_after)
                learn_changes.append(change_entry)

        before_metrics = _top_k_quality(
            [x["poi"] for x in gem_cold],
            prefs=prefs,
            signal_index=signal_index,
            month=month,
            learned_summary=learned_summary,
        )
        after_metrics = _top_k_quality(
            [x["poi"] for x in gem_after],
            prefs=prefs,
            signal_index=signal_index,
            month=month,
            learned_summary=learned_summary,
        )
        learn_rho = _spearman_rho(gem_ids, after_ids)
        learn_overlap = len(set(gem_ids[:10]) & set(after_ids[:10]))

        learning_reports.append({
            "scenario": scenario["name"],
            "month": month,
            "simulated_only": True,
            "simulated_trips": SIMULATED_TRIPS,
            "simulated_events": len(sim_events),
            "simulated_place_stats_rows": len(sim_stats),
            "rank_changes_count": len(learn_changes),
            "top10_overlap_count": learn_overlap,
            "spearman_rho": learn_rho,
            "mean_abs_rank_shift": round(sum(learn_shifts) / len(learn_shifts), 2) if learn_shifts else 0.0,
            "before_learning_metrics": before_metrics,
            "after_learning_metrics": after_metrics,
            "sample_changes": sorted(learn_changes, key=lambda c: (-abs(c["shift"]), c["after_rank"]))[:10],
        })

    return {
        "dataset": {
            "total_munnar_pois": len(pois),
            "pois_with_google_rating": with_rating,
            "pois_with_season_hazard": with_season,
            "real_place_stats_entries": 0,
            "simulated_trips_per_scenario": SIMULATED_TRIPS,
            "unavailable_note": (
                "Live Google ratings (R) and real ORBiS user place_stats are unavailable locally (0 real rows). "
                "Part 1 uses cached seasonal demand S, fit F, and Open-Meteo rainfall hazard D. "
                "Part 2 uses deterministic simulated trips (scripts/simulate_trips.py + learning/aggregate.py, "
                "flagged simulated=True) to evaluate cold-start vs learned popularity P."
            ),
        },
        "metric_definitions": {
            "mean_fit": "Mean normalized user preference/interest/budget/weather match F (0-1) across Top 10.",
            "mean_hazard": "Mean monthly rainfall hazard D (0-1) across Top 10 (lower is safer).",
            "high_hazard_count": "Count of Top 10 places with monthly climate hazard >= 0.65.",
            "mean_demand_index": "Mean estimated seasonal demand index S (0-1) across Top 10.",
            "mean_learned_popularity": "Mean normalized simulated place_stats popularity score (0-1) across Top 10.",
            "spearman_rho": "Spearman rank correlation over POIs present in both compared rankings.",
            "top10_overlap_count": "How many POIs appear in both rankings' Top 10.",
            "mean_abs_rank_shift": "Average absolute rank shift among POIs whose position changed.",
        },
        "scenarios": scenario_reports,
        "learning_comparison": learning_reports,
    }


def build_results_learning_section(report: dict[str, Any]) -> dict[str, Any]:
    """Build a flat API_V2.md Section 7 `learning` object from computed evaluation metrics."""

    ds = report["dataset"]
    oct_sc = next(s for s in report["scenarios"] if s["month"] == 10)
    jul_sc = next(s for s in report["scenarios"] if s["month"] == 7)
    oct_lr = next(l for l in report["learning_comparison"] if l["month"] == 10)
    jul_lr = next(l for l in report["learning_comparison"] if l["month"] == 7)

    return {
        "dataset_pois": ds["total_munnar_pois"],
        "pois_with_google_rating": ds["pois_with_google_rating"],
        "pois_with_season_hazard": ds["pois_with_season_hazard"],
        "place_stats_entries": ds["real_place_stats_entries"],
        "october_rank_changes": oct_sc["rank_changes_count"],
        "october_top10_overlap": oct_sc["top10_overlap_count"],
        "october_spearman_rho": oct_sc["spearman_rho"],
        "october_interest_top10_mean_fit": oct_sc["interest_only_metrics"]["mean_fit"],
        "october_gem_top10_mean_fit": oct_sc["gem_cold_start_metrics"]["mean_fit"],
        "october_interest_top10_mean_hazard": oct_sc["interest_only_metrics"]["mean_hazard"],
        "october_gem_top10_mean_hazard": oct_sc["gem_cold_start_metrics"]["mean_hazard"],
        "july_hard_hazard_excluded": jul_sc["excluded_by_hard_hazard"],
        "july_rank_changes": jul_sc["rank_changes_count"],
        "july_top10_overlap": jul_sc["top10_overlap_count"],
        "july_spearman_rho": jul_sc["spearman_rho"],
        "july_interest_top10_mean_hazard": jul_sc["interest_only_metrics"]["mean_hazard"],
        "july_gem_top10_mean_hazard": jul_sc["gem_cold_start_metrics"]["mean_hazard"],
        "july_interest_top10_high_hazard_count": jul_sc["interest_only_metrics"]["high_hazard_count"],
        "july_gem_top10_high_hazard_count": jul_sc["gem_cold_start_metrics"]["high_hazard_count"],
        "simulated_trips": oct_lr["simulated_trips"],
        "simulated_events": oct_lr["simulated_events"],
        "simulated_place_stats_rows": oct_lr["simulated_place_stats_rows"],
        "october_before_after_rank_changes": oct_lr["rank_changes_count"],
        "october_before_after_top10_overlap": oct_lr["top10_overlap_count"],
        "october_before_after_spearman_rho": oct_lr["spearman_rho"],
        "october_before_top10_learned_pop": oct_lr["before_learning_metrics"]["mean_learned_popularity"],
        "october_after_top10_learned_pop": oct_lr["after_learning_metrics"]["mean_learned_popularity"],
        "july_before_after_rank_changes": jul_lr["rank_changes_count"],
        "july_before_after_spearman_rho": jul_lr["spearman_rho"],
        "july_before_top10_learned_pop": jul_lr["before_learning_metrics"]["mean_learned_popularity"],
        "july_after_top10_learned_pop": jul_lr["after_learning_metrics"]["mean_learned_popularity"],
        "learning_data_source": "simulated_trips_offline",
    }


def write_results_learning_section(report: dict[str, Any], path: Path = RESULTS_PATH) -> dict[str, Any]:
    existing = json.loads(path.read_text(encoding="utf-8"))
    learning_section = build_results_learning_section(report)
    existing["learning"] = learning_section
    path.write_text(json.dumps(existing, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return learning_section


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate M2/M4 Munnar ranking comparisons offline.")
    parser.add_argument(
        "--write-results",
        action="store_true",
        help="Write the flat `learning` evaluation section to evaluation/results.json.",
    )
    args = parser.parse_args(argv)
    report = run_evaluation()
    if args.write_results:
        write_results_learning_section(report)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
