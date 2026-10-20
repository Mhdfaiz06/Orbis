from typing import TypedDict, Dict, List, Any


class AgentState(TypedDict):
    trip_id: str

    itinerary: Dict[str, Any]

    environmental_data: Dict[str, Any]

    impact_detected: bool

    affected_activities: List[str]

    constraints: List[Dict[str, Any]]

    updated_itinerary: Dict[str, Any]

    validation_result: Dict[str, Any]

    replanning_required: bool