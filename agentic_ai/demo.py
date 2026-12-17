"""Run the agent end to end, offline: `python -m agentic_ai.demo`.

The prototype's test_agent.py (origin/lakshmi-new) ran the graph on a sample itinerary with a closure at Eravikulam
National Park. This does the same on a real Orbis plan: plan a 2-day Munnar trip (canned ranking, mock weather), report
a stop as closed by name, show the proposal, accept it. Nothing here calls a live service unless you set the modes.
"""

from __future__ import annotations

import json
import os
import secrets
import sys
from datetime import date, timedelta

os.environ.setdefault("RECOMMENDER_MODE", "canned")
os.environ.setdefault("WEATHER_MODE", "mock")
# the agent route needs X-Monitor-Token; without one set, this in-process run makes a throwaway token (never printed)
os.environ.setdefault("MONITOR_TOKEN", secrets.token_urlsafe(24))

from fastapi.testclient import TestClient  # noqa: E402

from backend.app.main import create_app  # noqa: E402

PREFS = {
    "destination": "Munnar", "start_date": (date.today() + timedelta(days=1)).isoformat(), "number_of_days": 2, "budget": 5000, "currency": "INR",
    "daily_start_time": "09:00", "daily_end_time": "18:00", "travel_mode": "driving",
    "interests": ["nature", "tea", "wildlife"], "preferred_categories": ["nature", "wildlife", "viewpoint"],
    "must_visit": [], "group_size": 2, "accessibility_required": False, "weather_condition": "clear",
}


def show(title: str, itinerary: dict) -> None:
    print(f"\n{title} (version {itinerary['version']})")
    for a in itinerary["activities"]:
        print(f"  day {a['day']}  {a['start_time']}-{a['end_time']}  {a['name']}  [{a['type']}, {a['added_by']}]")


def main() -> int:
    with TestClient(create_app()) as client:
        plan = client.post("/api/plan", json={"preferences": PREFS, "region": "munnar"})
        if plan.status_code != 200:
            print("Plan failed:", plan.text)
            return 1

        trip = plan.json()["itinerary"]
        visits = [v for d in trip["days"] for v in d["visits"]]
        closed = next((v for v in visits if "eravikulam" in v["name"].lower()), visits[1])

        update = {"closures": [{"location": closed["name"], "status": "closed", "reason": "Closed for the day"}]}
        print("ENVIRONMENTAL UPDATE:", json.dumps(update))

        response = client.post("/api/agent/environmental-update",
                               json={"trip_id": trip["itinerary_id"], "environmental_data": update},
                               headers={"X-Monitor-Token": os.environ["MONITOR_TOKEN"]})
        body = response.json()
        if response.status_code != 200:
            print("Agent refused the update:", body)
            return 1

        show("CURRENT ITINERARY", body["itinerary"])
        print("\nIMPACT:", body["affected_activities"])
        print("CONSTRAINTS:", json.dumps(body["constraints"], indent=2))
        print("VALIDATION:", body["validation_result"])
        print("STATUS:", body["status"], "-", body["reason"])

        if not body["proposal"]:
            return 0

        show("PROPOSED ITINERARY", body["updated_itinerary"])
        print("\nEXPLANATION:", body["proposal"]["explanation"])

        accepted = client.post(f"/api/proposals/{body['proposal']['id']}/accept",
                               json={"base_version": body["itinerary"]["version"]})
        print("\nACCEPTED ->", accepted.status_code, "version", accepted.json().get("version"))
        print("TRACE:", body["trace_id"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
