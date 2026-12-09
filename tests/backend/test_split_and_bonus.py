"""Tests for capabilities, route split endpoint, live endpoints, and ROUTE_BONUS scoring."""
from __future__ import annotations

import math
import random
from datetime import date, datetime, time, timedelta

import pytest

from backend.app.scheduling.models import Location, POI, Route, TimeWindow, TravelInfo, TravelMode, TripRequest, Visit
from backend.app.scheduling.phase2.alns import ALNSConfig
from backend.app.scheduling.scheduler import schedule_trip
from backend.app.scheduling.scoring import ScoringConfig, calculate_route_bonus, calculate_route_score
from backend.app.scheduling.constraints import validate_itinerary


def _make_poi(
    poi_id: str,
    lat: float,
    lon: float,
    *,
    pref: float = 0.8,
    duration: int = 60,
    cost: float = 100.0,
    open_start: time = time(9, 0),
    open_end: time = time(18, 0),
    closed_dates: set[date] | None = None,
) -> POI:
    return POI(
        id=poi_id,
        name=f"Place {poi_id}",
        location=Location(latitude=lat, longitude=lon),
        visit_duration_minutes=duration,
        opening_windows=[TimeWindow(open_start, open_end)],
        closed_dates=closed_dates or set(),
        entry_cost=cost,
        preference_score=pref,
    )


def _uniform_matrix(pois: list[POI], minutes: int = 15, km: float = 5.0) -> dict[tuple[str, str], TravelInfo]:
    matrix: dict[tuple[str, str], TravelInfo] = {}
    for a in pois:
        for b in pois:
            same = a.id == b.id
            matrix[(a.id, b.id)] = TravelInfo(
                from_poi_id=a.id,
                to_poi_id=b.id,
                distance_km=0.0 if same else km,
                travel_time_minutes=0 if same else minutes,
                travel_mode=TravelMode.DRIVING,
                is_estimated=True,
            )
    return matrix


def _route_from_pois(pois: list[POI], start_dt: datetime, travel_min: int = 15, km: float = 5.0) -> Route:
    visits: list[Visit] = []
    clock = start_dt
    for idx, poi in enumerate(pois):
        tm = 0 if idx == 0 else travel_min
        dist = 0.0 if idx == 0 else km
        arr = clock + timedelta(minutes=tm)
        dep = arr + timedelta(minutes=poi.visit_duration_minutes)
        visits.append(
            Visit(
                poi=poi,
                arrival_time=arr,
                departure_time=dep,
                travel_time_from_previous=tm,
                travel_distance_from_previous=dist,
            )
        )
        clock = dep
    return Route(
        visits=visits,
        total_cost=sum(v.poi.entry_cost for v in visits),
        total_distance_km=sum(v.travel_distance_from_previous for v in visits),
        total_travel_time_minutes=sum(v.travel_time_from_previous for v in visits),
    )


def test_route_bonus_off_golden(monkeypatch):
    monkeypatch.delenv("ROUTE_BONUS", raising=False)
    pois = [
        _make_poi("a", 10.08, 77.05, pref=0.9),
        _make_poi("b", 10.09, 77.06, pref=0.8),
        _make_poi("c", 10.10, 77.07, pref=0.7),
    ]
    matrix = _uniform_matrix(pois)
    req = TripRequest(
        destination="Munnar",
        start_date=date(2026, 12, 18),
        number_of_days=1,
        daily_start_time=time(9, 0),
        daily_end_time=time(18, 0),
        budget=1000.0,
    )

    alns_cfg = ALNSConfig(random_seed=42)
    baseline = schedule_trip(pois, req, travel_matrix=matrix, alns_config=alns_cfg)
    with_covisits_off = schedule_trip(
        pois,
        req,
        travel_matrix=matrix,
        scoring_config=ScoringConfig(co_visits={("b", "c"): 500, ("a", "c"): 500}),
        alns_config=alns_cfg,
    )

    assert baseline.itinerary.score == with_covisits_off.itinerary.score
    assert [v.poi.id for v in baseline.itinerary.daily_routes[1].visits] == [
        v.poi.id for v in with_covisits_off.itinerary.daily_routes[1].visits
    ]

    route = baseline.itinerary.daily_routes[1]
    assert calculate_route_bonus(route, ScoringConfig(co_visits={("a", "b"): 100})) == 0.0
    monkeypatch.setenv("ROUTE_BONUS", "false")
    assert calculate_route_score(route, config=ScoringConfig(co_visits={("a", "b"): 100})) == calculate_route_score(route)


