import json
from datetime import datetime

from recommender import recommendation as live

from .conftest import POI_FIXTURE, make_preferences, plan

FIXTURE_POIS = {p["poi_id"]: p for p in json.loads(POI_FIXTURE.read_text(encoding="utf-8"))}


def _minutes(hhmm):
    t = datetime.strptime(hhmm, "%H:%M")
    return t.hour * 60 + t.minute


def all_visits(itinerary):
    return [(day["day"], v) for day in itinerary["days"] for v in day["visits"]]


def test_health_endpoints(client):
    assert client.get("/health").json()["status"] == "ok"
    body = client.get("/api/health").json()
    assert body == {"status": "ok", "recommender_mode": "canned", "weather_mode": "mock",
                    "itinerary_store": "memory", "itinerary_store_warning": None}


def test_pois_endpoint_includes_overrides(client):
    pois = client.get("/api/pois", params={"region": "munnar"}).json()

    assert len(pois) == len(FIXTURE_POIS)
    museum = next(p for p in pois if p["name"] == "Fixture Tea Museum")
    assert museum["opening_windows"] == [["10:00", "17:00"]]


def test_unknown_region_returns_503_with_hint(client):
    response = client.get("/api/pois", params={"region": "nowhere"})

    assert response.status_code == 503
    assert "fetch_engine.pipeline" in response.json()["detail"]


def test_plan_is_grounded_feasible_and_within_budget(client):
    body = plan(client)
    itinerary = body["itinerary"]

    assert body["recommender_mode"] == "canned"
    assert itinerary["feasible"], itinerary["violations"]
    assert len(itinerary["days"]) == 2
    visits = all_visits(itinerary)
    assert visits, "expected a non-empty itinerary"

    for day, visit in visits:
        source = FIXTURE_POIS[visit["poi_id"]]
        assert visit["name"] == source["name"]
        assert (visit["lat"], visit["lon"]) == (source["latitude"], source["longitude"])
        assert visit["entry_cost"] == source["entry_cost"]
        assert _minutes("09:00") <= _minutes(visit["arrival"])
        assert _minutes(visit["departure"]) <= _minutes("18:00")

    for _, visit in visits:
        if visit["name"] == "Fixture Tea Museum":
            assert _minutes(visit["arrival"]) >= _minutes("10:00")
            assert _minutes(visit["departure"]) <= _minutes("17:00")

    ids = [v["poi_id"] for _, v in visits]
    assert len(ids) == len(set(ids))
    assert itinerary["totals"]["cost"] <= 5000
    assert "fx_013" not in ids
    assert "fx_001" in ids
    assert all(v["reason"] for _, v in visits)


def test_plan_is_stored_and_retrievable(client):
    itinerary = plan(client)["itinerary"]

    fetched = client.get(f"/api/itineraries/{itinerary['itinerary_id']}")

    assert fetched.status_code == 200
    assert fetched.json()["days"] == itinerary["days"]
    assert client.get("/api/itineraries/missing").status_code == 404


