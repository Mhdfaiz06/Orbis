"""Offline unit tests for pure group-split-and-meet scheduling (`group_split.py`)."""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from datetime import datetime, time
from pathlib import Path

from backend.app.scheduling.group_split import MAX_WANTED, Subgroup, plan_split_and_meet
from backend.app.scheduling.models import Location, POI, TimeWindow


@dataclass
class W:
    start: time
    end: time


@dataclass
class P:
    id: str
    visit_duration_minutes: int
    opening_windows: list
    operating_days: set = field(default_factory=lambda: set(range(7)))
    closed_dates: set = field(default_factory=set)


D = datetime(2026, 12, 18, 9, 0)
E = datetime(2026, 12, 18, 19, 0)


def pois():
    return {
        "adv": P("adv", 90, [W(time(9), time(17))]),
        "tea": P("tea", 60, [W(time(9), time(17))]),
        "lunch": P("lunch", 60, [W(time(12), time(15))]),
        "closed": P("closed", 30, [W(time(9), time(9, 30))]),
    }


def tr(a, b):
    return 0 if a == b else 20


def test_feasible_two_groups():
    r = plan_split_and_meet(
        D,
        E,
        [Subgroup("a", ["x"], ["adv"]), Subgroup("b", ["y"], ["tea"])],
        ["lunch"],
        60,
        pois(),
        tr,
    )
    assert r.feasible and r.meet_poi_id == "lunch"
    assert r.meet_start >= datetime(2026, 12, 18, 12, 0)
    assert all(w >= 0 for w in r.waiting_minutes.values())


def test_unfit_place_reported_not_crash():
    r = plan_split_and_meet(
        D,
        E,
        [Subgroup("a", ["x"], ["adv", "closed"]), Subgroup("b", ["y"], ["tea"])],
        ["lunch"],
        60,
        pois(),
        tr,
    )
    assert r.feasible and any("closed" in v for v in r.violations)
    assert all(v.poi_id != "closed" for v in r.by_subgroup["a"])


def test_three_groups_and_no_meeting():
    r = plan_split_and_meet(
        D,
        E,
        [Subgroup("a", [], ["adv"]), Subgroup("b", [], ["tea"]), Subgroup("c", [], [])],
        ["lunch"],
        60,
        pois(),
        tr,
    )
    assert r.feasible and set(r.by_subgroup) == {"a", "b", "c"}
    r2 = plan_split_and_meet(
        D,
        datetime(2026, 12, 18, 11, 0),
        [Subgroup("a", [], ["adv"])],
        ["lunch"],
        60,
        pois(),
        tr,
    )
    assert not r2.feasible and r2.violations


def test_unknown_inputs():
    r = plan_split_and_meet(
        D,
        E,
        [Subgroup("a", [], ["nope"])],
        ["lunch"],
        60,
        pois(),
        tr,
    )
    assert r.feasible and any("unknown" in v for v in r.violations)
    assert not plan_split_and_meet(D, E, [], ["lunch"], 60, pois(), tr).feasible
    assert not plan_split_and_meet(D, E, [Subgroup("a", [], ["adv"])], ["missing"], 60, pois(), tr).feasible


def test_max_wanted_cap_and_meeting_tie_break():
    pool = {f"p{i}": P(f"p{i}", 30, [W(time(9), time(18))]) for i in range(MAX_WANTED + 2)}
    pool["m_slow"] = P("m_slow", 60, [W(time(14), time(18))])
    pool["m_fast"] = P("m_fast", 60, [W(time(12), time(18))])
    wanted = [f"p{i}" for i in range(MAX_WANTED + 1)]  # 7 places -> 7th exceeds MAX_WANTED

    r = plan_split_and_meet(
        D,
        E,
        [Subgroup("a", ["u1"], wanted), Subgroup("b", ["u2"], ["p7"])],
        ["m_slow", "m_fast"],
        60,
        pool,
        lambda a, b: 0 if a == b else 10,
        must_end_together=True,
    )
    assert r.feasible
    assert r.meet_poi_id == "m_fast"
    assert len(r.by_subgroup["a"]) == MAX_WANTED
    assert any("p6" in v for v in r.violations)


def _load_munnar_pois() -> tuple[dict[str, POI], dict[str, tuple[float, float]]]:
    """Load real Munnar POI records from data/munnar_pois.json or tracked Munnar/fixture fallback."""
    root = Path(__file__).resolve().parents[3]
    munnar_file = root / "data" / "munnar_pois.json"
    example_file = root / "docs" / "examples" / "plan_response_munnar_3day.json"
    fixture_file = root / "tests" / "fixtures" / "pois_fixture.json"

    rows: list[dict] = []
    if munnar_file.exists():
        rows = json.loads(munnar_file.read_text(encoding="utf-8"))
    elif example_file.exists():
        plan = json.loads(example_file.read_text(encoding="utf-8"))
        seen: set[str] = set()
        for day in plan["itinerary"]["days"]:
            for v in day["visits"]:
                if v["poi_id"] not in seen:
                    seen.add(v["poi_id"])
                    rows.append({
                        "poi_id": v["poi_id"],
                        "name": v["name"],
                        "latitude": v["lat"],
                        "longitude": v["lon"],
                        "visit_duration_minutes": v["stay_minutes"],
                    })
    else:
        rows = json.loads(fixture_file.read_text(encoding="utf-8"))

    poi_objs: dict[str, POI] = {}
    coords: dict[str, tuple[float, float]] = {"__start__": (10.0889, 77.0595)}
    for row in rows[:8]:
        pid = row["poi_id"]
        lat = float(row["latitude"])
        lon = float(row["longitude"])
        poi_objs[pid] = POI(
            id=pid,
            name=row["name"],
            location=Location(latitude=lat, longitude=lon),
            visit_duration_minutes=int(row.get("visit_duration_minutes", 60)),
            opening_windows=[TimeWindow(time(9, 0), time(17, 0))],
        )
        coords[pid] = (lat, lon)
    return poi_objs, coords


def test_real_munnar_places_split_and_meet():
    poi_objs, coords = _load_munnar_pois()
    ids = list(poi_objs)
    assert len(ids) >= 4

    def straight_line_minutes(a: str, b: str) -> int:
        if a == b:
            return 0
        lat1, lon1 = coords[a]
        lat2, lon2 = coords[b]
        dlat = math.radians(lat2 - lat1)
        dlon = math.radians(lon2 - lon1)
        h = (
            math.sin(dlat / 2) ** 2
            + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2) ** 2
        )
        km = 2 * 6371.0 * math.asin(math.sqrt(h)) * 1.4
        return max(1, math.ceil(km / 30.0 * 60))

    r = plan_split_and_meet(
        D,
        E,
        [
            Subgroup("nature", ["Alice", "Bob"], [ids[0], ids[1]]),
            Subgroup("culture", ["Cara"], [ids[2]]),
        ],
        [ids[3]],
        60,
        poi_objs,
        straight_line_minutes,
    )
    assert r.feasible
    assert r.meet_poi_id == ids[3]
    assert set(r.by_subgroup) == {"nature", "culture"}
    assert all(v.arrival < v.departure for visits in r.by_subgroup.values() for v in visits)
