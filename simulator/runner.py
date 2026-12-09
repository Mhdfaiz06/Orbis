"""Scenario runner: loads a YAML scenario and applies it to a World directly.

Step times ("HH:MM") are on the virtual clock's current day, plus an optional day_offset.
"""

from __future__ import annotations

from datetime import datetime, time, timedelta
from pathlib import Path
from typing import Optional

import yaml

from .world import World

SCENARIO_DIR = Path(__file__).parent / "scenarios"
DEFAULT_ITINERARY = "demo"


class ScenarioNotFound(KeyError):
    pass


def list_scenarios() -> list[dict]:
    out = []
    for p in sorted(SCENARIO_DIR.glob("*.yaml")):
        data = _load(p)
        out.append({"name": p.stem, "description": data.get("description", "")})
    return out


def load_scenario(name: str) -> dict:
    if not name.replace("_", "").isalnum():
        raise ScenarioNotFound(name)
    path = SCENARIO_DIR / f"{name}.yaml"
    if not path.is_file():
        raise ScenarioNotFound(name)
    return _load(path)


def run_scenario(world: World, name: str, itinerary_id: Optional[str] = None) -> dict:
    scenario = load_scenario(name)
    itinerary_id = itinerary_id or DEFAULT_ITINERARY
    applied = []
    with world.lock:
        world._record("scenario", f"scenario {name} started", name=name)
        for step in scenario.get("steps", []):
            applied.append(_apply(world, dict(step), itinerary_id))
    return {"name": name, "steps": applied}


def _apply(world: World, step: dict, itinerary_id: str) -> str:
    action = step.pop("action")
    day = world.clock.now().date() + timedelta(days=int(step.pop("day_offset", 0)))

    def at(hhmm: str) -> datetime:
        return datetime.combine(day, time.fromisoformat(str(hhmm)))

    if action == "clock":
        world.set_clock(now=at(step["time"]).isoformat() if "time" in step else None,
                        speed=step.get("speed"), paused=step.get("paused"))
    elif action == "weather":
        world.add_weather(day, step["from"], step["to"], step["condition"])
    elif action == "traffic":
        world.add_traffic(at(step["from"]), at(step["to"]), step["factor"])
    elif action == "closure":
        world.add_closure(step["poi_id"], at(step["from"]), at(step["to"]), step.get("reason", ""))
    elif action == "crowd":
        world.add_crowd(step["poi_id"], at(step["from"]), at(step["to"]), step["level"])
    elif action == "traveller":
        world.start_traveller(step.get("itinerary_id", itinerary_id), step.get("style", "punctual"),
                              step.get("stops"))
    else:
        raise ValueError(f"unknown scenario action: {action}")
    return action


def _load(path: Path) -> dict:
    with path.open(encoding="utf-8") as f:
        return yaml.safe_load(f) or {}
