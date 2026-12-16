"""Focused unit and integration tests for M2 (Gem Score, LLM facts, validator, offline fallback)."""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from backend.app.signals import JsonSignalStore
from recommender import recommendation as live
from recommender.canned import canned_recommendations
from recommender.gem import (
    DEFAULT_WEIGHTS,
    PRIOR_COUNT,
    bayes_rating,
    gem_score,
    load_gem_config,
    popularity,
    rank_by_gem,
)
from recommender.prompt import build_recommendation_prompt, format_candidate_facts
from recommender.scoring import calculate_gem_score
from recommender.service import select
from recommender.shortlist import build_shortlist
from recommender.validator import sanitize_explanation_claims, validate_recommendations


def _poi(poi_id: str, name: str, category: str = "nature", **extra):
    row = {
        "poi_id": poi_id,
        "name": name,
        "category": category,
        "description": f"{name} scenic spot",
        "latitude": 10.0889,
        "longitude": 77.0595,
        "visit_duration_minutes": 60,
        "entry_cost": 0,
        "indoor": category in {"museum", "shopping", "religious"},
        "outdoor": category not in {"museum", "shopping", "religious"},
    }
    row.update(extra)
    return row


def _prefs(**overrides):
    base = {
        "destination": "Munnar",
        "start_date": "2026-12-15",
        "number_of_days": 2,
        "budget": 5000,
        "currency": "INR",
        "daily_start_time": "09:00",
        "daily_end_time": "18:00",
        "travel_mode": "driving",
        "interests": ["nature", "tea"],
        "preferred_categories": ["nature", "museum"],
        "must_visit": [],
        "group_size": 2,
        "accessibility_required": False,
        "weather_condition": "clear",
    }
    base.update(overrides)
    return base


def test_1_bayes_rating_formula_and_validation():
    assert PRIOR_COUNT == 50
    expected = ((100 / 150) * 4.5 + (50 / 150) * 4.0) / 5.0
    assert bayes_rating(4.5, 100, 4.0) == pytest.approx(expected, abs=1e-6)
    assert bayes_rating(None, 100, 4.0) is None
    assert bayes_rating(4.5, None, 4.0) is None
    assert bayes_rating(4.5, 0, 4.0) is None

    with pytest.raises(ValueError):
        bayes_rating(5.5, 10, 4.0)
    with pytest.raises(ValueError):
        bayes_rating(4.5, -1, 4.0)


def test_2_four_eight_with_3_reviews_ranks_below_four_five_with_5000():
    low_n = bayes_rating(4.8, 3, 4.0)
    high_n = bayes_rating(4.5, 5000, 4.0)
    assert low_n is not None and high_n is not None
    assert low_n < high_n

    # Verify ranking order end-to-end as well.
    p_low = _poi("p_low", "Tiny Gem", rating=4.8, rating_count=3)
    p_high = _poi("p_high", "Proven Classic", rating=4.5, rating_count=5000)
    ranked = rank_by_gem(_prefs(), [p_low, p_high])
    assert [r["poi"]["poi_id"] for r in ranked] == ["p_high", "p_low"]


def test_3_missing_rating_and_review_count_do_not_crash():
    res = calculate_gem_score(_prefs(), _poi("p1", "Unrated Spot"))
    assert res["parts"]["r"] is None
    assert res["parts"]["p"] is None
    assert res["parts"]["f"] is not None
    assert 0.0 < res["gem_score"] <= 1.0


def test_4_missing_components_are_skipped_and_weights_renormalized():
    # Only f=0.8 and s=0.4 present -> positive = (0.35*0.8 + 0.15*0.4) / (0.35 + 0.15) = 0.68
    score = gem_score({"r": None, "p": None, "s": 0.4, "f": 0.8, "d": None})
    expected = (0.35 * 0.8 + 0.15 * 0.4) / (0.35 + 0.15)
    assert score == pytest.approx(expected, abs=1e-6)


def test_5_popularity_uses_log_scale_prior():
    assert popularity(None, learned=None) is None
    assert popularity(0, learned=None) == 0.0
    assert popularity(999, learned=None) == pytest.approx(math.log10(1000) / 5.0, abs=1e-6)
    assert popularity(1_000_000, learned=None) == 1.0


