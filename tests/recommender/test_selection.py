import json
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from recommender import recommendation as live
from recommender.models import Recommendation, RecommendResponse, ScoreBreakdown
from recommender.service import RecommenderUnavailable, select, top_results

from .test_shortlist import dataset, prefs


class Recorder:
    """stage_hook that records (name, input, output, meta) like the backend span."""

    def __init__(self):
        self.spans = []

    @contextmanager
    def __call__(self, name, input=None):
        handle = SimpleNamespace(output=None, meta={})
        record = {"stage": name, "input": input, "status": "ok"}
        self.spans.append(record)

        try:
            yield handle
        except Exception:
            record["status"] = "error"
            raise
        finally:
            record["output"], record["meta"] = handle.output, handle.meta

    def stages(self):
        return [s["stage"] for s in self.spans]


def valid_reply(pois, count=3):
    return {
        "recommended_places": [
            {
                "poi_id": p["poi_id"],
                "name": p["name"],
                "score_breakdown": {"interest_match": 2, "category_match": 2, "must_visit": 0, "poi_relevance": 1},
                "reason": "matches nature",
                "mandatory": False,
            }
            for p in pois[:count]
        ]
    }


INVENTED = {
    "recommended_places": [
        {
            "poi_id": "munnar_999",
            "name": "Invented Paradise Falls",
            "score_breakdown": {"interest_match": 3, "category_match": 2, "must_visit": 0, "poi_relevance": 1},
            "reason": "made up",
            "mandatory": False,
        }
    ]
}


def fake_llm(monkeypatch, replies):
    """Install call_llm returning the given replies in order; returns the captured prompts."""
    prompts = []
    queue = list(replies)

    def call(prompt, stats=None):
        prompts.append(prompt)

        if stats is not None:
            stats.update(prompt_chars=len(prompt), prompt_tokens=100, completion_tokens=10)

        return json.dumps(queue.pop(0))

    monkeypatch.setattr(live, "call_llm", call)
    return prompts


def test_live_sends_only_shortlisted_contract_fields(monkeypatch):
    rows = [dict(p, subcategory="church", opening_windows=[["09:00", "18:00"]]) for p in dataset()]
    hook = Recorder()
    prompts = fake_llm(monkeypatch, [valid_reply(rows)])

    selection = select(prefs(), rows, "live", fallback="none", stage_hook=hook)

    assert selection.mode == "live" and selection.attempts == 1
    prompt = prompts[0]
    shortlisted = {p["poi_id"] for p in selection.shortlist.pois}
    dropped = {p["poi_id"] for p in rows} - shortlisted
    assert dropped, "the shortlist should drop something"
    assert not any(f'"poi_id":"{i}"' in prompt for i in dropped)
    assert all(f'"poi_id":"{i}"' in prompt for i in shortlisted)
    # Only contract fields reach the LLM.
    assert "subcategory" not in prompt and "opening_windows" not in prompt
    # The preferences the LLM must respect are in the prompt.
    for key in ("interests", "budget", "weather_condition", "must_visit", "preferred_categories"):
        assert f'"{key}"' in prompt
    assert f"Return at most {selection.max_results} places" in prompt
    assert hook.stages() == ["recommend.shortlist", "recommend.llm", "recommend.validate"]
    shortlist_span = hook.spans[0]
    assert shortlist_span["input"] == {"candidates": len(rows)}
    assert shortlist_span["output"]["output"] == len(selection.shortlist.pois)
    assert hook.spans[1]["meta"]["prompt_tokens"] == 100


def test_invalid_reply_is_retried_once_then_accepted(monkeypatch):
    rows = dataset()
    hook = Recorder()
    fake_llm(monkeypatch, [INVENTED, valid_reply(rows)])

    selection = select(prefs(), rows, "live", fallback="none", stage_hook=hook)

    assert selection.mode == "live" and selection.attempts == 2
    llm = [s for s in hook.spans if s["stage"] == "recommend.llm"]
    assert [s["input"]["attempt"] for s in llm] == [1, 2]
    assert llm[0]["meta"]["rejected"] is True and llm[0]["status"] == "error"
    assert "rejected" not in llm[1]["meta"]
    # The invented place never reaches the result.
    assert "munnar_999" not in {r.poi_id for r in selection.response.recommended_places}


def test_two_invalid_replies_fail_loudly(monkeypatch):
    fake_llm(monkeypatch, [INVENTED, INVENTED])

    with pytest.raises(RecommenderUnavailable, match="2 attempt.*munnar_999"):
        select(prefs(), dataset(), "live", fallback="none")


def test_fallback_is_used_and_labelled(monkeypatch):
    hook = Recorder()
    fake_llm(monkeypatch, [INVENTED, INVENTED])

    selection = select(prefs(), dataset(), "live", fallback="canned", stage_hook=hook)

    assert selection.mode == "canned_fallback"
    last_llm = [s for s in hook.spans if s["stage"] == "recommend.llm"][-1]
    assert last_llm["input"]["mode"] == "canned_fallback"
    assert last_llm["meta"]["fallback"] is True
    assert "munnar_999" in last_llm["meta"]["fallback_reason"]
    assert selection.response.recommended_places


