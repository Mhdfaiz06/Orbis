"""What the learning tables mean for the next plan: a small, bounded preference bonus per verified place.

place_stats (aggregate.py) holds decayed counts per place and month. A place travellers keep visiting or adding scores up;
one they keep removing or skipping scores down:

  affinity = visits + 0.5 * adds - removes - 0.5 * skips        (summed over months; each count already decays)
  bonus    = LEARN_MAX_BONUS * tanh(affinity / LEARN_SCALE)      (0 until LEARN_MIN_EVIDENCE weighted events)

The bonus is added to a place's 0-10 preference score, the way the Google rating bonus is (pipeline.to_scheduler_poi),
and to its shortlist score. It only re-weights places that are already in the verified POI data: it never adds a place,
a coordinate or a time. Env: LEARN_MAX_BONUS (2.0), LEARN_SCALE (10), LEARN_MIN_EVIDENCE (3), LEARN_REFRESH_S (600).
"""

from __future__ import annotations

import logging
import math
import os
import threading
import time
from collections import defaultdict
from typing import Callable, Iterable, Optional

from . import aggregate

logger = logging.getLogger(__name__)


def _env(name: str, default: float) -> float:
    raw = os.getenv(name, "").strip()

    if not raw:
        return default

    try:
        return float(raw)
    except ValueError as e:
        raise ValueError(f"{name} must be a number, got {raw!r}") from e


def place_affinity(rows: Iterable[dict], max_bonus: Optional[float] = None, scale: Optional[float] = None,
                   min_evidence: Optional[float] = None) -> dict[str, float]:
    """poi_key -> bonus in [-max_bonus, max_bonus] from place_stats rows; places with too little evidence are left out."""

    max_bonus = _env("LEARN_MAX_BONUS", 2.0) if max_bonus is None else max_bonus
    scale = _env("LEARN_SCALE", 10.0) if scale is None else scale
    min_evidence = _env("LEARN_MIN_EVIDENCE", 3.0) if min_evidence is None else min_evidence
    totals: dict[str, dict[str, float]] = defaultdict(lambda: {"adds": 0.0, "removes": 0.0, "skips": 0.0, "visits": 0.0})

    for row in rows:
        poi = row.get("poi_key")

        if not poi:
            continue

        for field in ("adds", "removes", "skips", "visits"):
            totals[poi][field] += float(row.get(field) or 0.0)

    out = {}

    for poi, t in totals.items():
        if sum(t.values()) < min_evidence:
            continue

        affinity = t["visits"] + 0.5 * t["adds"] - t["removes"] - 0.5 * t["skips"]
        bonus = round(max_bonus * math.tanh(affinity / scale), 3)

        if bonus:
            out[poi] = bonus

    return out


class LearnedPreferences:
    """The planner's view of the learning tables. Reruns the learning job in-process when its last run here is older
    than LEARN_REFRESH_S, so the bonus follows new trips without waiting for the nightly n8n run (which still works)."""

    def __init__(self, store, refresh_s: Optional[float] = None, clock: Callable[[], float] = time.monotonic,
                 run: Callable = aggregate.run) -> None:
        self.store = store
        self.refresh_s = _env("LEARN_REFRESH_S", 600.0) if refresh_s is None else refresh_s
        self._clock = clock
        self._run = run
        self._lock = threading.Lock()
        self._last: Optional[float] = None

    def refresh(self) -> None:
        with self._lock:
            self._run(self.store)
            self._last = self._clock()

    def rows(self) -> list[dict]:
        """The place_stats rows, refreshed first when stale. The Gem Score (recommender/gem.py) reads these too, so
        the shortlist and the schedule learn from the same numbers. Raises when the store fails."""

        if self._last is None and self.refresh_s > 0 and self.store.last_run() is not None:
            self._last = self._clock()  # a run already stored (the nightly job, another server) counts as fresh at start

        if self._last is None or self._clock() - self._last >= self.refresh_s:
            self.refresh()

        return self.store.stats().get("place_stats", [])

    def bonuses(self) -> dict[str, float]:
        """poi_id -> preference bonus. A failing store is logged and treated as nothing learned: planning goes on."""

        try:
            return place_affinity(self.rows())
        except Exception:
            logger.exception("Learned preferences unavailable; planning without them")
            return {}