def test_route_bonus_on_tie_breaks_adjacent_pair(monkeypatch):
    monkeypatch.setenv("ROUTE_BONUS", "true")
    p_a = _make_poi("a", 10.08, 77.05, pref=0.9)
    p_b = _make_poi("b", 10.09, 77.06, pref=0.8)
    p_c = _make_poi("c", 10.10, 77.07, pref=0.8)
    pois = [p_a, p_b, p_c]
    matrix = _uniform_matrix(pois)
    req = TripRequest(
        destination="Munnar",
        start_date=date(2026, 12, 18),
        number_of_days=1,
        daily_start_time=time(9, 0),
        daily_end_time=time(18, 0),
        budget=1000.0,
    )

    start_dt = datetime(2026, 12, 18, 9, 0)
    r_abc = _route_from_pois([p_a, p_b, p_c], start_dt)
    r_acb = _route_from_pois([p_a, p_c, p_b], start_dt)

    # Identical base scores when co_visits is empty
    assert calculate_route_score(r_abc) == calculate_route_score(r_acb)

    # Strong co-visit between (a, c) gives exact formula min(0.1, 0.02 * log1p(count))
    cfg_ac = ScoringConfig(co_visits={("a", "c"): 40})
    expected_bonus = min(0.1, 0.02 * math.log1p(40))
    assert calculate_route_bonus(r_acb, cfg_ac) == pytest.approx(expected_bonus)
    assert calculate_route_score(r_acb, config=cfg_ac) - calculate_route_score(r_abc, config=cfg_ac) == pytest.approx(expected_bonus)

    # When scheduled with strong co-visit (a, c) and (c, b), scheduler places a -> c -> b
    res_ac = schedule_trip(
        pois,
        req,
        travel_matrix=matrix,
        scoring_config=ScoringConfig(co_visits={("a", "c"): 200}),
    )
    order_ac = [v.poi.id for v in res_ac.itinerary.daily_routes[1].visits]
    assert any(pair == ("a", "c") for pair in zip(order_ac, order_ac[1:]))

    # Flip co-visit to (b, a): places b -> a adjacent
    res_ba = schedule_trip(
        pois,
        req,
        travel_matrix=matrix,
        scoring_config=ScoringConfig(co_visits={("b", "a"): 200}),
    )
    order_ba = [v.poi.id for v in res_ba.itinerary.daily_routes[1].visits]
    assert any(pair == ("b", "a") for pair in zip(order_ba, order_ba[1:]))