def test_unreachable_llm_is_not_retried(monkeypatch):
    calls = []

    def down(prompt, stats=None):
        calls.append(1)
        raise RuntimeError("Gemini API request failed: timeout")

    monkeypatch.setattr(live, "call_llm", down)

    with pytest.raises(RecommenderUnavailable, match="timeout"):
        select(prefs(), dataset(), "live", fallback="none")

    assert len(calls) == 1


def test_bad_fallback_value_is_rejected():
    with pytest.raises(ValueError, match="RECOMMENDER_FALLBACK"):
        select(prefs(), dataset(), "canned", fallback="magic")


def test_canned_selection_respects_the_result_limit():
    selection = select(prefs(), dataset(), "canned")

    assert selection.mode == "canned"
    assert len(selection.response.recommended_places) <= selection.max_results


def _rec(poi_id, score, mandatory=False):
    return Recommendation(
        poi_id=poi_id, name=poi_id, reason="r", mandatory=mandatory, recommendation_score=score,
        score_breakdown=ScoreBreakdown(interest_match=0, category_match=0, must_visit=2 if mandatory else 0,
                                       poi_relevance=1, budget_match=0, weather_suitability=0),
    )


def test_top_results_keeps_mandatory_places():
    response = RecommendResponse(recommended_places=[_rec("a", 9), _rec("b", 8), _rec("c", 1, mandatory=True)])

    kept = top_results(response, 2).recommended_places

    assert [r.poi_id for r in kept] == ["c", "a"]


def _cat_rows(spec):
    return [{"poi_id": poi_id, "category": cat} for poi_id, cat in spec]


def test_diversity_cap_limits_one_category_when_several_are_listed():
    from recommender.service import category_cap, diversify

    user = prefs(number_of_days=1, preferred_categories=["religious", "museum"])
    cap = category_cap(user)  # 7 visits fit a 09:00-18:00 day -> ceil(7 * 0.6)
    assert cap == 5

    recs = [_rec(f"r{i}", 9 - i * 0.1) for i in range(8)] + [
        _rec("m1", 3), _rec("m2", 2), _rec("r9", 1, mandatory=True),
    ]
    rows = _cat_rows([(f"r{i}", "religious") for i in range(10)] + [("m1", "museum"), ("m2", "museum")])

    kept, dropped = diversify(RecommendResponse(recommended_places=recs), rows, user)
    kept_ids = [r.poi_id for r in kept.recommended_places]

    # The must-visit stays and counts towards the cap; the lowest-scored extras go.
    assert "r9" in kept_ids and {"m1", "m2"} <= set(kept_ids)
    assert sum(i.startswith("r") for i in kept_ids) == cap
    assert dropped == ["r4", "r5", "r6", "r7"]


def test_no_diversity_cap_for_a_single_category():
    from recommender.service import category_cap, diversify

    user = prefs(preferred_categories=["religious"])
    recs = [_rec(f"r{i}", 5) for i in range(20)]

    kept, dropped = diversify(
        RecommendResponse(recommended_places=recs), _cat_rows([(f"r{i}", "religious") for i in range(20)]), user
    )

    assert category_cap(user) is None
    assert len(kept.recommended_places) == 20 and dropped == []


def test_selection_applies_the_diversity_cap(monkeypatch):
    rows = dataset()
    user = prefs(number_of_days=1, interests=["religious"], preferred_categories=["religious", "museum"])
    worship = [p for p in rows if p["category"] == "religious"]
    reply = valid_reply(worship, count=10)
    fake_llm(monkeypatch, [reply])

    selection = select(user, rows, "live", fallback="none")
    by_id = {p["poi_id"]: p for p in rows}
    cats = [by_id[r.poi_id]["category"] for r in selection.response.recommended_places]

    # Only worship sites were returned, so the cap keeps enough to fill the day (7 visits).
    assert cats.count("religious") == 7
    assert len(selection.capped_ids) == 3


def test_cap_never_leaves_days_empty_when_other_categories_are_thin():
    from recommender.service import diversify

    # 3-day heritage + religious + museum trip: 21 visits fit, only 2 museums exist.
    user = prefs(number_of_days=3, preferred_categories=["historical", "religious", "museum"])
    recs = [_rec(f"r{i:02d}", 9 - i * 0.1) for i in range(25)] + [_rec("m1", 5), _rec("m2", 4)]
    rows = _cat_rows([(f"r{i:02d}", "religious") for i in range(25)] + [("m1", "museum"), ("m2", "museum")])

    kept, dropped = diversify(RecommendResponse(recommended_places=recs), rows, user)
    ids = [r.poi_id for r in kept.recommended_places]

    # 21 visits - 2 museums = 19 worship sites (the plain 60% cap would allow only 13).
    assert sum(i.startswith("r") for i in ids) == 19
    assert {"m1", "m2"} <= set(ids)
    assert len(dropped) == 6


@pytest.fixture
def empty_cache():
    from recommender.service import clear_cache

    clear_cache()
    yield
    clear_cache()


