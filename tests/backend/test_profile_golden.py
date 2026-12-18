"""Spec 16 P1: a plan request without `profile` plans exactly as before the profile work. The golden file was made
by this same request on the `expo-safe` tag (the code before spec 16), with the test fixtures. Offline."""

import json
from pathlib import Path

from tests.backend.conftest import make_preferences

GOLDEN = Path(__file__).resolve().parents[1] / "fixtures" / "golden_plan_no_profile.json"


def plan_shape(client, **overrides) -> dict:
    r = client.post("/api/plan", json={"preferences": make_preferences(**overrides), "region": "munnar"})
    assert r.status_code == 200, r.text
    it = r.json()["itinerary"]
    return {
        "days": [[(v["poi_id"], v["arrival"], v["departure"], v["travel_minutes"]) for v in d["visits"]]
                 for d in it["days"]],
        "totals": it["totals"],
        "violations": it["violations"],
    }


def test_a_request_without_profile_plans_exactly_as_before(client):
    now = json.loads(json.dumps(plan_shape(client)))
    assert now == json.loads(GOLDEN.read_text(encoding="utf-8"))


def test_profile_null_is_the_same_as_no_profile(client):
    r = client.post("/api/plan", json={"preferences": make_preferences(), "region": "munnar", "profile": None})
    assert r.status_code == 200
    assert [[v["poi_id"] for v in d["visits"]] for d in r.json()["itinerary"]["days"]] == \
        [[v[0] for v in d] for d in plan_shape(client)["days"]]
