"""The scored decision step (Task Guide 2 v3, section 5B).

After propose produces a valid candidate:

    benefit B = sum_i  s_i * w_kind(i)          s: low 1, medium 2, high 3
                                                w: closure 3.0, rain 2.0 x rain probability, delay 1.5, fog 1.5, peak 0.5
    cost    C = a * moved + b * dropped + c * shift_minutes / 60      (a 0.5, b 1.0, c 0.5)

Propose when B - C >= T (MONITOR_THRESHOLD, default 1.0; T7 scales T per kind). A high-severity closure of a planned
stop always proposes. A candidate under the threshold is skipped as "not worth it" with its score, never silently.

shift_minutes is the largest single re-timing among the moved stops (how far the day is pushed), not the sum, so a
day where many stops slide a little is not punished more than one stop moved by hours.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Callable, Optional

from ..scheduling.models import VisitStatus
from . import config
from .impact import ConditionSnapshot, Impact, ImpactGroup


@dataclass
class Score:
    benefit: float
    cost: float
    threshold: float
    propose: bool
    decision_reason: str
    kind: str
    terms: dict = field(default_factory=dict)

    @property
    def net(self) -> float:
        return round(self.benefit - self.cost, 2)

    def as_dict(self) -> dict:
        return {"benefit": self.benefit, "cost": self.cost, "net": self.net, "threshold": self.threshold,
                "propose": self.propose, "decision_reason": self.decision_reason, "kind": self.kind, **self.terms}


def rain_probability(impact: Impact, snapshot: Optional[ConditionSnapshot]) -> float:
    """Highest chance of rain (0..1) over the impact's window; 1.0 when only an amount is known."""

    if snapshot is None:
        return 1.0

    start, end = impact.window
    hours = [h for h in snapshot.forecast.hours if h.at < end and start < h.at + timedelta(hours=1)]
    pops = [h.pop for h in hours if h.pop is not None]

    if pops:
        return min(1.0, max(pops) / 100)

    return 1.0


def benefit_of(impacts: list[Impact], snapshot: Optional[ConditionSnapshot]) -> float:
    total = 0.0

    for i in impacts:
        weight = config.KIND_WEIGHTS.get(i.kind, 1.0)

        if i.kind == "rain":
            weight *= rain_probability(i, snapshot)

        total += config.SEVERITY_POINTS.get(i.severity, 1) * weight

    return round(total, 2)


def _minutes(hhmm: Optional[str]) -> Optional[int]:
    if not hhmm:
        return None
    h, m = str(hhmm)[:5].split(":")
    return int(h) * 60 + int(m)


def cost_terms(changes: list[dict]) -> dict:
    moved = [c for c in changes if c.get("action") == "moved"]
    added = {c.get("poi_id") for c in changes if c.get("action") == "added"}
    dropped = [c for c in changes if c.get("action") == "removed" and c.get("poi_id") not in added]
    shifts = [abs(_minutes(c.get("to")) - _minutes(c.get("from"))) for c in moved
              if _minutes(c.get("to")) is not None and _minutes(c.get("from")) is not None]
    return {"moved": len(moved), "dropped": len(dropped), "shift_minutes": max(shifts, default=0)}


def cost_of(terms: dict) -> float:
    return round(config.COST_MOVED * terms["moved"] + config.COST_DROPPED * terms["dropped"]
                 + config.COST_SHIFT_PER_HOUR * terms["shift_minutes"] / 60, 2)


def planned_ids(stored) -> set[str]:
    """Stops still ahead in the plan (not completed or skipped)."""

    return {v.poi.id for r in stored.itinerary.daily_routes.values() for v in r.visits
            if v.status not in (VisitStatus.COMPLETED, VisitStatus.SKIPPED)}


def score(groups: list[ImpactGroup], changes: list[dict], snapshot: Optional[ConditionSnapshot], stored,
          threshold_for: Optional[Callable[[str], float]] = None) -> Score:
    impacts = [i for g in groups for i in g.impacts]
    kind = groups[0].kind if groups else "none"
    threshold = round((threshold_for or (lambda _k: config.decision_threshold()))(kind), 2)
    benefit = benefit_of(impacts, snapshot)
    terms = cost_terms(changes)
    cost = cost_of(terms)
    net = round(benefit - cost, 2)
    planned = planned_ids(stored)
    closure = next((i for i in impacts if i.kind == "closure" and i.severity == "high" and i.poi_id in planned), None)

    if closure is not None:
        reason = (f"{closure.name or closure.poi_id} is closed during its planned visit; a closure of a planned stop "
                  f"is always proposed (benefit {benefit:g}, cost {cost:g}).")
        return Score(benefit, cost, threshold, True, reason, kind, terms)

    worth = net >= threshold
    what = _what(impacts, snapshot)
    change = f"{terms['moved']} moved, {terms['dropped']} dropped, up to {terms['shift_minutes']} min shift"

    if worth:
        reason = f"{what} outweighs the change ({change}): benefit {benefit:g} - cost {cost:g} = {net:g} >= {threshold:g}."
    else:
        reason = f"Not worth it: {what} does not justify the change ({change}): {benefit:g} - {cost:g} = {net:g} < {threshold:g}."

    return Score(benefit, cost, threshold, worth, reason, kind, terms)


def _what(impacts: list[Impact], snapshot: Optional[ConditionSnapshot]) -> str:
    if not impacts:
        return "nothing"

    kinds = sorted({i.kind for i in impacts})
    stops = len({i.poi_id for i in impacts})
    noun = " and ".join({"rain": "rain", "closure": "a closure", "fog": "fog", "peak": "crowds",
                         "delay": "a delay"}.get(k, k) for k in kinds)

    if "rain" in kinds:
        chance = max(rain_probability(i, snapshot) for i in impacts if i.kind == "rain")
        noun = noun.replace("rain", f"rain ({chance:.0%} chance)", 1)

    return f"{noun} at {stops} stop{'s' if stops != 1 else ''}"
