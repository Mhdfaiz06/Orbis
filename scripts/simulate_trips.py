"""Post events for N simulated trips to POST /api/events (all flagged simulated), to exercise the learning job.

Usage: python scripts/simulate_trips.py [--trips 20] [--url http://localhost:8000] [--region munnar] [--seed 7]

Pace calibration (spec 16 section 3): `python scripts/simulate_trips.py --calibrate-pace` plans a fixed set of sample
trips at the three paces in-process (canned recommender, straight-line travel times, no network) and writes the
measured averages to data/pace_calibration.json, which GET /api/plan/pace-profiles serves.

Each trip adds 4-6 places from data/<region>_pois.json (a fixed list when the file is missing), visits most of them,
skips or removes the odd one, completes the legs between visits (observed minutes around a routing estimate) and
answers a proposal now and then. Events go out in batches of 50 (the route's limit).
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parents[1]
BATCH = 50
FALLBACK_POIS = [f"munnar_{n:03d}" for n in range(1, 21)]


def poi_keys(region: str) -> list[str]:
    path = ROOT / "data" / f"{region}_pois.json"

    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
        rows = rows.get("pois", rows) if isinstance(rows, dict) else rows
        keys = [r["poi_id"] for r in rows if isinstance(r, dict) and r.get("poi_id")]
    except (OSError, ValueError, KeyError):
        keys = []

    return keys or FALLBACK_POIS


def trip_events(n: int, places: list[str], start: datetime, rng: random.Random) -> list[dict]:
    install, itinerary = f"sim-install-{n % 7}", f"sim-trip-{n}"
    day = start + timedelta(days=n % 10)
    clock = day.replace(hour=9, minute=0, second=0, microsecond=0)
    stops = rng.sample(places, k=min(len(places), rng.randint(4, 6)))
    base = {"install_id": install, "itinerary_id": itinerary, "simulated": True}
    out = [{**base, "type": "stop_added", "poi_key": p, "ts": (clock - timedelta(days=1)).isoformat()} for p in stops]
    previous: Optional[str] = None

    for poi in stops:
        roll = rng.random()

        if roll < 0.1:
            out.append({**base, "type": "stop_removed", "poi_key": poi, "ts": clock.isoformat()})
            continue

        if roll < 0.2:
            out.append({**base, "type": "stop_skipped", "poi_key": poi, "ts": clock.isoformat()})
            continue

        if previous is not None:
            routing = rng.randint(8, 40)
            minutes = round(routing * rng.uniform(0.8, 1.8), 1)
            depart = clock
            clock += timedelta(minutes=minutes)
            out.append({**base, "type": "leg_completed", "poi_key": poi, "from_poi": previous, "ts": clock.isoformat(),
                        "depart_ts": depart.isoformat(), "minutes": minutes, "routing_minutes": routing})

        out.append({**base, "type": "stop_visited", "poi_key": poi, "ts": clock.isoformat()})
        clock += timedelta(minutes=rng.choice((30, 45, 60, 90)))
        previous = poi

    if rng.random() < 0.4:
        decision = rng.choice(("proposal_accepted", "proposal_declined"))
        out.append({**base, "type": decision, "poi_key": None, "ts": clock.isoformat(), "proposal_kind": "rain"})

    return out


def simulate(trips: int = 20, region: str = "munnar", seed: int = 7, start: Optional[datetime] = None) -> list[dict]:
    rng = random.Random(seed)
    places = poi_keys(region)
    start = start or datetime.now().replace(microsecond=0) - timedelta(days=10)
    return [e for n in range(trips) for e in trip_events(n, places, start, rng)]


def send(events: list[dict], url: str, client=None) -> dict:
    """POST in batches of 50; `client` is anything with .post(url, json=...) (requests by default)."""

    if client is None:
        import requests as client

    accepted = skipped = 0

    for i in range(0, len(events), BATCH):
        r = client.post(f"{url.rstrip('/')}/api/events", json={"events": events[i:i + BATCH]})

        if r.status_code != 202:
            raise RuntimeError(f"POST /api/events answered {r.status_code}: {r.text[:200]}")

        accepted += r.json()["accepted"]
        skipped += r.json()["skipped"]

    return {"events": len(events), "accepted": accepted, "skipped": skipped}


# sample trips for the pace calibration: region, days, members, interests (weights)
SAMPLE_TRIPS = [
    ("munnar", 1, {"adults": 2}, {"nature": 60, "viewpoints": 40}),
    ("munnar", 2, {"adults": 2, "children": 1}, {"nature": 50, "devotional": 50}),
    ("munnar", 3, {"adults": 4}, {"viewpoints": 50, "nature": 30, "wildlife": 20}),
    ("thekkady", 1, {"adults": 2, "elders": 1}, {"devotional": 50, "nature": 50}),
    ("thekkady", 2, {"adults": 3}, {"wildlife": 40, "nature": 60}),
    ("kochi", 2, {"adults": 2, "children": 2}, {"historic": 50, "museums": 50}),
    ("alleppey", 1, {"adults": 2}, {"beaches": 50, "devotional": 50}),
    ("wayanad", 2, {"adults": 4}, {"nature": 50, "waterfalls": 50}),
]


def calibration_body(region: str, days: int, members: dict, interests: dict, pace: str, start: str) -> dict:
    return {
        "region": region,
        "preferences": {
            "destination": region.title(), "start_date": start, "number_of_days": days, "budget": 20000,
            "currency": "INR", "daily_start_time": "09:00", "daily_end_time": "18:00", "travel_mode": "driving",
            "interests": [], "preferred_categories": [], "must_visit": [], "group_size": sum(members.values()),
            "accessibility_required": False, "weather_condition": "clear",
        },
        "profile": {"members": {"adults": 1, **members}, "interests": [{"key": k, "weight": w} for k, w in interests.items()],
                    "pace": pace, "crowd_policy": "ignore"},
    }


def calibrate(client, trips=None, start: Optional[str] = None) -> dict:
    """Plan every sample trip at every pace; average stops a day, stay and travel per stop."""
    start = start or (datetime.now() + timedelta(days=3)).date().isoformat()
    out: dict = {"paces": {}, "trips": []}
    data = ROOT / "data"
    trips = [t for t in (trips or SAMPLE_TRIPS) if (data / f"{t[0]}_pois.json").exists()]
    for pace in ("fast", "moderate", "relaxed"):
        days = stops = stay = travel = 0
        for region, n_days, members, interests in trips:
            r = client.post("/api/plan", json=calibration_body(region, n_days, members, interests, pace, start))
            if r.status_code != 200:
                out["trips"].append({"region": region, "days": n_days, "pace": pace, "error": r.status_code})
                continue
            plan = r.json()["itinerary"]
            visits = [v for d in plan["days"] for v in d["visits"]]
            days += len(plan["days"])
            stops += len(visits)
            stay += sum(v["stay_minutes"] for v in visits)
            travel += sum(v["travel_minutes"] for v in visits)
            out["trips"].append({"region": region, "days": n_days, "pace": pace,
                                 "stops_per_day": [len(d["visits"]) for d in plan["days"]],
                                 "window_minutes": 540})
        if days and stops:
            out["paces"][pace] = {
                "avg_stops_per_day": round(stops / days, 2),
                "avg_stay_minutes": round(stay / stops, 1),
                "avg_travel_minutes_per_stop": round(travel / stops, 1),
                "days": days, "stops": stops,
            }
    out["sample"] = [{"region": t[0], "days": t[1], "members": t[2], "interests": t[3]} for t in trips]
    out["generated_at"] = datetime.now().isoformat(timespec="seconds")
    out["method"] = "in-process plans: canned recommender, straight-line travel times, crowd policy ignore, 09:00-18:00"
    return out


def run_calibration(path: Path) -> dict:
    import os
    os.environ.update(RECOMMENDER_MODE="canned", WEATHER_MODE="mock", ROUTING_MODE="haversine",
                      TRAFFIC_PROVIDER="learned", PLACES_LLM="off", PLACES_WIKIDATA="off", ALNS_ITERATIONS="60")
    os.environ.pop("DATABASE_URL", None)
    sys.path.insert(0, str(ROOT))
    from fastapi.testclient import TestClient

    from backend.app.main import create_app
    with TestClient(create_app()) as client:
        result = calibrate(client)
    path.write_text(json.dumps(result, indent=1), encoding="utf-8")
    return result


def main(argv: Optional[list[str]] = None) -> int:
    if argv is None and "--calibrate-pace" in sys.argv[1:]:
        result = run_calibration(ROOT / "data" / "pace_calibration.json")
        print(json.dumps(result["paces"], indent=1))
        return 0
    ap = argparse.ArgumentParser(description="Post simulated trip events to the Orbis backend.")
    ap.add_argument("--trips", type=int, default=20)
    ap.add_argument("--url", default="http://localhost:8000")
    ap.add_argument("--region", default="munnar")
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args(argv)
    events = simulate(a.trips, a.region, a.seed)

    try:
        result = send(events, a.url)
    except Exception as e:
        print(f"error: {e}", file=sys.stderr)
        return 1

    print(f"{a.trips} simulated trips: {result['accepted']} events accepted, {result['skipped']} skipped -> {a.url}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