def test_plan_rejects_invented_poi_from_llm(client, monkeypatch):
    monkeypatch.setenv("RECOMMENDER_MODE", "live")
    reply = {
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
    monkeypatch.setattr(live, "call_llm", lambda prompt, stats=None: json.dumps(reply))

    from fastapi.testclient import TestClient
    from backend.app.main import create_app

    with TestClient(create_app()) as live_client:
        response = live_client.post(
            "/api/plan", json={"preferences": make_preferences(must_visit=[]), "region": "munnar"}
        )
        spans = live_client.get("/api/traces").json()

    assert response.status_code == 502
    assert "fx_404" in response.json()["detail"]
    llm_spans = [s for s in spans if s["stage"] == "recommend.llm"]
    assert [s["input"]["attempt"] for s in llm_spans] == [1, 2]
    assert all(s["status"] == "error" and s["meta"]["rejected"] for s in llm_spans)


def test_bad_preferences_return_422(client):
    response = client.post(
        "/api/plan",
        json={"preferences": make_preferences(travel_mode="teleport"), "region": "munnar"},
    )

    assert response.status_code == 422
    assert "travel mode" in response.json()["detail"]


def test_entry_cost_known_in_pois_and_visits(monkeypatch, data_dir):
    from fastapi.testclient import TestClient
    from backend.app.main import create_app

    (data_dir / "overrides" / "munnar.json").write_text(
        json.dumps({"places": [{"match": ["Fixture Hill Viewpoint"], "entry_cost": 20, "source": "estimate"}]}),
        encoding="utf-8",
    )
    monkeypatch.setenv("RECOMMENDER_MODE", "canned")
    monkeypatch.setenv("ORBIS_DATA_DIR", str(data_dir))

    with TestClient(create_app()) as c:
        pois = {p["poi_id"]: p for p in c.get("/api/pois").json()}
        body = c.post("/api/plan", json={"preferences": make_preferences(), "region": "munnar"}).json()

    assert pois["fx_001"]["entry_cost_known"] is True and pois["fx_002"]["entry_cost_known"] is False
    visits = [v for d in body["itinerary"]["days"] for v in d["visits"]]
    assert all(v["entry_cost_known"] == (v["poi_id"] == "fx_001") for v in visits)
    for day in body["itinerary"]["days"]:
        assert day["totals"]["unknown_cost_visits"] == sum(not v["entry_cost_known"] for v in day["visits"])
    assert body["itinerary"]["totals"]["unknown_cost_visits"] == sum(not v["entry_cost_known"] for v in visits)


def test_cors_allows_the_dashboard_dev_server(client):
    response = client.options(
        "/api/plan",
        headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "POST",
                 "Access-Control-Request-Headers": "Content-Type"},
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert "access-control-allow-origin" not in client.get("/api/health", headers={"Origin": "http://evil.example"}).headers


def test_part_trip_seasonal_closure_schedules_on_open_day_only(monkeypatch, data_dir):
    from fastapi.testclient import TestClient
    from backend.app.main import create_app

    (data_dir / "overrides" / "munnar.json").write_text(
        json.dumps({
            "places": [{
                "match": ["Fixture Tea Museum"],
                "opening_windows": [["10:00", "17:00"]],
                "seasonal_closures": [{"from": "12-15", "to": "12-31", "reason": "winter closure"}],
                "source": "estimate",
            }]
        }),
        encoding="utf-8",
    )
    monkeypatch.setenv("RECOMMENDER_MODE", "canned")
    monkeypatch.setenv("ORBIS_DATA_DIR", str(data_dir))

    prefs = make_preferences(
        start_date="2026-12-14",
        number_of_days=2,
        interests=["tea", "history", "museum"],
        preferred_categories=["museum"],
        must_visit=[],
    )
    with TestClient(create_app()) as c:
        resp = c.post("/api/plan", json={"preferences": prefs, "region": "munnar"})

    assert resp.status_code == 200
    body = resp.json()
    day1_ids = [v["poi_id"] for v in body["itinerary"]["days"][0]["visits"]]
    day2_ids = [v["poi_id"] for v in body["itinerary"]["days"][1]["visits"]]
    assert "fx_009" in day1_ids
    assert "fx_009" not in day2_ids
    assert body["unmet_must_visit"] == []


def test_must_visit_closed_all_days_returns_unmet_must_visit(monkeypatch, data_dir):
    from fastapi.testclient import TestClient
    from backend.app.main import create_app

    (data_dir / "overrides" / "munnar.json").write_text(
        json.dumps({
            "places": [{
                "match": ["Fixture Tea Museum"],
                "opening_windows": [["10:00", "17:00"]],
                "closed_weekdays": [0, 1, 2, 3, 4, 5, 6],
                "source": "estimate",
            }]
        }),
        encoding="utf-8",
    )
    monkeypatch.setenv("RECOMMENDER_MODE", "canned")
    monkeypatch.setenv("ORBIS_DATA_DIR", str(data_dir))

    prefs = make_preferences(must_visit=["fx_009"])
    with TestClient(create_app()) as c:
        resp = c.post("/api/plan", json={"preferences": prefs, "region": "munnar"})

    assert resp.status_code == 200
    body = resp.json()
    scheduled_ids = [v["poi_id"] for d in body["itinerary"]["days"] for v in d["visits"]]
    assert "fx_009" not in scheduled_ids
    assert body["unmet_must_visit"] == [
        {"poi_id": "fx_009", "reason": "closed on all days of the trip"}
    ]


def test_must_visit_closed_day1_only_schedules_on_day2(monkeypatch, data_dir):
    from fastapi.testclient import TestClient
    from backend.app.main import create_app

    # 2026-11-03 is Tuesday (weekday 1), 2026-11-04 is Wednesday (weekday 2)
    (data_dir / "overrides" / "munnar.json").write_text(
        json.dumps({
            "places": [{
                "match": ["Fixture Tea Museum"],
                "opening_windows": [["10:00", "17:00"]],
                "seasonal_closures": [{"from": "2026-11-03", "to": "2026-11-03", "reason": "day 1 closure"}],
                "source": "estimate",
            }]
        }),
        encoding="utf-8",
    )
    monkeypatch.setenv("RECOMMENDER_MODE", "canned")
    monkeypatch.setenv("ORBIS_DATA_DIR", str(data_dir))

    prefs = make_preferences(start_date="2026-11-03", number_of_days=2, must_visit=["fx_009"])
    with TestClient(create_app()) as c:
        resp = c.post("/api/plan", json={"preferences": prefs, "region": "munnar"})

    assert resp.status_code == 200
    body = resp.json()
    day1_ids = [v["poi_id"] for v in body["itinerary"]["days"][0]["visits"]]
    day2_ids = [v["poi_id"] for v in body["itinerary"]["days"][1]["visits"]]
    assert "fx_009" not in day1_ids
    assert "fx_009" in day2_ids
    assert body["unmet_must_visit"] == []
    assert body["itinerary"]["feasible"] is True
