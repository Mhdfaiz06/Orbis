import json

from fastapi.testclient import TestClient

from backend.app.main import create_app
from backend.app.scheduling.models import POIType
from backend.app.services.pipeline import to_scheduler_pois
from backend.app.services.poi_repository import load_region_pois
from recommender import recommendation as live

from .conftest import POI_FIXTURE, make_preferences, plan
from .test_adapter import recommendation

FIXTURE_POIS = {p["poi_id"]: p for p in json.loads(POI_FIXTURE.read_text(encoding="utf-8"))}

INVENTED = {
    "recommended_places": [
        {
            "poi_id": "fx_404",
            "name": "Ghost Fort",
            "score_breakdown": {"interest_match": 3, "category_match": 2, "must_visit": 0, "poi_relevance": 1},
            "reason": "x",
            "mandatory": False,
        }
    ]
}


def test_plan_reports_shortlist_and_grounded_rain_reserve(client):
    body = plan(client)

    assert body["candidates"] == len(FIXTURE_POIS)
    assert 0 < body["shortlisted"] <= body["candidates"]
    assert body["rain_reserve"]
    assert all(FIXTURE_POIS[i]["indoor"] for i in body["rain_reserve"])

    spans = client.get("/api/traces", params={"trace_id": body["trace_id"]}).json()
    shortlist = next(s for s in spans if s["stage"] == "recommend.shortlist")
    assert shortlist["component"] == "recommender"
    assert shortlist["input"] == {"candidates": len(FIXTURE_POIS)}
    assert shortlist["output"]["output"] == body["shortlisted"]

    # Grounding: every recommended and scheduled place is in the data, unchanged.
    for rec in body["recommended"]:
        assert FIXTURE_POIS[rec["poi_id"]]["name"] == rec["name"]

    for day in body["itinerary"]["days"]:
        for visit in day["visits"]:
            source = FIXTURE_POIS[visit["poi_id"]]
            assert (visit["name"], visit["lat"], visit["lon"]) == (
                source["name"], source["latitude"], source["longitude"]
            )


def test_rain_replan_can_use_a_reserve_place_the_recommender_skipped(client):
    # Outdoor-only interests: canned ranking does not recommend the museums.
    body = plan(
        client,
        number_of_days=1,
        interests=["photography"],
        preferred_categories=["viewpoint", "nature"],
        must_visit=[],
    )
    recommended = {r["poi_id"] for r in body["recommended"]}
    reserve_only = [i for i in body["rain_reserve"] if i not in recommended]
    assert reserve_only, "expected an indoor reserve outside the recommendations"

    result = client.post(
        "/api/simulate/rain",
        json={"itinerary_id": body["itinerary"]["itinerary_id"], "start": "09:00", "end": "18:00"},
    ).json()

    # Every recommended place is outdoor, so all replacements come from the reserve.
    added = [c["poi_id"] for c in result["changes"] if c["action"] == "added"]
    assert added and set(added) <= set(reserve_only)
    assert all(FIXTURE_POIS[i]["indoor"] for i in added)
    visits = {v["poi_id"]: v for d in result["itinerary"]["days"] for v in d["visits"]}
    assert all(visits[i]["reason"].startswith("Rain reserve") for i in added)


def _live_app(monkeypatch, replies, fallback):
    monkeypatch.setenv("RECOMMENDER_MODE", "live")

    if fallback:
        monkeypatch.setenv("RECOMMENDER_FALLBACK", fallback)
    else:
        monkeypatch.delenv("RECOMMENDER_FALLBACK", raising=False)

    queue = list(replies)
    monkeypatch.setattr(live, "call_llm", lambda prompt, stats=None: json.dumps(queue.pop(0)))
    return TestClient(create_app())


def test_retry_then_502_without_fallback(client, monkeypatch):
    with _live_app(monkeypatch, [INVENTED, INVENTED], None) as live_client:
        response = live_client.post("/api/plan", json={"preferences": make_preferences(must_visit=[])})
        spans = live_client.get("/api/traces").json()

    assert response.status_code == 502
    assert "RECOMMENDER_FALLBACK=canned" in response.json()["detail"]
    assert sum(1 for s in spans if s["stage"] == "recommend.llm" and s["meta"].get("rejected")) == 2


def test_fallback_is_labelled_in_response_and_trace(client, monkeypatch):
    with _live_app(monkeypatch, [INVENTED, INVENTED], "canned") as live_client:
        response = live_client.post("/api/plan", json={"preferences": make_preferences(must_visit=[])})
        body = response.json()
        spans = live_client.get("/api/traces", params={"trace_id": body["trace_id"]}).json()

    assert response.status_code == 200, response.text
    assert body["recommender_mode"] == "canned_fallback"
    assert any("canned ranking was used" in w for w in body["itinerary"]["warnings"])
    flagged = [s for s in spans if s["stage"] == "recommend.llm" and s["meta"].get("fallback")]
    assert len(flagged) == 1 and flagged[0]["input"]["mode"] == "canned_fallback"
    assert all(v["poi_id"] in FIXTURE_POIS for d in body["itinerary"]["days"] for v in d["visits"])


def test_score_and_mandatory_flag_reach_the_scheduler(poi_rows):
    hill, lake = poi_rows[0], poi_rows[1]

    pois = to_scheduler_pois([recommendation(hill, score=9, mandatory=True), recommendation(lake, score=4)], poi_rows)

    assert [(p.id, p.preference_score, p.is_mandatory) for p in pois] == [
        ("fx_001", 9, True), ("fx_002", 4, False),
    ]


def test_repository_keeps_subcategory_for_the_adapter(tmp_path, poi_rows):
    rows = [dict(poi_rows[10], name="Christ Church Temple Road", subcategory="temple")]
    (tmp_path / "munnar_pois.json").write_text(json.dumps(rows), encoding="utf-8")

    [loaded] = load_region_pois("munnar", tmp_path)
    [poi] = to_scheduler_pois([recommendation(loaded)], [loaded])

    assert loaded["subcategory"] == "temple"
    # Without the kept subcategory the name guess would say church.
    assert poi.poi_type is POIType.TEMPLE


def test_plan_reports_cache_hit_with_recommender_cache(client, monkeypatch):
    from recommender.service import clear_cache

    clear_cache()
    monkeypatch.setenv("RECOMMENDER_CACHE", "1")
    reply = {
        "recommended_places": [
            {
                "poi_id": poi_id,
                "name": FIXTURE_POIS[poi_id]["name"],
                "score_breakdown": {"interest_match": 2, "category_match": 2, "must_visit": 0, "poi_relevance": 1},
                "reason": "fits",
                "mandatory": False,
            }
            for poi_id in ("fx_002", "fx_003", "fx_005")
        ]
    }

    with _live_app(monkeypatch, [reply], None) as live_client:
        prefs = make_preferences(must_visit=[])
        first = live_client.post("/api/plan", json={"preferences": prefs}).json()
        # A second Gemini call would fail: the fake has only one reply queued.
        second = live_client.post("/api/plan", json={"preferences": prefs}).json()

    clear_cache()
    assert (first["recommender_mode"], first["cache_hit"]) == ("live", False)
    assert (second["recommender_mode"], second["cache_hit"]) == ("live", True)
    assert [r["poi_id"] for r in second["recommended"]] == [r["poi_id"] for r in first["recommended"]]