def test_cache_reuses_a_validated_live_reply(monkeypatch, empty_cache):
    rows = dataset()
    prompts = fake_llm(monkeypatch, [valid_reply(rows)])
    hook = Recorder()

    first = select(prefs(), rows, "live", fallback="none", use_cache=True)
    second = select(prefs(), rows, "live", fallback="none", use_cache=True, stage_hook=hook)

    assert len(prompts) == 1
    assert (first.cache_hit, second.cache_hit) == (False, True)
    assert second.response == first.response
    llm = next(s for s in hook.spans if s["stage"] == "recommend.llm")
    assert llm["meta"]["cache_hit"] is True
    # The validator still runs on a cache hit.
    assert "recommend.validate" in hook.stages()


def test_cache_key_changes_with_preferences(monkeypatch, empty_cache):
    rows = dataset()
    prompts = fake_llm(monkeypatch, [valid_reply(rows), valid_reply(rows)])

    select(prefs(), rows, "live", fallback="none", use_cache=True)
    other = select(prefs(budget=4000), rows, "live", fallback="none", use_cache=True)

    assert len(prompts) == 2 and not other.cache_hit


def test_corrupted_cache_entry_is_rejected_not_trusted(monkeypatch, empty_cache):
    from recommender import service

    rows = dataset()
    fake_llm(monkeypatch, [valid_reply(rows)])
    select(prefs(), rows, "live", fallback="none", use_cache=True)
    [key] = service._CACHE
    service._CACHE[key]["recommended_places"][0]["poi_id"] = "munnar_999"

    with pytest.raises(ValueError, match="munnar_999"):
        select(prefs(), rows, "live", fallback="none", use_cache=True)


def test_cache_is_off_by_default(monkeypatch, empty_cache):
    monkeypatch.delenv("RECOMMENDER_CACHE", raising=False)
    rows = dataset()
    prompts = fake_llm(monkeypatch, [valid_reply(rows), valid_reply(rows)])

    select(prefs(), rows, "live", fallback="none")
    again = select(prefs(), rows, "live", fallback="none")

    assert len(prompts) == 2 and not again.cache_hit


def test_visit_estimate_follows_candidate_durations():
    from recommender.service import RECOMMEND_SLOT_MINUTES, slot_minutes, visits_needed

    short = [{"visit_duration_minutes": m} for m in (30, 45, 45, 45, 75)]   # median 45 + 15 travel
    long = [{"visit_duration_minutes": m} for m in (90, 120, 150)]          # median 120 + 15

    assert slot_minutes(short) == 60
    assert slot_minutes(long) == 135
    assert slot_minutes([]) == RECOMMEND_SLOT_MINUTES
    # 09:00-18:00 = 540 min: 9 short stops a day vs 4 long ones; 3 days.
    assert visits_needed(prefs(number_of_days=3), short) == 27
    assert visits_needed(prefs(number_of_days=3), long) == 12
    assert visits_needed(prefs(number_of_days=3)) == 3 * (540 // RECOMMEND_SLOT_MINUTES)


def test_short_worship_stops_raise_the_cap_and_the_request():
    from recommender.service import category_cap, result_limits

    user = prefs(number_of_days=3, preferred_categories=["religious", "museum"])
    worship = [{"poi_id": f"r{i}", "category": "religious", "visit_duration_minutes": 45} for i in range(40)]

    # 60-min slots -> 9 a day -> 27 visits: cap ceil(27 * 0.6) = 17 (was 13 with the fixed 75-min slot).
    assert category_cap(user, worship) == 17
    assert result_limits(user, 40, worship) == (40, 40)
    assert category_cap(user) == 13


def _timing_out_client(calls):
    import httpx
    from openai import APITimeoutError

    def create(**kwargs):
        calls.append(kwargs)
        raise APITimeoutError(request=httpx.Request("POST", "https://gemini.invalid/chat/completions"))

    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))


def test_gemini_timeout_falls_back_to_canned_and_is_labelled(monkeypatch):
    calls = []
    monkeypatch.setattr(live, "_client", _timing_out_client(calls))
    hook = Recorder()

    selection = select(prefs(), dataset(), "live", fallback="canned", stage_hook=hook)

    # One call with the 45 s limit, no retry, then the labelled canned ranking.
    assert len(calls) == 1 and calls[0]["timeout"] == live.TIMEOUT_S == 45
    assert selection.mode == "canned_fallback" and selection.response.recommended_places
    llm = [s for s in hook.spans if s["stage"] == "recommend.llm"]
    assert llm[0]["status"] == "error"
    assert llm[-1]["meta"]["fallback"] is True and "within 45 s" in llm[-1]["meta"]["fallback_reason"]


def test_gemini_timeout_without_fallback_fails_loudly(monkeypatch):
    monkeypatch.setattr(live, "_client", _timing_out_client([]))

    with pytest.raises(RecommenderUnavailable, match="within 45 s"):
        select(prefs(), dataset(), "live", fallback="none")


def test_client_has_timeout_and_no_sdk_retries(monkeypatch):
    monkeypatch.setattr(live, "_client", None)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-not-real")

    client = live.get_llm_client()

    assert client.timeout == live.TIMEOUT_S and client.max_retries == 0
