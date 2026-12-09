"""The monitor as a LangGraph graph: ingest -> impact -> decide -> propose -> validate -> notify.

Ported from the standalone prototype by Lakshmi Krishna V R (origin/lakshmi-new, agentic_ai/graph.py). Her graph
looped validator -> constraint_generator without a limit; here validate sends the run back to propose at most
MONITOR_MAX_RETRIES times in total (each attempt uses the next scheduler seed), then ends with "no change" and a
warning. Every node emits a monitor.* span. The nodes only call MonitorService and impact functions, which are
unit-tested without LangGraph.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional, TypedDict

from langgraph.graph import END, START, StateGraph

from ..observability import span
from . import config
from .decision import score
from .impact import actionable, analyse, group_impacts, signature

COMPONENT = "monitor"


class MonitorState(TypedDict, total=False):
    itinerary_id: str
    now: datetime
    delay: Optional[dict]
    dry_run: bool              # build the proposal but do not store it (delay with commit:true)
    lookahead_hours: Optional[int]  # None: MONITOR_LOOKAHEAD_HOURS (the agent passes the whole trip)
    stored: Any
    snapshot: Any
    impacts: list
    groups: list
    signature: str
    decision: str              # propose | skip
    skip_reason: Optional[str]
    attempt: int
    candidate: Any
    problems: list[str]
    proposal: Optional[dict]
    score: Optional[dict]      # the decision score (benefit, cost, net, threshold, decision_reason)
    warnings: list[str]


def build_graph(service):
    def ingest(state: MonitorState) -> dict:
        with span("monitor.ingest", component=COMPONENT, input={"itinerary_id": state["itinerary_id"]}) as s:
            stored = service.repository.get(state["itinerary_id"])
            pending = service.refresh(state["itinerary_id"], state["now"])
            snapshot = service.snapshot(stored, state["now"], state.get("delay"), state.get("lookahead_hours"))
            s.output = {"version": stored.version, "weather": snapshot.forecast.label(),
                        "closures": len(snapshot.closures), "pending": len(pending), "delay": state.get("delay")}

        return {"stored": stored, "snapshot": snapshot, "warnings": list(snapshot.forecast.notes)}

    def impact(state: MonitorState) -> dict:
        with span("monitor.impact", component=COMPONENT, input={"now": state["now"].isoformat()}) as s:
            impacts = analyse(state["stored"].itinerary, state["snapshot"], state["now"])
            warnings = list(state.get("warnings", []))

            if state.get("delay"):
                impacts = [i for i in impacts if i.kind == "delay"]
            else:  # sim mode: traffic windows that break the plan become delay impacts (monitor/traffic.py)
                traffic, traffic_warnings = service.traffic_impacts(state["stored"], state["snapshot"], state["now"])
                triggered, trigger_warnings = service.trigger_impacts(state["stored"], state["snapshot"], state["now"])
                seen = {(i.kind, i.poi_id) for i in impacts + traffic}
                impacts += traffic + [i for i in triggered if (i.kind, i.poi_id) not in seen]
                warnings += traffic_warnings + trigger_warnings

            s.output = {"impacts": [{**i.as_dict(), "severity": i.severity} for i in impacts]}

        return {"impacts": impacts, "warnings": warnings}

    def decide(state: MonitorState) -> dict:
        with span("monitor.decide", component=COMPONENT) as s:
            chosen = state["impacts"] if state.get("delay") else actionable(state["impacts"])
            groups = group_impacts(chosen)
            sig = signature(groups) if groups else ""
            reason = None

            if not groups:
                reason = "no impact"
            elif not state.get("delay"):
                reason = service.skip_reason(state["itinerary_id"], sig, state["now"],
                                             sorted({i for g in groups for i in g.poi_ids}))

            decision = "skip" if reason else "propose"
            s.output = {"decision": decision, "reason": reason, "signature": sig}

        return {"groups": groups, "signature": sig, "decision": decision, "skip_reason": reason, "attempt": 0}

    def propose(state: MonitorState) -> dict:
        attempt = state.get("attempt", 0) + 1

        with span("monitor.propose", component=COMPONENT, input={"attempt": attempt, "signature": state["signature"]}) as s:
            candidate = service.propose(state["stored"], state["groups"], attempt, state.get("delay"), state["snapshot"])
            s.output = {"changes": candidate.changes, "delta": candidate.delta, "replan_traces": candidate.replan_traces}

        return {"candidate": candidate, "attempt": attempt}

    def validate(state: MonitorState) -> dict:
        with span("monitor.validate", component=COMPONENT, input={"attempt": state["attempt"]}) as s:
            problems = service.validate(state["candidate"], state["snapshot"], state["groups"], state["now"])
            s.output = {"valid": not problems, "problems": problems}

        return {"problems": problems}

    def notify(state: MonitorState) -> dict:
        warnings = list(state.get("warnings", []))
        proposal = None

        skip_reason = state.get("skip_reason")
        scored = None

        with span("monitor.notify", component=COMPONENT) as s:
            if state["decision"] == "propose" and not state.get("problems"):
                stored, groups, candidate = state["stored"], state["groups"], state["candidate"]

                if not state.get("delay"):  # a delay the traveller reported is answered, not scored
                    scored = score(groups, candidate.changes, state.get("snapshot"), stored,
                                   service.threshold_for).as_dict()

                if scored is not None and not scored["propose"]:
                    skip_reason = (f"not worth it: benefit {scored['benefit']:g} - cost {scored['cost']:g} "
                                   f"= {scored['net']:g} < {scored['threshold']:g}")
                    warnings.append(scored["decision_reason"])
                    service.remember_not_worth(state["itinerary_id"], stored.version, state["signature"],
                                               scored["kind"], scored)
                else:
                    proposal = service.make_proposal(stored, groups, candidate, state["signature"], state["now"],
                                                     service.region_names(stored.region), scored)

                    if not state.get("dry_run"):
                        service.save_proposal(proposal, state["now"])

                    warnings += candidate.warnings
            elif state["decision"] == "propose":
                warnings.append(
                    f"No change proposed: no valid replan after {state['attempt']} attempt(s) "
                    f"({'; '.join(state['problems'][:3])})."
                )

            s.output = {"proposal": proposal["id"] if proposal else None, "skip_reason": skip_reason,
                        "score": scored, "warnings": warnings}

        return {"proposal": proposal, "warnings": warnings, "skip_reason": skip_reason, "score": scored}

    def after_decide(state: MonitorState) -> str:
        return "propose" if state["decision"] == "propose" else "notify"

    def after_validate(state: MonitorState) -> str:
        if state["problems"] and state["attempt"] < config.max_retries():
            return "propose"

        return "notify"

    graph = StateGraph(MonitorState)

    for name, fn in (("ingest", ingest), ("impact", impact), ("decide", decide), ("propose", propose),
                     ("validate", validate), ("notify", notify)):
        graph.add_node(name, fn)

    graph.add_edge(START, "ingest")
    graph.add_edge("ingest", "impact")
    graph.add_edge("impact", "decide")
    graph.add_conditional_edges("decide", after_decide, {"propose": "propose", "notify": "notify"})
    graph.add_edge("propose", "validate")
    graph.add_conditional_edges("validate", after_validate, {"propose": "propose", "notify": "notify"})
    graph.add_edge("notify", END)
    return graph.compile()


def run_check(service, itinerary_id: str, now: datetime, delay: Optional[dict] = None,
              dry_run: bool = False, lookahead_hours: Optional[int] = None) -> MonitorState:
    graph = getattr(service, "_graph", None)

    if graph is None:
        graph = service._graph = build_graph(service)

    return graph.invoke({"itinerary_id": itinerary_id, "now": now, "delay": delay, "dry_run": dry_run,
                         "lookahead_hours": lookahead_hours})
