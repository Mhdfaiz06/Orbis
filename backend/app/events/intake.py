"""Checking and normalising POST /api/events items. Pure functions: no store, no request."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Optional

from ..monitor.config import IST
from .store import EVENT_TYPES

MAX_EVENTS = 50
KNOWN_FIELDS = ("install_id", "type", "itinerary_id", "poi_key", "ts", "simulated")


class InvalidEvent(ValueError):
    pass


@dataclass
class Intake:
    events: list[dict] = field(default_factory=list)
    legs: list[dict] = field(default_factory=list)
    skipped: list[dict] = field(default_factory=list)  # {index, reason}

    @property
    def unknown_types(self) -> int:
        return sum(1 for s in self.skipped if s["reason"].startswith("unknown type"))


def _time(value: Any, name: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise InvalidEvent(f"{name} must be an ISO date-time string")

    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as e:
        raise InvalidEvent(f"{name} is not an ISO date-time: {value!r}") from e

    if parsed.tzinfo is not None:  # stored as Kerala local time, like the rest of the backend
        parsed = parsed.astimezone(IST).replace(tzinfo=None)

    return parsed.replace(microsecond=0)


def _text(item: dict, name: str, required: bool = False) -> Optional[str]:
    value = item.get(name)

    if value is None and not required:
        return None

    if not isinstance(value, str) or not value.strip():
        raise InvalidEvent(f"{name} must be a non-empty string")

    return value.strip()


def _number(value: Any, name: str, required: bool = True) -> Optional[float]:
    if value is None and not required:
        return None

    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        raise InvalidEvent(f"{name} must be a non-negative number")

    return float(value)


def normalise(item: Any, simulated_default: bool) -> tuple[dict, Optional[dict]]:
    """(event, leg observation or None) for one item; raises InvalidEvent."""

    if not isinstance(item, dict):
        raise InvalidEvent("an event must be an object")

    kind = item.get("type")

    if kind not in EVENT_TYPES:
        raise InvalidEvent(f"unknown type {kind!r}")

    simulated = item.get("simulated", simulated_default)

    if not isinstance(simulated, bool):
        raise InvalidEvent("simulated must be true or false")

    payload = {k: v for k, v in item.items() if k not in KNOWN_FIELDS and k != "payload"}

    if isinstance(item.get("payload"), dict):
        payload = {**item["payload"], **payload}

    ts = _time(item.get("ts"), "ts")
    event = {"install_id": _text(item, "install_id", required=True), "type": kind,
             "itinerary_id": _text(item, "itinerary_id"), "poi_key": _text(item, "poi_key"),
             "ts": ts.isoformat(), "payload": payload, "simulated": simulated}

    if kind != "leg_completed":
        return event, None

    from_poi, to_poi = payload.get("from_poi"), payload.get("to_poi") or event["poi_key"]

    if not isinstance(from_poi, str) or not from_poi or not isinstance(to_poi, str) or not to_poi:
        raise InvalidEvent("leg_completed needs from_poi and to_poi (or poi_key)")

    minutes = _number(payload.get("minutes"), "minutes")
    routing = _number(payload.get("routing_minutes"), "routing_minutes", required=False)
    depart = _time(payload["depart_ts"], "depart_ts") if payload.get("depart_ts") else ts - timedelta(minutes=minutes)
    leg = {"install_id": event["install_id"], "from_poi": from_poi, "to_poi": to_poi, "depart_ts": depart.isoformat(),
           "minutes": minutes, "routing_minutes": routing, "simulated": simulated}
    return event, leg


def take(items: list, simulated_default: bool) -> Intake:
    """Valid items become events (and leg observations); the rest are skipped with a reason, never stored."""

    out = Intake()

    for index, item in enumerate(items):
        try:
            event, leg = normalise(item, simulated_default)
        except InvalidEvent as e:
            out.skipped.append({"index": index, "reason": str(e)})
            continue

        out.events.append(event)

        if leg is not None:
            out.legs.append(leg)

    return out
