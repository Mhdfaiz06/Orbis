"""Split a day between subgroups and bring them together again at one meeting place.

Pure functions: no files, no network, no clock. `pois` maps id -> an object shaped
like `backend.app.scheduling.models.POI` (`id`, `visit_duration_minutes`,
`opening_windows` of `TimeWindow(start, end)`, `operating_days`, `closed_dates`).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from itertools import combinations, permutations
from typing import Callable, Optional

MAX_WANTED = 6  # per subgroup; 6! = 720 orders, fast enough
ORIGIN = "__start__"


@dataclass(frozen=True)
class Subgroup:
    id: str
    members: list[str]
    wanted_poi_ids: list[str]  # priority order: if not all fit, later ones are dropped first


@dataclass
class SplitVisit:
    poi_id: str
    arrival: datetime
    departure: datetime
    travel_minutes: int


@dataclass
class SplitPlan:
    feasible: bool
    meet_poi_id: Optional[str] = None
    meet_start: Optional[datetime] = None
    meet_end: Optional[datetime] = None
    by_subgroup: dict = field(default_factory=dict)
    waiting_minutes: dict = field(default_factory=dict)
    violations: list = field(default_factory=list)


def _open_from(poi, t: datetime) -> Optional[datetime]:
    """Earliest time >= t at which `poi` is open (waiting if needed), or None if closed that day."""
    d = t.date()
    if (t.weekday() not in poi.operating_days) or (d in poi.closed_dates):
        return None
    wins = poi.opening_windows or []
    if not wins:
        return t
    best = None
    for w in wins:
        s = datetime.combine(d, w.start)
        e = datetime.combine(d, w.end)
        cand = max(t, s)
        if cand <= e and (best is None or cand < best):
            best = cand
    return best


def _closes_at(poi, d: datetime) -> Optional[datetime]:
    wins = poi.opening_windows or []
    return max((datetime.combine(d.date(), w.end) for w in wins), default=None)


def _run(order, start_t, here, pois, travel):
    """Visit `order` from `here`; returns (visits, finish_time, finish_place) or None if infeasible."""
    t, visits = start_t, []
    for pid in order:
        p = pois[pid]
        tm = travel(here, pid)
        arr = _open_from(p, t + timedelta(minutes=tm))
        if arr is None:
            return None
        dep = arr + timedelta(minutes=p.visit_duration_minutes)
        closes = _closes_at(p, arr)
        if closes is not None and dep > closes:
            return None
        visits.append(SplitVisit(pid, arr, dep, tm))
        t, here = dep, pid
    return visits, t, here


def _best_route(wanted, start_t, origin, meet_id, pois, travel):
    """Largest subset of `wanted` (priority order kept) that fits, reaching `meet_id` earliest.

    Returns (visits, arrival_at_meet, dropped) or None if no valid sequence exists.
    """
    considered = wanted[:MAX_WANTED]
    overflow = wanted[MAX_WANTED:]
    for size in range(len(considered), -1, -1):
        best = None
        for subset in combinations(considered, size):
            for order in permutations(subset):
                r = _run(order, start_t, origin, pois, travel)
                if r is None:
                    continue
                visits, t, here = r
                arrive = t + timedelta(minutes=travel(here, meet_id))
                if best is None or arrive < best[1]:
                    dropped = [w for w in considered if w not in subset] + overflow
                    best = (visits, arrive, dropped)
        if best:
            return best
    return None


def plan_split_and_meet(
    day_start: datetime,
    day_end: datetime,
    subgroups: list[Subgroup],
    meet_candidates: list[str],
    meet_minutes: int,
    pois: dict,
    travel_minutes: Callable[[str, str], int],
    must_end_together: bool = False,
    origin_id: str = ORIGIN,
) -> SplitPlan:
    """Plan independent subgroup routes that converge at the best common meeting place."""
    if not subgroups:
        return SplitPlan(False, violations=["no subgroups given"])
    cands = [c for c in meet_candidates if c in pois]
    if not cands:
        return SplitPlan(False, violations=["no usable meeting place"])

    best: Optional[SplitPlan] = None
    best_key = None

    for m in cands:
        per, ok = {}, True
        for g in subgroups:
            unknown = [w for w in g.wanted_poi_ids if w not in pois]
            wanted = [w for w in g.wanted_poi_ids if w in pois]
            r = _best_route(wanted, day_start, origin_id, m, pois, travel_minutes)
            if r is None:
                ok = False
                break
            per[g.id] = (r, unknown)
        if not ok:
            continue

        ready = max(r[1] for r, _ in per.values())
        meet_start = _open_from(pois[m], ready)
        if meet_start is None:
            continue
        meet_end = meet_start + timedelta(minutes=meet_minutes)
        closes = _closes_at(pois[m], meet_start)
        if meet_end > day_end or (closes is not None and meet_end > closes):
            continue

        waits = {
            gid: int((meet_start - r[1]).total_seconds() // 60)
            for gid, (r, _) in per.items()
        }
        dropped = sum(len(r[2]) for r, _ in per.values())
        key = (dropped, sum(waits.values()), meet_start)
        if best_key is None or key < best_key:
            viol = []
            for gid, (r, unknown) in per.items():
                viol += [f"{gid}: '{w}' does not fit before the meeting" for w in r[2]]
                viol += [f"{gid}: unknown place '{w}'" for w in unknown]
            best_key = key
            best = SplitPlan(
                True,
                m,
                meet_start,
                meet_end,
                {gid: r[0] for gid, (r, _) in per.items()},
                waits,
                viol,
            )

    if best is None:
        return SplitPlan(
            False,
            violations=["no meeting place is open and reachable for every subgroup within the day"],
        )

    if must_end_together and any(
        v for v in best.by_subgroup.values() if v and v[-1].departure > best.meet_start
    ):
        best.feasible = False
        best.violations.append("a subgroup would still be busy when the meeting starts")

    return best
