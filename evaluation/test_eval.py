"""Offline tests for the Orbis evaluation harness and metrics."""

from __future__ import annotations

import ast
import json
from pathlib import Path

from evaluation import metrics
from evaluation.adapter import close_stop, make_plan, replan_without_stop
from evaluation.run_eval import run_trials, save

REPO_ROOT = Path(__file__).resolve().parents[1]
SAMPLE_PLAN_PATH = REPO_ROOT / "docs" / "examples" / "plan_response_munnar_3day.json"


def _sample_plan() -> dict:
    return json.loads(SAMPLE_PLAN_PATH.read_text(encoding="utf-8"))


def test_metrics_module_has_no_backend_imports():
    source = (REPO_ROOT / "evaluation" / "metrics.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert not alias.name.startswith("backend")
        elif isinstance(node, ast.ImportFrom) and node.module:
            assert not node.module.startswith("backend")


def test_metrics_on_recorded_munnar_sample():
    sample = _sample_plan()
    ids = metrics.visit_ids(sample)
    assert len(ids) == 16
    assert metrics.stop_count(sample) == 16
    assert metrics.travel_minutes(sample) == 283
    assert metrics.plan_value(sample) > 0.0
    assert metrics.stability(sample, sample) == 1.0


def test_metrics_stability_compare_and_summarize():
    before = {
        "feasible": True,
        "days": [
            {
                "day": 1,
                "visits": [
                    {"poi_id": "a", "recommendation_score": 8.0, "travel_minutes": 10},
                    {"poi_id": "b", "recommendation_score": 6.0, "travel_minutes": 15},
                    {"poi_id": "c", "recommendation_score": 7.0, "travel_minutes": 20},
                    {"poi_id": "d", "recommendation_score": 5.0, "travel_minutes": 12},
                ],
            }
        ],
    }
    after = {
        "feasible": True,
        "days": [
            {
                "day": 1,
                "visits": [
                    {"poi_id": "a", "recommendation_score": 8.0, "travel_minutes": 10},
                    {"poi_id": "c", "recommendation_score": 7.0, "travel_minutes": 18},
                    {"poi_id": "d", "recommendation_score": 5.0, "travel_minutes": 12},
                    {"poi_id": "e", "recommendation_score": 4.0, "travel_minutes": 8},
                ],
            }
        ],
    }

    assert metrics.stability(before, after) == 0.75
    cmp_row = metrics.compare(before, after)
    assert cmp_row["stops_before"] == 4
    assert cmp_row["stops_after"] == 4
    assert cmp_row["value_delta"] == -2.0
    assert cmp_row["travel_delta"] == -9
    assert cmp_row["feasible"] is True

    agg = metrics.summarize([cmp_row, {**cmp_row, "feasible": False}])
    assert agg["count"] == 2
    assert agg["stability"]["mean"] == 0.75
    assert agg["feasible"]["rate"] == 0.5
    assert agg["feasible"]["true_count"] == 1
    assert metrics.summarize([]) == {"count": 0}


def test_adapter_make_plan_and_close_stop_offline():
    baseline = make_plan(0)
    ids = metrics.visit_ids(baseline)
    assert len(ids) >= 2

    target = ids[0]
    repaired = close_stop(baseline, target)
    assert target not in metrics.visit_ids(repaired)
    assert repaired["feasible"] is True

    scratch = replan_without_stop(baseline, target)
    assert target not in metrics.visit_ids(scratch)
    assert scratch["feasible"] is True


def test_run_trials_is_deterministic_and_saves_reports(tmp_path):
    first = run_trials(n=2, seed=0, include_ablations=False)
    second = run_trials(n=2, seed=0, include_ablations=False)
    assert first == second
    assert len(first["trials"]) == 2

    json_path, md_path = save(first, out_dir=tmp_path)
    assert json_path.exists() and md_path.exists()
    loaded = json.loads(json_path.read_text(encoding="utf-8"))
    assert loaded == first
    assert "Headline Numbers" in md_path.read_text(encoding="utf-8")
