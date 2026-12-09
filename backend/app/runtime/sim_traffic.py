"""The planner's traffic provider in Simulation mode (decision C3 in docs/webapp/1_INTEGRATION_AND_BUILD.md).

The planner has one traffic mechanism: Vinayak's provider (`backend/app/traffic/providers.py`). In sim mode
`RuntimeState.attach` swaps in this `SimProvider`, whose windows come from the simulator (`runtime.traffic_rows()`); live
mode puts the configured provider (`TRAFFIC_PROVIDER`) back. The planner calls `refresh()` once at the start of each plan,
so a jam added in the simulator reaches the next plan without one HTTP call per leg.
"""

from __future__ import annotations

from typing import Callable, Optional

from ..services.traffic import read_windows
from ..traffic.providers import SimProvider


class RuntimeSimProvider(SimProvider):
    """`SimProvider` fed by the simulator's traffic windows; an unreachable simulator means no traffic plus a warning."""

    def __init__(self, rows: Callable[[], Optional[list[dict]]]) -> None:
        super().__init__([])
        self._rows = rows

    def refresh(self) -> list[str]:
        """Re-read the windows; returns plan warnings (empty when the simulator answered)."""

        windows, warnings = read_windows(self._rows)
        self._windows = windows
        self.windows = [(w.start, w.end, w.factor) for w in windows]
        return warnings

    def describe(self, depart) -> Optional[str]:
        """"Traffic x2.0 10:00-12:00" for the window a leg departing at `depart` falls in (the strongest), else None."""

        hits = [w for w in getattr(self, "_windows", []) if w.start <= depart < w.end and w.factor > 1]
        return max(hits, key=lambda w: w.factor).text() if hits else None
