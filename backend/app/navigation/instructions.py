"""Instruction text for OSRM route steps (https://project-osrm.org/docs/v5.24.0/api/#stepmaneuver-object).

OSRM returns a maneuver `type` (depart, turn, new name, continue, merge, on ramp, off ramp, fork, end of road,
roundabout, rotary, roundabout turn, exit roundabout, exit rotary, notification, arrive), an optional `modifier`
(uturn, sharp right, right, slight right, straight, slight left, left, sharp left), the road `name` (may be empty) and
`ref`, `exit` for roundabouts and `bearing_after`. We turn these into one short English sentence. Plain and short
for a phone banner and speech.
"""

from __future__ import annotations

from typing import Optional

COMPASS = ["north", "northeast", "east", "southeast", "south", "southwest", "west", "northwest"]

ORDINALS = {1: "first", 2: "second", 3: "third", 4: "fourth", 5: "fifth", 6: "sixth", 7: "seventh", 8: "eighth"}


def compass(bearing: Optional[float]) -> Optional[str]:
    if bearing is None:
        return None
    return COMPASS[int(((bearing % 360) + 22.5) // 45) % 8]


def road(name: str = "", ref: str = "") -> str:
    """The road as people say it: "MG Road", "NH85", "Munnar Road (SH17)", or "" when unnamed."""
    name, ref = (name or "").strip(), (ref or "").strip()
    if name and ref and ref not in name:
        return f"{name} ({ref})"
    return name or ref


def _onto(where: str) -> str:
    return f" onto {where}" if where else ""


def _side(modifier: str) -> str:
    return "left" if "left" in modifier else "right" if "right" in modifier else ""


def instruction(step: dict, destination: Optional[str] = None) -> str:
    """One sentence for an OSRM step dict: {"maneuver": {type, modifier, exit, bearing_after}, "name", "ref"}."""
    m = step.get("maneuver") or {}
    kind = m.get("type") or "turn"
    mod = (m.get("modifier") or "").strip()
    where = road(step.get("name", ""), step.get("ref", ""))

    if kind == "depart":
        heading = compass(m.get("bearing_after"))
        return f"Head {heading}{_onto(where).replace(' onto ', ' on ')}" if heading else f"Start{_onto(where).replace(' onto ', ' on ')}"
    if kind == "arrive":
        side = _side(mod)
        place = destination or "your stop"
        return f"Arrive at {place}" + (f", on the {side}" if side else "")
    if mod == "uturn" and kind in ("turn", "continue", "end of road", "new name", "notification"):
        return f"Make a U-turn{_onto(where)}"
    if kind in ("roundabout", "rotary"):
        n = m.get("exit")
        nth = ORDINALS.get(n, f"{n}th") if n else None
        return f"At the roundabout, take the {nth} exit{_onto(where)}" if nth else f"Enter the roundabout{_onto(where)}"
    if kind == "roundabout turn":
        return f"At the roundabout, turn {mod or 'ahead'}{_onto(where)}"
    if kind in ("exit roundabout", "exit rotary"):
        return f"Exit the roundabout{_onto(where)}"
    if kind == "merge":
        side = _side(mod)
        return f"Merge{' ' + side if side else ''}{_onto(where)}"
    if kind == "on ramp":
        side = _side(mod)
        return f"Take the ramp{' on the ' + side if side else ''}{_onto(where)}"
    if kind == "off ramp":
        side = _side(mod)
        return f"Take the exit{' on the ' + side if side else ''}{_onto(where)}"
    if kind == "fork":
        side = _side(mod)
        return f"Keep {side or 'straight'} at the fork{_onto(where)}"
    if kind == "end of road":
        return f"At the end of the road, turn {_side(mod) or mod or 'ahead'}{_onto(where)}"
    if kind in ("new name", "notification") or (kind == "continue" and mod in ("", "straight")):
        return f"Continue{_onto(where)}" if where else "Continue straight"
    if kind == "continue":
        return f"Keep {mod}{_onto(where)}" if mod.startswith("slight") else f"Continue {mod}{_onto(where)}"
    # turn (and any type OSRM adds later)
    if mod in ("", "straight"):
        return f"Go straight{_onto(where)}"
    return f"Turn {mod}{_onto(where)}"


def step_out(step: dict, destination: Optional[str] = None, simplify=None) -> dict:
    """The stored shape of one step: what the app's banner, speech and snapping need."""
    m = step.get("maneuver") or {}
    coords = (step.get("geometry") or {}).get("coordinates") or []
    if simplify is not None and len(coords) > 2:
        coords = simplify(coords)
    return {
        "type": m.get("type") or "turn",
        "modifier": m.get("modifier"),
        "name": road(step.get("name", ""), step.get("ref", "")),
        "exit": m.get("exit"),
        "distance_m": round(float(step.get("distance") or 0.0), 1),
        "duration_s": round(float(step.get("duration") or 0.0), 1),
        "location": [round(c, 6) for c in (m.get("location") or [])],
        "bearing_after": m.get("bearing_after"),
        "geometry": {"type": "LineString", "coordinates": [[round(x, 6), round(y, 6)] for x, y in coords]},
        "instruction": instruction(step, destination),
    }
