"""The agent's own check of the replanned itinerary, before anything is stored.

Ported from the prototype by Lakshmi Krishna V R (origin/lakshmi-new, agentic_ai/app/validator.py), which failed the
plan if a stop sat at a closed location. Kept, by poi_id and time, and extended: every stop must be a verified place of
the region, the scheduler must report no violations, and a stop the user locked or added must not have been dropped.
Rain left on a stop is a warning, not an error: a locked outdoor stop stays where the user put it.
"""

from __future__ import annotations

from datetime import datetime

from backend.app.monitor.service import MonitorService

from .state import AgentState


def _window(activity: dict) -> tuple[datetime, datetime]:
    return (datetime.fromisoformat(f"{activity['date']}T{activity['start_time']}"),
            datetime.fromisoformat(f"{activity['date']}T{activity['end_time']}"))


def validate_itinerary(monitor: MonitorService, state: AgentState) -> AgentState:
    updated = state["updated_itinerary"]
    proposal = state.get("proposal")
    resolved = state["resolved"]
    errors: list[str] = []
    warnings: list[str] = []

    verified = {row["poi_id"] for row in monitor.planner._load_pois(updated["region"])}
    closures = list(resolved["closures"]) + [
        {"poi_id": c["poi_id"], "from": datetime.fromisoformat(c["from_ts"]).replace(tzinfo=None),
         "to": datetime.fromisoformat(c["to_ts"]).replace(tzinfo=None), "name": c["poi_id"]}
        for c in monitor.store.list_closures(updated["region"])
    ]

    for activity in updated["activities"]:
        start, end = _window(activity)

        if activity["id"] not in verified:
            errors.append(f"{activity['name']} ({activity['id']}) is not a verified place.")

        if any(c["poi_id"] == activity["id"] and c["from"] < end and start < c["to"] for c in closures):
            errors.append(f"{activity['name']} is closed at {activity['start_time']} on day {activity['day']}.")

        wet = activity["type"] == "outdoor" and any(
            datetime.combine(d, a) < end and start < datetime.combine(d, b)
            for d, windows in resolved["rain"].items() for a, b in windows)

        if wet:
            warnings.append(f"{activity['name']} stays outdoors in the reported rain (it was kept by you or "
                            f"no indoor option fitted).")

    if proposal is not None:
        preview = monitor.preview_of(proposal)
        errors += [f"Scheduler: {v}" for v in preview.violations]

        kept = {a["id"] for a in updated["activities"]}
        closed = {c["poi_id"] for c in closures}

        for activity in state["itinerary"]["activities"]:
            if activity["added_by"] == "user" and activity["id"] not in kept and activity["id"] not in closed:
                errors.append(f"{activity['name']} was added by you and must not be dropped.")

    return {"validation_result": {"valid": not errors, "errors": errors, "warnings": warnings}}
