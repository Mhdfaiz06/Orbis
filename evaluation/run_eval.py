"""Offline closure-replanning evaluation runner and report generator."""

from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any

from .adapter import REPO_ROOT, close_stop, make_plan, replan_without_stop
from .metrics import compare, plan_value, stop_count, summarize, travel_minutes, visit_ids
from .tune_alns import tune_alns

EVAL_DIR = Path(__file__).resolve().parent
RECORDED_SAMPLE_PATH = REPO_ROOT / "docs" / "examples" / "plan_response_munnar_3day.json"


def ranking_ablation(alns_iterations: int = 30) -> dict[str, Any]:
    """Compare recorded live 3-day Munnar ranking against offline canned ranking."""
    recorded_raw = json.loads(RECORDED_SAMPLE_PATH.read_text(encoding="utf-8"))
    recorded_it = recorded_raw.get("itinerary", recorded_raw)
    recorded_metrics = {
        "label": "Recorded Live Ranking (docs/examples/plan_response_munnar_3day.json)",
        "recommender_mode": recorded_raw.get("recommender_mode", "live"),
        "candidate_pool": int(recorded_raw.get("candidates", 0)),
        "shortlisted": int(recorded_raw.get("shortlisted", 0)),
        "days": len(recorded_it.get("days", [])),
        "stops": stop_count(recorded_raw),
        "plan_value": round(plan_value(recorded_raw), 4),
        "travel_minutes": travel_minutes(recorded_raw),
        "feasible": bool(recorded_it.get("feasible", True)),
    }

    offline_plan = make_plan(
        0,
        alns_iterations=alns_iterations,
        preferences_override={
            "destination": "Munnar",
            "start_date": "2026-11-03",
            "number_of_days": 3,
            "budget": 5000,
            "interests": ["nature", "tea", "photography"],
            "preferred_categories": ["nature", "viewpoint", "museum"],
            "must_visit": [],
            "weather_condition": "clear",
        },
    )
    offline_metrics = {
        "label": "Offline Canned Ranking (recommender/data/pois.json)",
        "recommender_mode": "canned",
        "candidate_pool": 14,
        "shortlisted": 14,
        "days": len(offline_plan.get("days", [])),
        "stops": stop_count(offline_plan),
        "plan_value": round(plan_value(offline_plan), 4),
        "travel_minutes": travel_minutes(offline_plan),
        "feasible": bool(offline_plan.get("feasible", True)),
    }

    return {
        "recorded": recorded_metrics,
        "offline": offline_metrics,
        "note": (
            "The recorded live fixture was generated against the untracked 190-POI OSM/Wikidata "
            "Munnar export with cached OSRM road times, whereas the offline harness uses the tracked "
            "14-POI recommender/data/pois.json pool (with data/overrides/munnar.json) and Haversine x1.4 "
            "travel times; POI IDs and candidate pools therefore differ."
        ),
    }


def run_trials(
    n: int = 30,
    seed: int = 0,
    *,
    alns_iterations: int = 30,
    include_ablations: bool = True,
) -> dict[str, Any]:
    """Run `n` deterministic stop-closure trials comparing repair vs replan-from-scratch."""
    rng = random.Random(seed)
    trials: list[dict[str, Any]] = []

    for i in range(n):
        before = make_plan(i, alns_iterations=alns_iterations)
        ids = visit_ids(before)
        if not ids:
            raise RuntimeError(f"Baseline plan for trial {i} produced zero visits.")

        closed_poi = rng.choice(ids)
        repaired = close_stop(before, closed_poi)
        scratch = replan_without_stop(before, closed_poi)

        rep_cmp = compare(before, repaired)
        scr_cmp = compare(before, scratch)
        trials.append(
            {
                "trial": i,
                "closed_poi_id": closed_poi,
                "repair": rep_cmp,
                "scratch": scr_cmp,
                "repair_vs_scratch": {
                    "value_diff": round(rep_cmp["value_after"] - scr_cmp["value_after"], 4),
                    "stability_diff": round(rep_cmp["stability"] - scr_cmp["stability"], 6),
                    "travel_diff": rep_cmp["travel_after"] - scr_cmp["travel_after"],
                    "stops_diff": rep_cmp["stops_after"] - scr_cmp["stops_after"],
                },
            }
        )

    summary = {
        "repair": summarize([t["repair"] for t in trials]),
        "scratch": summarize([t["scratch"] for t in trials]),
        "repair_vs_scratch": summarize([t["repair_vs_scratch"] for t in trials]),
    }

    alns_tuning: dict[str, Any] = {}
    ranking: dict[str, Any] = {}
    if include_ablations:
        alns_tuning = tune_alns(n_trials=min(5, max(1, n)), seed=seed)
        ranking = ranking_ablation(alns_iterations=alns_iterations)

    rep_sum = summary["repair"]
    scr_sum = summary["scratch"]
    headlines = {
        "repair_stability_pct": round(rep_sum["stability"]["mean"] * 100.0, 1) if trials else 0.0,
        "scratch_stability_pct": round(scr_sum["stability"]["mean"] * 100.0, 1) if trials else 0.0,
        "repair_value_retained_pct": round(rep_sum["value_retained"]["mean"] * 100.0, 1) if trials else 0.0,
        "repair_feasible_pct": round(rep_sum["feasible"]["rate"] * 100.0, 1) if trials else 0.0,
    }

    return {
        "seed": seed,
        "n_trials": n,
        "alns_iterations": alns_iterations,
        "poi_source": (
            "data/munnar_pois.json"
            if (REPO_ROOT / "data" / "munnar_pois.json").exists()
            else "recommender/data/pois.json"
        ),
        "routing_mode": "haversine",
        "recommender_mode": "canned",
        "weather_mode": "mock",
        "headlines": headlines,
        "summary": summary,
        "alns_tuning": alns_tuning,
        "ranking_ablation": ranking,
        "trials": trials,
    }


