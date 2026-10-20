from langgraph.graph import StateGraph, END

from .state import AgentState
from .agents import impact_analyzer, constraint_generator
from .replanner import dummy_replanner
from .validator import validate_itinerary


def impact_decision(state):
    print("\n========== IMPACT DECISION ==========")

    if state["replanning_required"]:
        print("Decision: REPLAN")
        return "replan"

    print("Decision: CONTINUE")
    return "continue"


def validation_decision(state):
    print("\n========== VALIDATION DECISION ==========")

    if state["validation_result"].get("valid", False):
        print("Decision: VALID")
        return "valid"

    print("Decision: INVALID")
    return "invalid"


builder = StateGraph(AgentState)

builder.add_node("impact_analyzer", impact_analyzer)
builder.add_node("constraint_generator", constraint_generator)
builder.add_node("dummy_replanner", dummy_replanner)
builder.add_node("validator", validate_itinerary)

builder.set_entry_point("impact_analyzer")

builder.add_conditional_edges(
    "impact_analyzer",
    impact_decision,
    {
        "replan": "constraint_generator",
        "continue": END
    }
)

builder.add_edge(
    "constraint_generator",
    "dummy_replanner"
)

builder.add_edge(
    "dummy_replanner",
    "validator"
)

builder.add_conditional_edges(
    "validator",
    validation_decision,
    {
        "valid": END,
        "invalid": "constraint_generator"
    }
)

graph = builder.compile()