def test_6_learned_popularity_blending():
    prior = math.log10(100 + 1) / 5.0
    w = 20 / (20 + 20)
    expected = (1 - w) * prior + w * 0.9
    assert popularity(100, learned=0.9, n_trips=20, k=20) == pytest.approx(expected, abs=1e-6)

    # Via place_stats rows in rank_by_gem
    p1 = _poi("p1", "Hill One", rating=4.2, rating_count=50)
    p2 = _poi("p2", "Hill Two", rating=4.2, rating_count=50)
    stats = [
        {"poi_key": "p2", "month": "2026-12-01", "adds": 10.0, "visits": 20.0, "removes": 0.0, "skips": 0.0},
    ]
    ranked = rank_by_gem(_prefs(), [p1, p2], place_stats=stats)
    assert ranked[0]["poi"]["poi_id"] == "p2"
    assert ranked[0]["facts"]["learned_visits"] == 20.0


def test_7_missing_place_stats_handled_safely():
    p1 = _poi("p1", "Hill One", rating=4.4, rating_count=200)
    for bad_stats in (None, [], {}, [{"bad": "row"}]):
        ranked = rank_by_gem(_prefs(), [p1], place_stats=bad_stats)
        assert len(ranked) == 1
        assert ranked[0]["facts"]["learned_visits"] is None


def test_8_hazard_increases_gem_score_penalty():
    low_d = gem_score({"r": 0.8, "p": 0.5, "s": 0.8, "f": 0.8, "d": 0.1}, weights=DEFAULT_WEIGHTS)
    mid_d = gem_score({"r": 0.8, "p": 0.5, "s": 0.8, "f": 0.8, "d": 0.6}, weights=DEFAULT_WEIGHTS)
    assert mid_d < low_d
    assert low_d - mid_d == pytest.approx(0.30 * 0.5, abs=1e-6)


def test_9_place_above_hard_hazard_threshold_is_excluded(tmp_path):
    store = JsonSignalStore(tmp_path / "snap.json")
    store.upsert({
        "poi_key": "p_safe",
        "source": "google",
        "rating": 4.5,
        "rating_count": 500,
        "season": [{"month": 12, "hazard": 0.2, "hazard_level": "low", "demand_index": 0.9, "source": "web"}],
    })
    store.upsert({
        "poi_key": "p_danger",
        "source": "google",
        "rating": 4.9,
        "rating_count": 5000,
        "season": [{"month": 12, "hazard": 0.9, "hazard_level": "high", "demand_index": 0.9, "source": "web"}],
    })
    pois = [_poi("p_safe", "Safe Park"), _poi("p_danger", "Flooded Gorge")]

    shortlisted = build_shortlist(_prefs(), pois, signal_store=store)
    kept_ids = {p["poi_id"] for p in shortlisted.pois}
    assert "p_safe" in kept_ids
    assert "p_danger" not in kept_ids
    assert shortlisted.stats["dropped"]["hazard"] == 1

    canned = canned_recommendations(_prefs(), pois, signal_store=store)
    assert [r["poi_id"] for r in canned["recommended_places"]] == ["p_safe"]


def test_10_configurable_weights_change_score_without_code_edit(tmp_path, monkeypatch):
    cfg_path = tmp_path / "weights.json"
    cfg_path.write_text(
        json.dumps({
            "weights": {"r": 0.80, "p": 0.05, "s": 0.05, "f": 0.10, "d": 0.30},
            "prior_count": 50,
            "popularity_blend_k": 20,
            "hard_hazard_limit": 0.85,
            "default_category_mean": 4.0,
        }),
        encoding="utf-8",
    )
    parts = {"r": 0.9, "p": 0.5, "s": 0.5, "f": 0.2, "d": 0.1}
    default_score = gem_score(parts)
    monkeypatch.setenv("GEM_WEIGHTS_FILE", str(cfg_path))
    custom_score = gem_score(parts)
    assert custom_score != default_score
    assert load_gem_config()["weights"]["r"] == 0.80


