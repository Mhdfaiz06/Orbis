"""The agent's LangGraph state.

Kept from the prototype by Lakshmi Krishna V R (origin/lakshmi-new, agentic_ai/app/state.py): the same keys, so a
caller of the old /environmental-update endpoint gets the same shape back. Added: the itinerary version, the stored
proposal, a status and warnings. `trip_id` is an Orbis itinerary_id; `itinerary` is a read-only summary of its head
version (stops are "activities" with the poi_id as id), built from the stored itinerary, never from the request.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional, TypedDict


class AgentState(TypedDict, total=False):
    trip_id: str
    now: datetime

    itinerary: Dict[str, Any]
    environmental_data: Dict[str, Any]

    impact_detected: bool
    affected_activities: List[str]
    constraints: List[Dict[str, Any]]
    updated_itinerary: Dict[str, Any]
    validation_result: Dict[str, Any]
    replanning_required: bool

    # added for Orbis
    resolved: Dict[str, Any]          # closures/rain/delay resolved against verified places (agents.resolve_update)
    applied: Dict[str, Any]           # what apply_constraints registered with the monitor
    proposal: Optional[Dict[str, Any]]
    status: str                       # no_impact | proposed | already_proposed | rejected | no_change
    reason: Optional[str]
    warnings: List[str]
