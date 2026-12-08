"""Two more delay triggers (Task Guide 2 v3, section 5E; T9).

Closing soon: a planned stop whose predicted arrival (planned arrival + how far behind the traveller is now) falls
within CLOSING_SOON_MINUTES of its closing time. Delay impact, medium.

Predicted delay: the traveller's position (runtime.positions(): the simulator traveller in sim mode; the phone in live
mode, a stub that returns None until /live is merged) says minutes_behind, rising over the last two readings, and the
ETA at the next stop is after it closes. Delay impact, high, raised before the stop is missed; the proposal shifts
the rest of the day by the minutes behind. No position means no impact.

Opening hours come from the conditions metas (snapshot.metas). Kept out of impact.py like the traffic trigger.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional

from ..scheduling.models import VisitStatus
from . import config
from .impact import ConditionSnapshot, Impact
from .traffic import closing_time


@dataclass
class PredictedDelayImpact(Impact):
    """A delay predicted from the traveller's position; `delay` is the shift to propose ({day, minutes, from_time})."""

    delay: Optional[dict] = None


def _ahead(itinerary):
    for day, route in sorted(itinerary.daily_routes.items()):
        for visit in route.visits:
            if visit.status not in (VisitStatus.COMPLETED, VisitStatus.SKIPPED):
                yield day, visit


def closing_soon(itinerary, snapshot: ConditionSnapshot, now: datetime, horizon: datetime,
                 minutes_behind: int = 0) -> list[Impact]:
    """Stops arriving within CLOSING_SOON_MINUTES of closing. The traveller's lateness counts only for today."""

    limit = timedelta(minutes=config.CLOSING_SOON_MINUTES)
    out = []

    for day, visit in _ahead(itinerary):
        if not now <= visit.arrival_time < horizon:
            continue

        late = minutes_behind if visit.arrival_time.date() == now.date() else 0
        predicted = visit.arrival_time + timedelta(minutes=late)
        closes = closing_time(snapshot.metas.get(visit.poi.id), visit.arrival_time)

        if closes is None or predicted > closes or closes - predicted > limit:
            continue

        left = int((closes - predicted).total_seconds() // 60)
        name = visit.poi.name or visit.poi.id
        detail = f"Arriving {predicted:%H:%M}, {left} min before {name} closes at {closes:%H:%M}"
        out.append(Impact("delay", visit.poi.id, day, "medium", detail, (predicted, closes), visit.poi.name))

    return out


def rising(readings: list[dict]) -> bool:
    """minutes_behind present in the last two readings and higher in the newer one."""

    if len(readings) < 2:
        return False

    before, last = readings[-2].get("minutes_behind"), readings[-1].get("minutes_behind")
    return before is not None and last is not None and last > before


def predicted_delay(itinerary, snapshot: ConditionSnapshot, readings: list[dict], now: datetime) -> list[Impact]:
    if not rising(readings):
        return []

    last = readings[-1]
    behind = int(round(last["minutes_behind"]))
    target = last.get("next_poi_id")
    found = next(((d, v) for d, v in _ahead(itinerary) if v.poi.id == target), None)

    if found is None:
        return []

    day, visit = found
    eta = (datetime.fromisoformat(last["eta_next"]).replace(tzinfo=None) if last.get("eta_next")
           else visit.arrival_time + timedelta(minutes=behind))
    closes = closing_time(snapshot.metas.get(visit.poi.id), visit.arrival_time)

    if closes is None or eta <= closes:
        return []

    name = visit.poi.name or visit.poi.id
    detail = (f"Running {behind} min behind and falling further back: expected at {name} {eta:%H:%M}, "
              f"after it closes at {closes:%H:%M}")
    shift = {"day": day, "minutes": max(1, behind), "from_time": f"{now:%H:%M}"}
    return [PredictedDelayImpact("delay", visit.poi.id, day, "high", detail, (now, eta), visit.poi.name, delay=shift)]