def test_11_candidate_facts_passed_correctly_to_llm_prompt(tmp_path):
    store = JsonSignalStore(tmp_path / "snap.json")
    store.upsert({
        "poi_key": "p_tea",
        "source": "google",
        "rating": 4.6,
        "rating_count": 12400,
        "price_level": 1,
        "season_note": "Cool dry Dec-Feb",
        "season": [{"month": 12, "hazard": 0.12, "hazard_level": "low", "demand_index": 0.95, "source": "web"}],
    })
    pois = [_poi("p_tea", "KDHP Tea Museum", "museum")]
    facts = format_candidate_facts(
        pois[0],
        {
            "id": "p_tea",
            "rating": 4.6,
            "rating_count": 12400,
            "season_note": "Cool dry Dec-Feb",
            "hazard": 0.12,
            "trend": "popular_on_orbis",
            "learned_visits": 18,
        },
    )
    for key in ("id", "name", "category", "rating", "rating_count", "season_note", "hazard", "trend", "learned_visits"):
        assert key in facts
    prompt = build_recommendation_prompt(_prefs(), pois, candidate_facts={"p_tea": facts})
    assert '"rating":4.6' in prompt
    assert '"rating_count":12400' in prompt
    assert '"season_note":"Cool dry Dec-Feb"' in prompt
    assert '"hazard":0.12' in prompt
    assert '"trend":"popular_on_orbis"' in prompt
    assert '"learned_visits":18' in prompt


def test_12_invented_poi_id_is_rejected():
    pois = [_poi("p1", "Tea Museum", "museum")]
    bad = {
        "recommended_places": [{
            "poi_id": "invented_999",
            "name": "Fake Peak",
            "score_breakdown": {
                "interest_match": 3, "category_match": 2, "must_visit": 0,
                "poi_relevance": 1, "budget_match": 1, "weather_suitability": 1,
            },
            "recommendation_score": 8,
            "reason": "Made up",
            "mandatory": False,
        }]
    }
    with pytest.raises(ValueError, match="Invalid POI detected: invented_999"):
        validate_recommendations(bad, pois, _prefs())


def test_13_and_14_mismatched_numeric_claim_stripped_while_valid_poi_survives():
    pois = [_poi("p1", "Tea Museum", "museum", entry_cost=75)]
    facts = {"p1": {"rating": 4.5, "rating_count": 3100, "learned_visits": 12, "entry_cost": 75}}
    llm_out = {
        "recommended_places": [{
            "poi_id": "p1",
            "name": "Tea Museum",
            "score_breakdown": {
                "interest_match": 3, "category_match": 2, "must_visit": 0,
                "poi_relevance": 1, "budget_match": 1, "weather_suitability": 0,
            },
            "recommendation_score": 7,
            "reason": "Rated 4.9 from 99,000 reviews; great indoor tea history exhibit.",
            "mandatory": False,
        }]
    }
    validated = validate_recommendations(llm_out, pois, _prefs(), candidate_facts=facts)
    assert len(validated.recommended_places) == 1
    reason = validated.recommended_places[0].reason
    assert "4.9" not in reason
    assert "99,000" not in reason
    assert "great indoor tea history exhibit" in reason

    # If the entire reason is false numbers, place survives with safe non-numeric fallback.
    stripped = sanitize_explanation_claims("4.9 stars on Google from 50000 reviews", pois[0], {"rating": None, "rating_count": None})
    assert "4.9" not in stripped
    assert "50000" not in stripped


def test_rating_before_word_rating_and_non_claim_numbers():
    poi = _poi("p1", "Top Station", "viewpoint", entry_cost=75)
    valid_facts = {"rating": 4.8, "rating_count": 300, "entry_cost": 75}

    # Valid "4.8 rating" alongside unrelated elevation/distance/price numbers stays intact.
    ok_reason = "4.8 rating, located 1,600 m above sea level and 32 km from town, entry Rs 75."
    kept = sanitize_explanation_claims(ok_reason, poi, valid_facts)
    assert "4.8 rating" in kept
    assert "1,600 m" in kept
    assert "32 km" in kept
    assert "Rs 75" in kept

    # Incorrect "4.8 rating" is stripped without losing valid elevation context.
    bad_reason = "4.8 rating; scenic peak at 1,600 m elevation."
    cleaned = sanitize_explanation_claims(bad_reason, poi, {"rating": 4.1, "rating_count": 300})
    assert "4.8" not in cleaned
    assert "1,600 m elevation" in cleaned

    # "4.8 rating" when rating is unavailable (None) is stripped too.
    no_rating = sanitize_explanation_claims("4.8 rating", poi, {"rating": None, "rating_count": None})
    assert "4.8" not in no_rating


