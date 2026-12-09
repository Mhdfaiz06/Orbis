"""Live tracking follows the runtime (decision C2 in docs/webapp/1_INTEGRATION_AND_BUILD.md).

Vinayak's LiveService takes a clock and a positions port and reads RUNTIME_MODE once from the environment, so a mode
switch through POST /api/mode never reached it. These adapters fix that without changing his service:
  RuntimeClock      now() is the runtime's time: the simulator's virtual clock in sim mode, real time in live.
  RuntimePositions  latest(): the simulator's traveller in sim mode (GET /sim/position), the phone's last post in live;
                    put(): stores the phone's position (only live mode accepts posts).
`bind_live(live, runtime)` installs them and keeps live.runtime_mode equal to the runtime's mode.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Optional

from ..traffic.ports import InMemoryPositions
from .sim import SimUnavailable

logger = logging.getLogger(__name__)


class RuntimeClock:
    def __init__(self, runtime) -> None:
        self._runtime = runtime

    def now(self) -> datetime:
        return self._runtime.now()


class RuntimePositions:
    def __init__(self, runtime, phone: Optional[InMemoryPositions] = None) -> None:
        self._runtime = runtime
        self._phone = phone or InMemoryPositions()

    def latest(self, itinerary_id: str) -> Optional[dict]:
        if not self._runtime.is_sim:
            return self._phone.latest(itinerary_id)
        try:
            p = self._runtime.positions().latest(itinerary_id)
        except SimUnavailable as e:
            logger.warning("Simulated position unavailable for %s: %s", itinerary_id, e)
            return None
        if not p or "lat" not in p or "lon" not in p:
            return None  # no simulated traveller follows this trip
        return {"lat": float(p["lat"]), "lon": float(p["lon"]), "ts": p.get("at"), "speed_kmh": None}

    def put(self, itinerary_id: str, position: dict) -> None:
        self._phone.put(itinerary_id, position)


def bind_live(live, runtime) -> None:
    live.clock = RuntimeClock(runtime)
    live.positions = RuntimePositions(runtime)
    live.runtime_mode = runtime.mode
    runtime.on_switch(lambda _old, new: setattr(live, "runtime_mode", new))