def format_markdown(results: dict[str, Any]) -> str:
    """Render evaluation results as a readable Markdown report."""
    n = results["n_trials"]
    seed = results["seed"]
    rep = results["summary"]["repair"]
    scr = results["summary"]["scratch"]
    diff = results["summary"]["repair_vs_scratch"]
    hl = results["headlines"]

    val_diff_mean = diff["value_diff"]["mean"]
    stab_diff_mean = diff["stability_diff"]["mean"]
    trav_diff_mean = diff["travel_diff"]["mean"]

    if val_diff_mean < 0:
        value_sentence = (
            f"Repair loses on total plan value by {-val_diff_mean:.2f} points on average compared to "
            f"replanning from scratch (mean {rep['value_after']['mean']:.2f} vs "
            f"{scr['value_after']['mean']:.2f}), because repair locks the pre-disruption prefix and "
            "other days while from-scratch replanning can reshuffle the entire multi-day itinerary."
        )
    elif val_diff_mean > 0:
        value_sentence = (
            f"Repair outperforms replanning from scratch on total plan value by +{val_diff_mean:.2f} "
            f"points on average (mean {rep['value_after']['mean']:.2f} vs {scr['value_after']['mean']:.2f})."
        )
    else:
        value_sentence = (
            f"Repair and replanning from scratch tie on mean plan value ({rep['value_after']['mean']:.2f})."
        )

    lines: list[str] = [
        "# Orbis Evaluation Report",
        "",
        f"Offline stop-closure evaluation over **{n} trials** (`seed={seed}`, "
        f"`ALNS_ITERATIONS={results['alns_iterations']}`, `RECOMMENDER_MODE={results['recommender_mode']}`, "
        f"`WEATHER_MODE={results['weather_mode']}`, `ROUTING_MODE={results['routing_mode']}`, "
        f"POIs from `{results['poi_source']}`). All {n} trials completed and are included without filtering.",
        "",
        "## Headline Numbers (Poster)",
        "",
        f"- **Repair stop stability**: **{hl['repair_stability_pct']:.1f}%** of original stops preserved "
        f"(vs **{hl['scratch_stability_pct']:.1f}%** when replanning from scratch).",
        f"- **Plan value retained after closure**: **{hl['repair_value_retained_pct']:.1f}%** of baseline "
        f"recommendation value kept by repair.",
        f"- **Repaired plan feasibility**: **{hl['repair_feasible_pct']:.1f}%** feasible across all {n} closure trials.",
        "",
        "## Closure Replanning: Repair vs Replan-from-Scratch",
        "",
        "| Strategy | Stability (mean) | Stability (median) | Value Retained | Value After (mean) | Travel Min (mean) | Stops After (mean) | Feasible |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
        (
            f"| Local Repair (`/api/replan`) | {rep['stability']['mean'] * 100:.1f}% | "
            f"{rep['stability']['median'] * 100:.1f}% | "
            f"{rep['value_retained']['mean'] * 100:.1f}% | "
            f"{rep['value_after']['mean']:.2f} | "
            f"{rep['travel_after']['mean']:.1f} | "
            f"{rep['stops_after']['mean']:.2f} | "
            f"{rep['feasible']['rate'] * 100:.1f}% |"
        ),
        (
            f"| Replan from Scratch (`/api/plan`) | {scr['stability']['mean'] * 100:.1f}% | "
            f"{scr['stability']['median'] * 100:.1f}% | "
            f"{scr['value_retained']['mean'] * 100:.1f}% | "
            f"{scr['value_after']['mean']:.2f} | "
            f"{scr['travel_after']['mean']:.1f} | "
            f"{scr['stops_after']['mean']:.2f} | "
            f"{scr['feasible']['rate'] * 100:.1f}% |"
        ),
        "",
        "### Plain-English Interpretation",
        "",
        f"- {value_sentence}",
        (
            f"- On itinerary stability, repair retains **{stab_diff_mean * 100:+.1f} percentage points** "
            f"more of the traveller's original stops than replanning from scratch "
            f"({rep['stability']['mean'] * 100:.1f}% vs {scr['stability']['mean'] * 100:.1f}%), avoiding "
            "unnecessary churn across unaffected days."
        ),
        (
            f"- Repaired routes average **{rep['travel_after']['mean']:.1f} min** of travel "
            f"({trav_diff_mean:+.1f} min vs from-scratch) with **{rep['stops_after']['mean']:.2f}** stops "
            f"per trip and **{rep['feasible']['rate'] * 100:.1f}%** constraint feasibility."
        ),
        "",
    ]

    alns = results.get("alns_tuning") or {}
    if alns.get("rows"):
        lines.extend([
            f"## ALNS Iteration Tuning ({alns['n_trials']} trials, seed={alns['seed']})",
            "",
            "| `ALNS_ITERATIONS` | Mean Value | Mean Score | Mean Travel (min) | Mean Stops | Feasible Rate |",
            "|---:|---:|---:|---:|---:|---:|",
        ])
        for row in alns["rows"]:
            lines.append(
                f"| {row['iterations']} | {row['mean_value']:.2f} | {row['mean_score']:.2f} | "
                f"{row['mean_travel_minutes']:.1f} | {row['mean_stops']:.2f} | "
                f"{row['feasible_rate'] * 100:.1f}% |"
            )
        lines.extend([
            "",
            f"**Chosen `ALNS_ITERATIONS`: `{alns['chosen_alns_iterations']}`** — {alns['rationale']}",
            "",
        ])

    ranking = results.get("ranking_ablation") or {}
    if ranking.get("recorded") and ranking.get("offline"):
        rec = ranking["recorded"]
        off = ranking["offline"]
        lines.extend([
            "## Offline vs Recorded Ranking Ablation (3-day Munnar)",
            "",
            "| Mode | Candidate Pool | Days | Stops | Plan Value | Travel (min) | Feasible |",
            "|---|---:|---:|---:|---:|---:|---:|",
            (
                f"| {rec['label']} | {rec['candidate_pool']} | {rec['days']} | {rec['stops']} | "
                f"{rec['plan_value']:.2f} | {rec['travel_minutes']} | {rec['feasible']} |"
            ),
            (
                f"| {off['label']} | {off['candidate_pool']} | {off['days']} | {off['stops']} | "
                f"{off['plan_value']:.2f} | {off['travel_minutes']} | {off['feasible']} |"
            ),
            "",
            f"> Note: {ranking['note']}",
            "",
        ])

    lines.extend([
        "## Limits",
        "",
        "These results cover Munnar only, evaluate simulated full-day stop closures rather than live user "
        "disruptions, and rely on offline `canned` ranking over the tracked 14-POI pool with Haversine "
        "x1.4 travel estimates rather than live Gemini calls or live OSRM road queries.",
        "",
    ])

    return "\n".join(lines)


def save(results: dict[str, Any], out_dir: Path | str | None = None) -> tuple[Path, Path]:
    """Write `results.json` and `results.md` to `out_dir` (defaults to `evaluation/`)."""
    target = Path(out_dir) if out_dir is not None else EVAL_DIR
    target.mkdir(parents=True, exist_ok=True)
    json_path = target / "results.json"
    md_path = target / "results.md"

    json_path.write_text(json.dumps(results, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    md_path.write_text(format_markdown(results), encoding="utf-8")
    return json_path, md_path