def test_15_and_16_no_llm_key_offline_fallback_and_zero_network_calls(tmp_path, monkeypatch):
    import httpx
    import openai

    def fail_net(*args, **kwargs):
        raise AssertionError("No external network call allowed during offline ranking")

    monkeypatch.setattr(httpx, "get", fail_net)
    monkeypatch.setattr(httpx, "post", fail_net)
    monkeypatch.setattr(openai, "OpenAI", fail_net)
    monkeypatch.setattr(live, "_client", None)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    store = JsonSignalStore(tmp_path / "snap.json")
    store.upsert({
        "poi_key": "p_tea",
        "source": "google",
        "rating": 4.6,
        "rating_count": 4000,
        "season_note": "Ideal in Dec-Feb",
        "season": [{"month": 12, "hazard": 0.1, "hazard_level": "low", "demand_index": 0.95, "source": "web"}],
    })
    pois = [
        _poi("p_tea", "KDHP Tea Museum", "museum"),
        _poi("p_garden", "Tea Garden Walk", "nature"),
    ]
    sel = select(_prefs(), pois, mode="live", fallback="canned", signal_store=store)
    assert sel.mode == "canned_fallback"
    assert sel.response.recommended_places
    tea = next(r for r in sel.response.recommended_places if r.poi_id == "p_tea")
    assert "4.6 from 4,000 reviews" in tea.reason


def test_evaluate_m2_gem_metrics_and_simulated_learning():
    from scripts.evaluate_m2_gem import build_results_learning_section, run_evaluation

    report = run_evaluation()
    import json
    from pathlib import Path

    committed = json.loads((Path(__file__).resolve().parents[2] / "data" / "munnar_pois.json").read_text(encoding="utf-8"))
    assert report["dataset"]["total_munnar_pois"] == len(committed)  # the committed data, not a local copy
    assert report["dataset"]["real_place_stats_entries"] == 0
    assert len(report["scenarios"]) == 2
    for sc in report["scenarios"]:
        assert sc["interest_only_metrics"]["top_k"] == 10
        assert sc["gem_cold_start_metrics"]["top_k"] == 10
        assert sc["spearman_rho"] is not None
        assert len(sc["sample_changes"]) >= 3
        assert all(c.get("reason") for c in sc["sample_changes"])

    assert len(report["learning_comparison"]) == 2
    for lc in report["learning_comparison"]:
        assert lc["simulated_only"] is True
        assert lc["simulated_events"] > 0
        assert lc["simulated_place_stats_rows"] > 0
        assert len(lc["sample_changes"]) >= 3
        assert lc["spearman_rho"] is not None

    flat_learning = build_results_learning_section(report)
    # flat (no nested objects); a mean is None when no place in that top 10 has the data (a July top 10 can be all
    # places without climate signals: see docs/webapp/PHASE_I_REPORT.md)
    assert all(v is None or isinstance(v, (int, float, str)) for v in flat_learning.values())
    assert flat_learning["place_stats_entries"] == 0
    assert flat_learning["learning_data_source"] == "simulated_trips_offline"


def test_popularity_missing_google_count_and_learned_regression():
    # 1. Missing Google review count AND missing learned activity -> None (skipped in gem_score).
    assert popularity(None, learned=None) is None
    assert calculate_gem_score(_prefs(), _poi("p_missing", "Missing Data Spot"))["parts"]["p"] is None

    # 2. Missing Google review count WITH available learned activity -> not shrunk toward 0.0 prior.
    assert popularity(None, learned=0.8, n_trips=5, k=20) == pytest.approx(0.8, abs=1e-6)
    assert popularity(None, learned=0.8, n_trips=20, k=20) == pytest.approx(0.8, abs=1e-6)

    # 3. Visited vs unvisited POIs without Google counts: visited place does not suffer a zero-prior penalty.
    p_unvisited = _poi("p_unvisited", "Unvisited Valley", "nature")
    p_visited = _poi("p_visited", "Visited Valley", "nature")
    stats = [
        {"poi_key": "p_visited", "month": "2026-12-01", "adds": 3.0, "visits": 5.0, "removes": 0.0, "skips": 0.0},
    ]
    ranked = rank_by_gem(_prefs(), [p_unvisited, p_visited], place_stats=stats)
    assert [r["poi"]["poi_id"] for r in ranked] == ["p_visited", "p_unvisited"]
    assert ranked[0]["parts"]["p"] == pytest.approx(1.0, abs=1e-6)
    assert ranked[1]["parts"]["p"] is None
    assert ranked[0]["gem_score"] > ranked[1]["gem_score"]

    # 4. No unintended score reduction solely because Google count is missing when learned >= non-popularity average.
    res_cold = calculate_gem_score(_prefs(), _poi("p_base", "Tea Trail", "nature"), place_stats=None)
    res_warm = calculate_gem_score(
        _prefs(),
        _poi("p_base", "Tea Trail", "nature"),
        place_stats=[{"poi_key": "p_base", "month": "2026-12-01", "adds": 2.0, "visits": 4.0, "removes": 0.0, "skips": 0.0}],
    )
    assert res_warm["gem_score"] >= res_cold["gem_score"]

    # 5. Existing blend formula preserved when both Google count and learned popularity exist (including count=0).
    prior_100 = math.log10(100 + 1) / 5.0
    w = 20 / (20 + 20)
    assert popularity(100, learned=0.9, n_trips=20, k=20) == pytest.approx((1 - w) * prior_100 + w * 0.9, abs=1e-6)
    assert popularity(0, learned=0.8, n_trips=20, k=20) == pytest.approx(0.4, abs=1e-6)


