"""Recompute the learning tables from the EventStore. Every run rebuilds them in full, so running twice is harmless.

  place_stats  adds / removes / skips / visits per place per month; each event weighs 0.5 ** (age_days / 30), where
               age_days is whole calendar days between the event and the run (30 days old counts half); a place
               visited twice in one itinerary (the same arrival reported again) counts once
  co_visits    places visited in the same itinerary, per pair (poi_a < poi_b), counted once per itinerary
  leg_stats    observed leg minutes per (from, to, departure hour 0-23, weekday | weekend): median, p90 (nearest
               rank) and ratio = median / median routing estimate. Legs under 2 min or over 5x the routing estimate
               are dropped, and at most 3 samples per install per leg per day count (the earliest three).
  place_peak   visits per place, weekday (0 = Monday) and hour, divided by that place's busiest slot (0..1)

Simulated events (simulated = true) take part like any other; the run reports how many there were.

Usage: python -m learning.aggregate      (reads ITINERARY_STORE / DATABASE_URL like the backend)
"""

from __future__ import annotations

import json
import math
import os
import sys
import time
from collections import defaultdict
from datetime import datetime
from itertools import combinations
from statistics import median
from typing import Optional

from backend.app.events.store import EventStore, make_event_store
from backend.app.monitor.config import local_now

HALF_LIFE_DAYS = 30
MIN_LEG_MINUTES = 2.0
MAX_LEG_RATIO = 5.0
MAX_SAMPLES_PER_INSTALL_DAY = 3
STAT_FIELD = {"stop_added": "adds", "stop_removed": "removes", "stop_skipped": "skips", "stop_visited": "visits"}


def _ts(value) -> datetime:
    return value if isinstance(value, datetime) else datetime.fromisoformat(str(value))


def weight(ts: datetime, now: datetime) -> float:
    age_days = max(0, (now.date() - ts.date()).days)
    return 0.5 ** (age_days / HALF_LIFE_DAYS)


def once_per_trip(events: list[dict]) -> list[dict]:
    """Drop repeat stop_visited events for the same (itinerary, place): one arrival reported twice is one visit."""

    seen, out = set(), []

    for e in events:
        if e["type"] == "stop_visited" and e.get("itinerary_id") and e.get("poi_key"):
            key = (e["itinerary_id"], e["poi_key"])

            if key in seen:
                continue

            seen.add(key)

        out.append(e)

    return out


def place_stats(events: list[dict], now: datetime) -> list[dict]:
    rows: dict[tuple[str, str], dict] = {}

    for e in once_per_trip(events):
        field = STAT_FIELD.get(e["type"])

        if field is None or not e.get("poi_key"):
            continue

        ts = _ts(e["ts"])
        month = ts.date().replace(day=1).isoformat()
        row = rows.setdefault((e["poi_key"], month), {"poi_key": e["poi_key"], "month": month, "adds": 0.0,
                                                      "removes": 0.0, "skips": 0.0, "visits": 0.0})
        row[field] += weight(ts, now)

    updated = now.isoformat()
    return [{**r, **{f: round(r[f], 4) for f in STAT_FIELD.values()}, "updated_at": updated}
            for _, r in sorted(rows.items())]


def co_visits(events: list[dict], now: datetime) -> list[dict]:
    visited: dict[str, set[str]] = defaultdict(set)

    for e in events:
        if e["type"] == "stop_visited" and e.get("itinerary_id") and e.get("poi_key"):
            visited[e["itinerary_id"]].add(e["poi_key"])

    counts: dict[tuple[str, str], int] = defaultdict(int)

    for places in visited.values():
        for a, b in combinations(sorted(places), 2):
            counts[(a, b)] += 1

    updated = now.isoformat()
    return [{"poi_a": a, "poi_b": b, "count": float(n), "updated_at": updated} for (a, b), n in sorted(counts.items())]


def p90(values: list[float]) -> float:
    ordered = sorted(values)
    return ordered[max(0, math.ceil(0.9 * len(ordered)) - 1)]


