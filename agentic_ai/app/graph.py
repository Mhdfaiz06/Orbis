"""The environmental-update agent as a LangGraph graph.

Topology from the prototype by Lakshmi Krishna V R (origin/lakshmi-new, agentic_ai/app/graph.py):

    impact_analyzer -> constraint_generator -> apply_constraints -> (replan?) -> replanner -> validator -> notify

Changes from the prototype:
- constraints are generated and applied even when no stop is hit, so a closed place is not swapped in later;
- "no impact" ends the run after the constraints are applied (her `continue -> END`);
- her `validator -> constraint_generator` loop had no limit. Retries now happen inside the replanner (the monitor
  tries the next scheduler seed up to MONITOR_MAX_RETRIES times); a plan the validator still rejects ends the run as
  `rejected` and is not stored (CLAUDE.md: reject, don't repair silently);
- notify stores a valid proposal. It is consent-gated: the itinerary changes only when the user accepts it
  (POST /api/proposals/{id}/accept, or the dashboard banner).

Every node is an `agent.*` span inside the request's trace, so the Pipeline page shows the run.
"""

from __future__ import annotations

from functools import partial
from typing import Callable

from langgraph.graph import END, START, StateGraph

from backend.app.monitor.service import MonitorService
from backend.app.observability import span

from .agents import constraint_generator, impact_analyzer
from .replanner import apply_constraints, replanner
from .state import AgentState
from .validator import validate_itinerary

COMPONENT = "agent"

# (node name, span stage) in run order; the dashboard's stage labels use the same stages
NODES = (
    ("impact_analyzer", "agent.impact"),
    ("constraint_generator", "agent.constraints"),
    ("apply_constraints", "agent.apply"),
    ("replanner", "agent.replan"),
    ("validator", "agent.validate"),
    ("notify", "agent.notify"),
)


def _traced(stage: str, fn: Callable[[AgentState], AgentState], keys: tuple[str, ...]):
    def node(state: AgentState) -> AgentState:
        with span(stage, component=COMPONENT, input={"trip_id": state["trip_id"]}) as s:
            out = fn(state)
            s.output = {k: out.get(k) for k in keys if k in out}

        return out

    return node


def notify(monitor: MonitorService, state: AgentState) -> AgentState:
    proposal = state.get("proposal")
    result = state.get("validation_result") or {}
    warnings = list(state.get("warnings", [])) + list(result.get("warnings", []))

    if state.get("status") != "proposed":
        return {"warnings": warnings}

    if not result.get("valid"):
        return {"status": "rejected", "proposal": None, "updated_itinerary": state["itinerary"],
                "reason": "The replan failed the agent's check: " + "; ".join(result.get("errors", [])[:3]),
                "warnings": warnings}

    monitor.save_proposal(proposal, state["now"])
    return {"warnings": warnings, "reason": proposal["reason"]}


def impact_decision(state: AgentState) -> str:
    return "replan" if state["replanning_required"] else "continue"


def build_graph(monitor: MonitorService):
    builder = StateGraph(AgentState)

    builder.add_node("impact_analyzer", _traced("agent.impact", impact_analyzer,
                                                ("impact_detected", "affected_activities", "replanning_required")))
    builder.add_node("constraint_generator", _traced("agent.constraints", constraint_generator, ("constraints",)))
    builder.add_node("apply_constraints", _traced("agent.apply", partial(apply_constraints, monitor), ("applied",)))
    builder.add_node("replanner", _traced("agent.replan", partial(replanner, monitor), ("status", "reason")))
    builder.add_node("validator", _traced("agent.validate", partial(validate_itinerary, monitor), ("validation_result",)))
    builder.add_node("notify", _traced("agent.notify", partial(notify, monitor), ("status", "reason", "warnings")))

    builder.add_edge(START, "impact_analyzer")
    builder.add_edge("impact_analyzer", "constraint_generator")
    builder.add_edge("constraint_generator", "apply_constraints")
    builder.add_conditional_edges("apply_constraints", impact_decision, {"replan": "replanner", "continue": END})
    builder.add_edge("replanner", "validator")
    builder.add_edge("validator", "notify")  # notify stores a valid plan and turns an invalid one into "rejected"
    builder.add_edge("notify", END)
    return builder.compile()


def run_update(monitor: MonitorService, initial: AgentState) -> AgentState:
    graph = getattr(monitor, "_agent_graph", None)

    if graph is None:
        graph = monitor._agent_graph = build_graph(monitor)

    return graph.invoke(initial)