def test_mocked_live_select_injects_signals_and_validates_claims(tmp_path, monkeypatch):
    from types import SimpleNamespace

    store = JsonSignalStore(tmp_path / "snap.json")
    store.upsert({
        "poi_key": "p_tea",
        "source": "google",
        "rating": 4.6,
        "rating_count": 12400,
        "season_note": "Clear Dec conditions",
        "season": [{"month": 12, "hazard": 0.12, "hazard_level": "low", "demand_index": 0.95, "source": "web"}],
    })
    store.upsert({
        "poi_key": "p_hazard",
        "source": "google",
        "rating": 4.9,
        "rating_count": 5000,
        "season": [{"month": 12, "hazard": 0.92, "hazard_level": "high", "demand_index": 0.5, "source": "web"}],
    })
    pois = [
        _poi("p_tea", "KDHP Tea Museum", "museum", description="Tea museum exhibit"),
        _poi("p_hazard", "Blocked Cliff", "viewpoint", description="Nature cliff overlook"),
    ]
    stats = [{"poi_key": "p_tea", "month": "2026-12-01", "adds": 6.0, "visits": 14.0, "removes": 0.0, "skips": 0.0}]

    captured_prompts: list[str] = []
    llm_payload = json.dumps({
        "recommended_places": [{
            "poi_id": "p_tea",
            "name": "KDHP Tea Museum",
            "score_breakdown": {"interest_match": 3, "category_match": 2, "must_visit": 0, "poi_relevance": 1},
            "reason": "4.6 from 12,400 reviews; 4.9 rating.",
            "mandatory": False,
        }]
    })

    class _FakeCompletions:
        @staticmethod
        def create(**kwargs):
            captured_prompts.append(kwargs["messages"][1]["content"])
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=llm_payload))],
                usage=SimpleNamespace(prompt_tokens=100, completion_tokens=50),
            )

    monkeypatch.setattr(live, "_client", SimpleNamespace(chat=SimpleNamespace(completions=_FakeCompletions())))
    monkeypatch.setenv("RECOMMENDER_CACHE", "0")

    sel = select(_prefs(), pois, mode="live", signal_store=store, place_stats=stats)
    assert sel.mode == "live"
    assert len(captured_prompts) == 1
    assert '"rating":4.6' in captured_prompts[0]
    assert '"learned_visits":14.0' in captured_prompts[0]
    assert "p_hazard" not in captured_prompts[0]  # excluded before LLM call

    assert [r.poi_id for r in sel.response.recommended_places] == ["p_tea"]
    reason = sel.response.recommended_places[0].reason
    assert "4.6 from 12,400 reviews" in reason
    assert "4.9 rating" not in reason


def test_a_place_without_hazard_data_is_ranked_with_the_region_month_median_not_zero():
    from recommender.gem import month_baseline_hazard, score_candidate_gem

    index = {k: {"season": [{"month": 7, "hazard": h}]} for k, h in (("a", 0.2), ("b", 0.3), ("c", 0.9))}
    assert month_baseline_hazard(index, 7) == 0.3
    assert month_baseline_hazard(index, 1) is None and month_baseline_hazard({}, 7) is None

    poi = {"poi_id": "x", "name": "No data", "category": "nature"}
    blind = score_candidate_gem(poi, fit_score=0.8, month=7)
    fair = score_candidate_gem(poi, fit_score=0.8, month=7, baseline_hazard=0.3)
    assert fair["gem_score"] < blind["gem_score"] and fair["d_source"] == "region_month_median"
    assert fair["facts"]["hazard"] is None  # still shown as unknown
    assert not score_candidate_gem(poi, fit_score=0.8, month=7, baseline_hazard=0.95)["hard_hazard_blocked"]
