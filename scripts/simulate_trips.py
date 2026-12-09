"""Post events for N simulated trips to POST /api/events (all flagged simulated), to exercise the learning job.

Usage: python scripts/simulate_trips.py [--trips 20] [--url http://localhost:8000] [--region munnar] [--seed 7]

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


def main(argv: Optional[list[str]] = None) -> int:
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
