"""Apply the constraints, then replan through the backend monitor.

The prototype by Lakshmi Krishna V R (origin/lakshmi-new, agentic_ai/app/replanner.py) removed the closed stops and
appended a hard-coded "Tea Garden Visit". That place was not from the verified list, which Orbis must never do. Here
the replan is the backend monitor's LangGraph check (`backend.app.monitor.graph.run_check`): the scheduler fills the
gap from the stored ranking of verified places, the monitor validates it and retries with the next seed up to
MONITOR_MAX_RETRIES times. The check runs as a dry run, so nothing is stored until this agent's validator passes.
"""

from __future__ import annotations

import math
from datetime import datetime

from backend.app.monitor.graph import run_check
from backend.app.monitor.service import MonitorService
from backend.app.observability import new_id

from .agents import CLOSURE_SOURCE, summarise, trip_span
from .state import AgentState


def _iso(value: datetime) -> str:
    return value.isoformat(timespec="minutes")


def apply_constraints(monitor: MonitorService, state: AgentState) -> AgentState:
    """Register closures, lift reopened ones, set reported rain. Repeating the same update adds nothing twice."""

    stored = monitor.repository.get(state["trip_id"])
    resolved = state["resolved"]
    existing = [c for c in monitor.store.list_closures(stored.region) if c.get("source") == CLOSURE_SOURCE]
    applied = {"closures_added": [], "closures_kept": [], "closures_lifted": [], "rain_days": []}

    for poi_id in resolved["reopen"]:
        for closure in existing:
            if closure["poi_id"] == poi_id:
                monitor.store.delete_closure(closure["id"])
                applied["closures_lifted"].append(closure["id"])

    existing = [c for c in existing if c["id"] not in applied["closures_lifted"]]

    for c in resolved["closures"]:
        same = next((e for e in existing if e["poi_id"] == c["poi_id"]
                     and datetime.fromisoformat(e["from_ts"]).replace(tzinfo=None) == c["from"]
                     and datetime.fromisoformat(e["to_ts"]).replace(tzinfo=None) == c["to"]), None)

        if same:
            applied["closures_kept"].append(same["id"])
            continue

        closure = {"id": f"c_{new_id()}", "region": stored.region, "poi_id": c["poi_id"], "from_ts": _iso(c["from"]),
                   "to_ts": _iso(c["to"]), "reason": c["reason"], "source": CLOSURE_SOURCE}
        monitor.store.add_closure(closure)
        applied["closures_added"].append(closure["id"])

    if resolved["rain"]:
        monitor.mock_rain = {**monitor.mock_rain, **resolved["rain"]}
        applied["rain_days"] = [d.isoformat() for d in sorted(resolved["rain"])]

    return {"applied": applied}


def lookahead_for(stored, now: datetime) -> int:
    """Hours from now to the end of the trip: the agent checks the whole remaining trip, not only the next day."""

    _, end = trip_span(stored)
    return max(1, math.ceil((end - now).total_seconds() / 3600))


def replanner(monitor: MonitorService, state: AgentState) -> AgentState:
    stored = monitor.repository.get(state["trip_id"])
    now = state["now"]
    result = run_check(monitor, state["trip_id"], now, delay=state["resolved"]["delay"], dry_run=True,
                       lookahead_hours=lookahead_for(stored, now))
    warnings = list(state.get("warnings", [])) + list(result.get("warnings", []))
    proposal = result.get("proposal")
    skip = result.get("skip_reason")

    if proposal is not None:
        return {"proposal": proposal, "status": "proposed", "warnings": warnings,
                "updated_itinerary": summarise(monitor.preview_of(proposal))}

    if skip == "already proposed":
        pending = [p for p in monitor.store.list_proposals(state["trip_id"], "pending")
                   if p["signature"] == result.get("signature")]

        if pending:
            return {"proposal": pending[0], "status": "already_proposed", "warnings": warnings,
                    "reason": "This change is already waiting for your answer.",
                    "updated_itinerary": summarise(monitor.preview_of(pending[0]))}

    if skip:
        reason = {"declined": "You declined this change earlier.",
                  "no impact": "The monitor found nothing left to change (the stop may be done or out of range).",
                  "already proposed": "This change was already accepted."}.get(skip, skip)
        return {"proposal": None, "status": "no_change", "reason": reason, "warnings": warnings,
                "updated_itinerary": state["itinerary"]}

    return {"proposal": None, "status": "rejected", "reason": "No valid replan was found.", "warnings": warnings,
            "updated_itinerary": state["itinerary"]}
