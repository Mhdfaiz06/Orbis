"""Virtual clock: a fast-forwardable 'now' for the simulated world.

Times are naive local datetimes (Kerala time), the same convention the backend uses
for itinerary times.
"""

from __future__ import annotations

import time as _time
from datetime import datetime, timedelta
from typing import Callable, Optional

ALLOWED_SPEEDS = (1.0, 10.0, 60.0)
MAX_SPEED = 3600.0


class Clock:
    """now = anchor_virtual + (real_elapsed_since_anchor * speed), unless paused.

    ``real`` returns real seconds (monotonic); tests inject a fake one.
    """

    def __init__(
        self,
        start: Optional[datetime] = None,
        speed: float = 1.0,
        paused: bool = False,
        real: Callable[[], float] = _time.monotonic,
    ) -> None:
        self._real = real
        self._anchor_virtual = (start or _default_start()).replace(microsecond=0)
        self._anchor_real = real()
        self._speed = _check_speed(speed)
        self._paused = paused

    # -- reading -----------------------------------------------------------
    @property
    def speed(self) -> float:
        return self._speed

    @property
    def paused(self) -> bool:
        return self._paused

    def now(self) -> datetime:
        if self._paused:
            return self._anchor_virtual
        elapsed = (self._real() - self._anchor_real) * self._speed
        return (self._anchor_virtual + timedelta(seconds=elapsed)).replace(microsecond=0)

    # -- control -----------------------------------------------------------
    def _rebase(self) -> None:
        """Freeze the current virtual time as the new anchor."""
        self._anchor_virtual = self.now()
        self._anchor_real = self._real()

    def set_speed(self, speed: float) -> None:
        self._rebase()
        self._speed = _check_speed(speed)

    def pause(self) -> None:
        self._rebase()
        self._paused = True

    def resume(self) -> None:
        self._rebase()
        self._paused = False

    def set(self, when: datetime) -> None:
        self._anchor_virtual = when.replace(microsecond=0, tzinfo=None)
        self._anchor_real = self._real()

    def jump(self, minutes: float) -> None:
        self.set(self.now() + timedelta(minutes=minutes))

    def to_dict(self) -> dict:
        return {
            "now": self.now().isoformat(timespec="seconds"),
            "speed": self._speed,
            "paused": self._paused,
        }


def _check_speed(speed: float) -> float:
    speed = float(speed)
    if not 0 < speed <= MAX_SPEED:
        raise ValueError(f"speed must be between 0 and {MAX_SPEED:g}")
    return speed


def _default_start() -> datetime:
    """Today 08:00 local time: a sensible start for a demo trip day."""
    now = datetime.now()
    return now.replace(hour=8, minute=0, second=0, microsecond=0)