def test_route_bonus_property_50_seeds_constraints_hold(monkeypatch):
    monkeypatch.setenv("ROUTE_BONUS", "true")
    trip_start = date(2026, 12, 18)

    for seed in range(50):
        rng = random.Random(seed)
        pois: list[POI] = []
        for idx in range(6):
            open_h = rng.choice([9, 10, 11])
            close_h = rng.choice([15, 16, 17, 18])
            closed = {trip_start} if rng.random() < 0.2 else set()
            pois.append(
                _make_poi(
                    f"p{idx}",
                    10.05 + rng.uniform(0, 0.08),
                    77.03 + rng.uniform(0, 0.08),
                    pref=round(rng.uniform(0.3, 1.0), 2),
                    duration=rng.choice([45, 60, 90]),
                    cost=float(rng.choice([0, 100, 200, 350])),
                    open_start=time(open_h, 0),
                    open_end=time(close_h, 0),
                    closed_dates=closed,
                )
            )

        co_visits = {
            (pois[i].id, pois[j].id): rng.randint(1, 500)
            for i in range(len(pois))
            for j in range(len(pois))
            if i != j and rng.random() < 0.4
        }
        budget = float(rng.choice([300, 500, 800]))
        req = TripRequest(
            destination="Munnar",
            start_date=trip_start,
            number_of_days=2,
            daily_start_time=time(9, 0),
            daily_end_time=time(17, 30),
            budget=budget,
        )

        result = schedule_trip(
            pois,
            req,
            scoring_config=ScoringConfig(co_visits=co_visits),
        )
        feasible, violations = validate_itinerary(result.itinerary)
        assert feasible, f"seed {seed} violated constraints: {violations}"
        for day, route in result.itinerary.daily_routes.items():
            assert route.total_cost <= budget
            day_date = trip_start + timedelta(days=day - 1)
            for visit in route.visits:
                assert visit.poi.is_open_on(day_date)
                assert visit.arrival_time.time() >= req.daily_start_time
                assert visit.departure_time.time() <= req.daily_end_time
                assert any(
                    w.start <= visit.arrival_time.time() and visit.departure_time.time() <= w.end
                    for w in visit.poi.opening_windows
                )


def test_capabilities_reports_live_split_and_traffic_google(client, monkeypatch):
    monkeypatch.delenv("TRAFFIC_PROVIDER", raising=False)
    monkeypatch.delenv("GOOGLE_MAPS_API_KEY", raising=False)

    res_default = client.get("/api/capabilities")
    assert res_default.status_code == 200
    body = res_default.json()
    assert body["version"] == 2
    features = body["features"]
    assert features["live"] is True
    assert features["split"] is True
    assert features["groups"] is True
    assert features["agent"] is True
    assert features["traffic_google"] is False

    monkeypatch.setenv("TRAFFIC_PROVIDER", "google")
    monkeypatch.setenv("GOOGLE_MAPS_API_KEY", "test-fake-key-for-cap-check")
    res_google = client.get("/api/capabilities")
    assert res_google.status_code == 200
    assert res_google.json()["features"]["traffic_google"] is True


def test_split_endpoint_two_members_consent_and_validation(client):
    alice_prefs = {
        "interests": ["nature", "viewpoint"],
        "starred": ["nature"],
        "pace": "balanced",
        "budget_per_person": 3000,
    }
    bob_prefs = {
        "interests": ["tea", "museum"],
        "starred": ["tea"],
        "pace": "balanced",
        "budget_per_person": 3000,
    }

    created = client.post(
        "/api/trips",
        json={
            "name": "Munnar Split Trip",
            "region": "munnar",
            "start_date": "2026-11-03",
            "days": 2,
            "creator": {"display_name": "Alice", "preferences": alice_prefs},
        },
    )
    assert created.status_code == 200, created.text
    code = created.json()["trip_code"]
    alice_id = created.json()["member_id"]
    token = created.json()["member_token"]

    joined = client.post(
        f"/api/trips/{code}/join",
        json={"display_name": "Bob", "preferences": bob_prefs},
    )
    assert joined.status_code == 200, joined.text
    bob_id = joined.json()["member_id"]

    planned = client.post(f"/api/trips/{code}/plan", headers={"Authorization": f"Bearer {token}"})
    assert planned.status_code == 200, planned.text
    itinerary = planned.json()["itinerary"]
    itinerary_id = itinerary["itinerary_id"]
    before = client.get(f"/api/itineraries/{itinerary_id}").json()
    version_before = before["version"]
    days_before = before["days"]

    # 1 member -> 422 validation envelope
    bad = client.post(
        f"/api/itineraries/{itinerary_id}/split",
        json={"member_ids": [alice_id], "day": 1},
    )
    assert bad.status_code == 422
    assert bad.json()["error"]["code"] == "validation"
    assert bad.json()["error"]["message"]

    # 2 members -> valid sub-plans + meeting stop, itinerary version & contents unchanged
    split_day = itinerary["days"][-1]["day"]
    res = client.post(
        f"/api/itineraries/{itinerary_id}/split",
        json={"member_ids": [alice_id, bob_id], "day": split_day},
    )
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["itinerary_id"] == itinerary_id
    assert data["day"] == split_day
    assert data["feasible"] is True
    assert data["meet_poi_id"]
    assert data["meeting_stop"]["poi_id"] == data["meet_poi_id"]
    assert len(data["sub_itineraries"]) == 2
    assert {s["member_id"] for s in data["sub_itineraries"]} == {alice_id, bob_id}
    assert all(isinstance(s["visits"], list) for s in data["sub_itineraries"])

    # Consent rule: stored itinerary was NOT modified
    after = client.get(f"/api/itineraries/{itinerary_id}")
    assert after.status_code == 200
    assert after.json()["version"] == version_before
    assert after.json()["days"] == days_before


