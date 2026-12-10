"""World events: every change to the simulated world is recorded as one of these."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

KINDS = (
    "clock",
    "weather",
    "traffic",
    "closure",
    "crowd",
    "vehicle",
    "event",
    "traveller",
    "scenario",
    "reset",
)


@dataclass(frozen=True)
class WorldEvent:
    kind: str
    message: str
    virtual_at: datetime
    real_at: datetime
    data: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.kind not in KINDS:
            raise ValueError(f"unknown event kind: {self.kind}")

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "message": self.message,
            "virtual_at": self.virtual_at.isoformat(timespec="seconds"),
            "real_at": self.real_at.isoformat(timespec="seconds"),
            "data": self.data,
        }


class EventLog:
    """Bounded, newest-last log of world events."""

    def __init__(self, limit: int = 500) -> None:
        self.limit = limit
        self._items: list[WorldEvent] = []

    def add(self, event: WorldEvent) -> WorldEvent:
        self._items.append(event)
        if len(self._items) > self.limit:
            del self._items[: len(self._items) - self.limit]
        return event

    def clear(self) -> None:
        self._items.clear()

    def items(self) -> list[WorldEvent]:
        return list(self._items)

    def __len__(self) -> int:
        return len(self._items)