def usable_legs(legs: list[dict]) -> list[dict]:
    """Drop implausible legs, then keep at most 3 per install, leg and day (earliest departures first)."""

    kept, per_day = [], defaultdict(int)

    for leg in sorted(legs, key=lambda x: (_ts(x["depart_ts"]), x.get("id") or 0)):
        minutes, routing = leg.get("minutes"), leg.get("routing_minutes")

        if minutes is None or minutes < MIN_LEG_MINUTES:
            continue

        if routing and minutes > MAX_LEG_RATIO * routing:
            continue

        key = (leg.get("install_id"), leg["from_poi"], leg["to_poi"], _ts(leg["depart_ts"]).date())

        if per_day[key] >= MAX_SAMPLES_PER_INSTALL_DAY:
            continue

        per_day[key] += 1
        kept.append(leg)

    return kept


def leg_stats(legs: list[dict]) -> list[dict]:
    groups: dict[tuple, list[dict]] = defaultdict(list)

    for leg in usable_legs(legs):
        depart = _ts(leg["depart_ts"])
        day_type = "weekend" if depart.weekday() >= 5 else "weekday"
        groups[(leg["from_poi"], leg["to_poi"], depart.hour, day_type)].append(leg)

    rows = []

    for (a, b, hour, day_type), samples in sorted(groups.items()):
        minutes = [float(s["minutes"]) for s in samples]
        routing = [float(s["routing_minutes"]) for s in samples if s.get("routing_minutes")]
        mid = median(minutes)
        rows.append({"from_poi": a, "to_poi": b, "hour_bucket": hour, "day_type": day_type, "median": round(mid, 2),
                     "p90": round(p90(minutes), 2), "ratio": round(mid / median(routing), 3) if routing else None,
                     "n": len(samples)})

    return rows


def place_peak(events: list[dict]) -> list[dict]:
    counts: dict[str, dict[tuple[int, int], int]] = defaultdict(lambda: defaultdict(int))

    for e in once_per_trip(events):
        if e["type"] == "stop_visited" and e.get("poi_key"):
            ts = _ts(e["ts"])
            counts[e["poi_key"]][(ts.weekday(), ts.hour)] += 1

    rows = []

    for poi, slots in sorted(counts.items()):
        busiest = max(slots.values())

        for (weekday, hour), n in sorted(slots.items()):
            rows.append({"poi_key": poi, "weekday": weekday, "hour": hour, "level": round(n / busiest, 4), "n": n})

    return rows


def compute(events: list[dict], legs: list[dict], now: datetime) -> dict[str, list[dict]]:
    return {"place_stats": place_stats(events, now), "co_visits": co_visits(events, now),
            "leg_stats": leg_stats(legs), "place_peak": place_peak(events)}


def run(store: EventStore, now: Optional[datetime] = None) -> dict:
    """Recompute every learning table from the store and log the run. Returns {rows, took_ms, events, ...}."""

    started = time.perf_counter()
    now = now or local_now()
    events, legs = store.list_events(), store.list_legs()
    tables = compute(events, legs, now)
    took_ms = int(round((time.perf_counter() - started) * 1000))
    result = {"ran_at": now.replace(microsecond=0).isoformat(), "took_ms": took_ms,
              "rows": {name: len(rows) for name, rows in tables.items()}, "events": len(events),
              "simulated_events": sum(1 for e in events if e.get("simulated"))}
    store.replace_stats(tables, result)
    return result


def summary(store: EventStore) -> dict:
    """{trips, events, simulated_share, last_run}: what the learning engine has seen so far."""

    events = store.list_events()
    trips = {e["itinerary_id"] for e in events if e.get("itinerary_id")}
    simulated = sum(1 for e in events if e.get("simulated"))
    return {"trips": len(trips), "events": len(events),
            "simulated_share": round(simulated / len(events), 4) if events else 0.0, "last_run": store.last_run()}


def main(argv: Optional[list[str]] = None) -> int:
    from backend.app.config import get_settings  # noqa: F401  (loads .env)

    store = make_event_store((os.getenv("ITINERARY_STORE") or "memory").strip().lower(), os.getenv("DATABASE_URL"))
    result = run(store)
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