def test_live_position_and_get_endpoints_e2e(client, data_dir, monkeypatch):
    from .conftest import plan

    planned = plan(client)
    itinerary = planned["itinerary"]
    itinerary_id = itinerary["itinerary_id"]
    day1 = itinerary["days"][0]
    first_visit = day1["visits"][0]
    day1_date = day1["date"]

    expected_keys = {
        "itinerary_id",
        "day",
        "status",
        "current_poi_id",
        "next_poi_id",
        "minutes_behind",
        "eta_next",
        "pending_proposal_id",
    }

    # Unknown itinerary -> 404 standard error envelope
    missing_post = client.post("/api/itineraries/does-not-exist/position", json={"lat": 10.09, "lon": 77.06})
    assert missing_post.status_code == 404
    assert missing_post.json()["error"]["code"] == "not_found"

    missing_get = client.get("/api/itineraries/does-not-exist/live")
    assert missing_get.status_code == 404
    assert missing_get.json()["error"]["code"] == "not_found"

    # POST position at first stop -> at_stop with 8 fields
    ts = f"{day1_date}T{first_visit['arrival']}:00"
    pos_res = client.post(
        f"/api/itineraries/{itinerary_id}/position",
        json={"lat": first_visit["lat"], "lon": first_visit["lon"], "ts": ts, "speed_kmh": 0.0},
    )
    assert pos_res.status_code == 200, pos_res.text
    pos_body = pos_res.json()
    assert set(pos_body.keys()) == expected_keys
    assert pos_body["itinerary_id"] == itinerary_id
    assert pos_body["day"] == 1
    assert pos_body["status"] == "at_stop"
    assert pos_body["current_poi_id"] == first_visit["poi_id"]

    # GET live returns the same 8-field live state
    live_res = client.get(f"/api/itineraries/{itinerary_id}/live")
    assert live_res.status_code == 200, live_res.text
    assert set(live_res.json().keys()) == expected_keys
    assert live_res.json()["current_poi_id"] == first_visit["poi_id"]

    # Sim mode: POST position returns 409 conflict "This only works in Live mode."
    # integration-v2 (decision C2): the live service follows POST /api/mode (runtime/live_ports.py) instead of reading
    # RUNTIME_MODE once, so the test switches through the API, with a fake simulator that has no traveller here.
    from .test_runtime import FakeSim

    fake = FakeSim()
    fake.now = datetime.fromisoformat(ts)
    client.app.state.runtime.client = fake
    assert client.post("/api/mode", json={"mode": "sim"}).json()["mode"] == "sim"
    sim_post = client.post(
        f"/api/itineraries/{itinerary_id}/position",
        json={"lat": first_visit["lat"], "lon": first_visit["lon"], "ts": ts},
    )
    assert sim_post.status_code == 409
    assert sim_post.json()["error"]["code"] == "conflict"
    assert sim_post.json()["error"]["message"] == "This only works in Live mode."

    # Sim mode: GET live still succeeds and reads from Positions port
    sim_get = client.get(f"/api/itineraries/{itinerary_id}/live")
    assert sim_get.status_code == 200
    assert set(sim_get.json().keys()) == expected_keys
