"""The always-on monitor (Task Guide 2 v3, section 5A).

A background thread runs `step()` every MONITOR_INTERVAL_S real seconds for every active itinerary (trip dates
inside the lookahead window). `step()` is the same code POST /api/monitor/tick runs: one itinerary at a time, each in
its own try/except so one failure never stops the loop. In sim mode the thread also watches the simulator clock and
runs a step right after a clock jump. The n8n flow stays as an optional second trigger (it calls the tick route).

Tests call `step()` directly; they never sleep.
"""

from __future__ import annotations

import logging
import threading
import time as _time
from datetime import datetime, timedelta
from typing import Callable, Optional

from ..observability import span, trace
from ..runtime.sim import SimUnavailable
from . import config
from .graph import run_check
from .impact import trip_dates
from .service import ForecastUnavailable

logger = logging.getLogger(__name__)


def _iso(value: Optional[datetime]) -> Optional[str]:
    return None if value is None else value.replace(microsecond=0).isoformat()


class MonitorLoop:
    def __init__(self, monitor, runtime=None, real: Callable[[], float] = _time.monotonic,
                 wall: Callable[[], datetime] = config.local_now) -> None:
        self.monitor = monitor
        self.runtime = runtime
        self._real = real
        self._wall = wall
        self._lock = threading.Lock()           # one check at a time (loop, tick route, n8n)
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._last_step_real: Optional[float] = None
        self._last_virtual: Optional[tuple[float, datetime]] = None  # (real seconds, virtual now) for jump detection
        # status
        self.last_tick_at: Optional[datetime] = None      # wall time of the last check
        self.last_checked_now: Optional[datetime] = None  # the monitor's 'now' (virtual in sim mode)
        self.last_trigger: Optional[str] = None
        self.last_error: Optional[str] = None
        self.itineraries_checked = 0
        self.proposals_created = 0
        self.last_proposals: list[str] = []
        self.last_skipped: list[dict] = []
        self.ticks = 0
        # Called with the checked time after every step that had a clock (main.py: dispatch due reminders), so
        # notifications appear without n8n. Its failure is logged and reported in `warnings`, never raised.
        self.after_step: Optional[Callable[[datetime], None]] = None
        # trips being navigated (spec 9): checked every step, before anything else; real seconds of the last watch
        self.watched: dict[str, float] = {}

    # -- which trips ----------------------------------------------------------------
    WATCH_TTL_S = 180  # the app re-sends the watch every minute while navigating; a closed app drops out in 3 min

    def watch(self, itinerary_id: str) -> None:
        """Navigation is running (Live or Simulation): this trip is checked on every step while the watch is fresh."""
        self.watched[itinerary_id] = self._real()

    def watching(self) -> list[str]:
        cutoff = self._real() - self.WATCH_TTL_S
        self.watched = {k: v for k, v in self.watched.items() if v >= cutoff}
        return list(self.watched)

    def active_ids(self, now: datetime) -> list[str]:
        """The trips being navigated, when there are any (older trips planned today do not crowd the loop); else
        itineraries with a trip date between today and the end of the lookahead window."""

        watched = [i for i in self.watching() if i in set(self.monitor.repository.ids())]
        if watched:
            return watched
        horizon = (now + timedelta(hours=config.lookahead_hours())).date()
        out = []

        for itinerary_id in self.monitor.repository.ids():
            try:
                stored = self.monitor.repository.get(itinerary_id)
                if any(now.date() <= d <= horizon for d in trip_dates(stored.itinerary)):
                    out.append(itinerary_id)
            except Exception:  # an unreadable itinerary is skipped here and never stops the loop
                logger.exception("Monitor loop could not read %s", itinerary_id)

        return out

    # -- one step -------------------------------------------------------------------
    def step(self, ids: Optional[list[str]] = None, trigger: str = "loop", now: Optional[datetime] = None) -> dict:
        """Check `ids` (default: the active itineraries) once. Never raises.

        Returns {now, checked, proposals_created, skipped, warnings, trace_id, error}; `error` is set when nothing
        could be checked (the simulator clock is unreachable in sim mode)."""

        with self._lock:
            self._last_step_real = self._real()
            created, skipped, warnings = [], [], []
            error, trace_id = None, None

            try:
                now = now or self._now()
            except SimUnavailable as e:
                error = str(e)
                listed = ids if ids else self.monitor.repository.ids()
                skipped = [{"itinerary_id": i, "reason": "simulator unreachable"} for i in listed]
                logger.warning("Monitor %s skipped: %s", trigger, e)
                return self._record(trigger, None, [], created, skipped, warnings, None, error)

            try:
                targets = list(ids) if ids else (self.monitor.repository.ids() if trigger == "api" else self.active_ids(now))
            except Exception as e:
                logger.exception("Monitor %s could not list itineraries", trigger)
                return self._record(trigger, now, [], created, skipped, warnings, None, f"{type(e).__name__}: {e}")

            with trace() as trace_id:
                with span("monitor.tick", component="monitor", input={"itinerary_ids": ids or [], "trigger": trigger}) as s:
                    for itinerary_id in targets:
                        try:
                            state = run_check(self.monitor, itinerary_id, now)
                        except SimUnavailable as e:
                            logger.warning("Monitor check skipped for %s: %s", itinerary_id, e)
                            skipped.append({"itinerary_id": itinerary_id, "reason": "simulator unreachable"})
                            error = str(e)
                            continue
                        except ForecastUnavailable as e:  # stale or failed forecast: skip with a warning
                            logger.warning("Monitor check skipped for %s: %s", itinerary_id, e)
                            skipped.append({"itinerary_id": itinerary_id, "reason": f"forecast unavailable: {e}"})
                            warnings.append(f"{itinerary_id}: {e}")
                            error = str(e)
                            continue
                        except Exception as e:  # one broken itinerary must not stop the loop; reported, not hidden
                            logger.exception("Monitor check failed for %s", itinerary_id)
                            skipped.append({"itinerary_id": itinerary_id, "reason": f"error: {type(e).__name__}: {e}"})
                            error = f"{itinerary_id}: {type(e).__name__}: {e}"
                            continue

                        if state.get("proposal"):
                            created.append(state["proposal"]["id"])
                        else:
                            skipped.append({"itinerary_id": itinerary_id,
                                            "reason": state.get("skip_reason") or "no valid replan"})

                        warnings += [f"{itinerary_id}: {w}" for w in state.get("warnings", [])]

                    s.output = {"checked": len(targets), "proposals_created": created, "skipped": skipped}

            if self.after_step is not None:
                try:
                    self.after_step(now)
                except Exception as e:
                    logger.exception("Monitor after-step hook failed")
                    warnings.append(f"reminders: {type(e).__name__}: {e}")

            return self._record(trigger, now, targets, created, skipped, warnings, trace_id, error)

    def _now(self) -> datetime:
        clock = getattr(self.monitor, "clock", None)
        return clock() if clock else config.local_now()

    def _record(self, trigger, now, targets, created, skipped, warnings, trace_id, error) -> dict:
        self.ticks += 1
        self.last_tick_at = self._wall()
        self.last_checked_now = now
        self.last_trigger = trigger
        self.last_error = error
        self.itineraries_checked = len(targets)
        self.proposals_created += len(created)
        self.last_proposals = list(created)
        self.last_skipped = list(skipped)
        return {"now": now, "checked": len(targets), "proposals_created": created, "skipped": skipped,
                "warnings": warnings, "trace_id": trace_id or "", "error": error}

    # -- background thread ------------------------------------------------------------
    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive() and not self._stop.is_set()

    def start(self) -> bool:
        if not config.autorun():
            logger.info("Monitor loop disabled (MONITOR_AUTORUN=false).")
            return False
        if self.running:
            return True
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="orbis-monitor-loop", daemon=True)
        self._thread.start()
        logger.info("Monitor loop started (every %.0f s).", config.interval_s())
        return True

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)
        self._thread = None

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                reason = self.due()
                if reason:
                    self.step(trigger=reason)
            except Exception:  # the thread itself must never die
                logger.exception("Monitor loop iteration failed")
            self._stop.wait(self.wait_s())

    def wait_s(self) -> float:
        interval = config.interval_s()
        return min(interval, config.SIM_POLL_S) if self._sim() else interval

    def due(self) -> Optional[str]:
        """'loop' when the interval has passed, 'clock_jump' after a simulator clock jump, else None."""

        if self._sim() and self._clock_jumped():
            return "clock_jump"
        if self._last_step_real is None or self._real() - self._last_step_real >= config.interval_s() - 0.01:
            return "loop"
        return None

    def _sim(self) -> bool:
        return self.runtime is not None and self.runtime.is_sim

    def _clock_jumped(self) -> bool:
        try:
            virtual, speed, paused = self.runtime.clock().state()
        except SimUnavailable:
            self._last_virtual = None
            return False

        real_now, previous = self._real(), self._last_virtual
        self._last_virtual = (real_now, virtual)

        if previous is None:
            return False

        expected = previous[1] + timedelta(seconds=0 if paused else (real_now - previous[0]) * speed)
        return abs((virtual - expected).total_seconds()) > config.CLOCK_JUMP_MINUTES * 60

    # -- status -------------------------------------------------------------------------
    def status(self) -> dict:
        ago = None if self.last_tick_at is None else max(0, round((self._wall() - self.last_tick_at).total_seconds()))
        return {
            "running": self.running,
            "autorun": config.autorun(),
            "interval_s": config.interval_s(),
            "watching": self.watching(),
            "mode": self.runtime.mode if self.runtime is not None else "live",
            "last_tick_at": _iso(self.last_tick_at),
            "seconds_since_last_tick": ago,
            "last_checked_now": _iso(self.last_checked_now),
            "last_trigger": self.last_trigger,
            "last_error": self.last_error,
            "itineraries_checked": self.itineraries_checked,
            "proposals_created": self.proposals_created,
            "last_proposals": self.last_proposals,
            "last_skipped": self.last_skipped,
            "ticks": self.ticks,
            **self._learning(),
        }

    def _learning(self) -> dict:
        """Per-kind thresholds and decision counts (T7); a store failure never breaks the status route."""

        learning = getattr(self.monitor, "learning_status", None)

        if learning is None:
            return {"thresholds": {}, "decisions": {}}

        try:
            return learning()
        except Exception as e:
            logger.warning("Monitor status could not read the decision counts: %s", e)
            return {"thresholds": {}, "decisions": {}, "learning_error": f"{type(e).__name__}: {e}"}
