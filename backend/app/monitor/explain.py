"""Proposal explanations: a deterministic text always; optional Gemini wording that may only restate it.

MONITOR_EXPLAIN=llm asks the recommender's Gemini client (same env) to reword the deterministic text. The reply
is rejected (and the deterministic text used) if it is not the expected JSON, names a place that is not part of
the proposal, or contains a number that is not in the facts.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Callable, Optional

from . import config
from .impact import ImpactGroup, window_text

logger = logging.getLogger(__name__)

MAX_CHARS = 400
_KIND_TEXT = {
    "rain": "Rain is forecast",
    "fog": "Low visibility is forecast",
    "closure": "A closure was reported",
    "delay": "You are running late",
    "peak": "It is usually busy",
}


def _names(names: list[str]) -> str:
    if len(names) <= 1:
        return "".join(names)

    return ", ".join(names[:-1]) + " and " + names[-1]


def deterministic(groups: list[ImpactGroup], changes: list[dict], delta: dict) -> str:
    """One or two sentences built only from the impacts, the changes and the delta."""

    parts = []

    for group in groups:
        names = _names([i.name or i.poi_id for i in group.impacts])
        lead = _KIND_TEXT.get(group.kind, "Conditions changed")

        if group.kind == "delay":
            parts.append(f"{group.impacts[0].detail}, which affects {names}.")
        elif group.kind == "closure":
            parts.append(f"{lead} at {names} ({group.impacts[0].detail}).")
        else:
            parts.append(f"{lead} {window_text(group.window)} on day {group.day}, over {names}.")

    impacted = {i.poi_id for g in groups for i in g.impacts}
    removed = [c["name"] for c in changes if c["action"] == "removed"]
    added = [c["name"] for c in changes if c["action"] == "added"]
    moved = [c for c in changes if c["action"] in ("moved", "retimed")]
    rescued = [f"{c['name']} to {c['to']}" for c in moved if c["poi_id"] in impacted and c.get("to")]
    plan = []

    if removed:
        plan.append(f"drop {_names(removed)}")

    if added:
        plan.append(f"add {_names(added)}")

    if rescued:
        plan.append(f"move {_names(rescued)}")
    elif moved and not (removed or added):
        plan.append(f"retime {_names([c['name'] for c in moved])}")

    if plan:
        minutes = int(delta.get("travel_minutes", 0))
        cost = int(round(delta.get("cost", 0)))
        extras = []

        if minutes:
            extras.append(f"{'+' if minutes > 0 else ''}{minutes} min driving")

        if cost:
            extras.append(f"{'+' if cost > 0 else '-'}₹{abs(cost)} entry fees")

        tail = f" ({', '.join(extras)})" if extras else ""
        parts.append(f"Suggested change: {', '.join(plan)}{tail}.")
    else:
        parts.append("No better arrangement was found; the plan stays as it is.")

    return " ".join(parts)


def _numbers(text: str) -> set[str]:
    return set(re.findall(r"\d+", text))


def validate_wording(reply: str, facts: str, allowed_names: set[str], all_names: set[str]) -> Optional[str]:
    """The reason the reply is rejected, or None if it only restates the facts."""

    try:
        data = json.loads(reply)
    except (json.JSONDecodeError, TypeError):
        return "not JSON"

    text = data.get("explanation") if isinstance(data, dict) else None

    if not isinstance(text, str) or not text.strip():
        return "missing 'explanation'"

    if len(text) > MAX_CHARS:
        return f"longer than {MAX_CHARS} characters"

    lowered = text.lower()
    strangers = sorted(n for n in all_names - allowed_names if n and n.lower() in lowered and not any(
        n.lower() in a.lower() for a in allowed_names))

    if strangers:
        return f"mentions places not in the proposal: {', '.join(strangers[:3])}"

    extra = _numbers(text) - _numbers(facts)

    if extra:
        return f"numbers not in the facts: {', '.join(sorted(extra))}"

    return None


def explain(groups: list[ImpactGroup], changes: list[dict], delta: dict, *, all_names: set[str],
            llm: Optional[Callable[[str], str]] = None, mode: Optional[str] = None) -> tuple[str, str, Optional[str]]:
    """(explanation, explanation_source, rejection reason or None)."""

    facts = deterministic(groups, changes, delta)

    if (mode or config.explain_mode()) != "llm":
        return facts, "deterministic", None

    allowed = {i.name for g in groups for i in g.impacts} | {c["name"] for c in changes}
    prompt = (
        "Reword this travel-plan update for the traveller in one or two friendly sentences. Use only these facts; "
        "do not add places, times, numbers or advice. Reply as JSON: {\"explanation\": \"...\"}.\n"
        f"Facts: {facts}"
    )

    if llm is None:
        from recommender.recommendation import call_llm

        llm = call_llm

    try:
        reply = llm(prompt)
    except Exception as e:  # the deterministic text is the documented fallback; the failure is logged and returned
        logger.warning("Explanation wording failed (%s: %s); using the deterministic text.", type(e).__name__, e)
        return facts, "deterministic", f"{type(e).__name__}: {e}"

    rejected = validate_wording(reply, facts, allowed, all_names)

    if rejected:
        logger.warning("Explanation wording rejected (%s); using the deterministic text.", rejected)
        return facts, "deterministic", rejected

    return json.loads(reply)["explanation"].strip(), "llm", None
