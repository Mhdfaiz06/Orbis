"""RuntimeState: the active mode (live | sim) and its adapters.

Settings (read here, not in config.py):
  RUNTIME_MODE   live (default) or sim
  SIM_URL        http://localhost:8100
  SIM_TIMEOUT_S  3
"""

from __future__ import annotations

import os
import threading
from datetime import datetime
from typing import Callable, Optional

from . import real, sim

MODES = ("live", "sim")
DEFAULT_SIM_URL = "http://localhost:8100"


def _env_mode() -> str:
    mode = (os.getenv("RUNTIME_MODE") or "live").strip().lower()
    if mode not in MODES:
        raise ValueError(f"RUNTIME_MODE must be one of {', '.join(MODES)}, got '{mode}'.")
    return mode


def _env_timeout() -> float:
    raw = (os.getenv("SIM_TIMEOUT_S") or "3").strip()
    try:
        value = float(raw)
    except ValueError as e:
        raise ValueError(f"SIM_TIMEOUT_S must be a number, got '{raw}'.") from e
    if value <= 0:
        raise ValueError("SIM_TIMEOUT_S must be positive.")
    return value


class RuntimeState:
    def __init__(self, mode: str = "live", sim_url: str = DEFAULT_SIM_URL, sim_timeout_s: float = 3.0,
                 client: Optional[sim.SimClient] = None, store=None) -> None:
        if mode not in MODES:
            raise ValueError(f"mode must be one of {', '.join(MODES)}")
        self._mode = mode
        self.sim_url = sim_url.rstrip("/")
        self.sim_timeout_s = sim_timeout_s
        self.client = client or sim.SimClient(self.sim_url, sim_timeout_s)
        self.store = store
        self._lock = threading.Lock()
        self._listeners: list[Callable[[str, str], None]] = []
        self._real_clock = real.RealClock()
        self._real_positions = real.PhonePositions()

    @classmethod
    def from_env(cls, store=None) -> "RuntimeState":
        return cls(_env_mode(), os.getenv("SIM_URL") or DEFAULT_SIM_URL, _env_timeout(), store=store)

    # -- mode ---------------------------------------------------------------------
    @property
    def mode(self) -> str:
        return self._mode

    @property
    def is_sim(self) -> bool:
        return self._mode == "sim"

    def set_mode(self, mode: str) -> str:
        mode = (mode or "").strip().lower()
        if mode not in MODES:
            raise ValueError(f"mode must be one of {', '.join(MODES)}")
        with self._lock:
            old, self._mode = self._mode, mode
        if old != mode:
            for listener in list(self._listeners):
                listener(old, mode)
        return mode

    def on_switch(self, listener: Callable[[str, str], None]) -> None:
        self._listeners.append(listener)

    def sim_reachable(self) -> bool:
        try:
            self.client.get("/sim/clock")
            return True
        except sim.SimUnavailable:
            return False

    # -- active adapters ----------------------------------------------------------
    def clock(self):
        return sim.SimClock(self.client) if self.is_sim else self._real_clock

    def now(self) -> datetime:
        """Callable clock for MonitorService.clock: simulator time in sim mode, Kerala wall time in live."""
        return self.clock().now()

    def weather(self):
        return sim.SimWeather(self.client) if self.is_sim else real.RealWeather()

    def forecast(self):
        return sim.SimForecast(self.client) if self.is_sim else real.RealForecast()

    def closures(self):
        if self.is_sim:
            return sim.SimClosures(self.client)
        if self.store is None:
            raise RuntimeError("No closures store attached to the runtime.")
        return real.StoreClosures(self.store)

    def crowd(self):
        return sim.SimCrowd(self.client) if self.is_sim else real.NoCrowd()

    def traffic(self):
        return sim.SimTraffic(self.client) if self.is_sim else real.NoTraffic()

    def traffic_rows(self) -> Optional[list[dict]]:
        """Sim mode: the simulator's traffic windows. Live: None without calling anything (OSRM already has traffic)."""
        return self.traffic().windows() if self.is_sim else None

    def positions(self):
        return sim.SimPositions(self.client) if self.is_sim else self._real_positions

    def events(self):
        """Located events: the simulator's in Simulation; none in Live (no real source yet)."""
        return sim.SimEvents(self.client) if self.is_sim else None

    # -- wiring -------------------------------------------------------------------
    def attach(self, monitor) -> None:
        """Make the monitor read time, forecast, closures and crowd through this runtime."""
        monitor.runtime = self
        monitor.clock = self.now
        planner = getattr(monitor, "planner", None)
        if planner is not None:
            self._attach_traffic(planner)
        if self.store is None:
            self.store = monitor.store
        self.on_switch(lambda _old, _new: clear_monitor_caches(monitor))

    def _attach_traffic(self, planner) -> None:
        """One traffic mechanism (decision C3): sim mode gives the planner a SimProvider fed by the simulator's windows;
        live mode restores the provider configured by TRAFFIC_PROVIDER."""
        from .sim_traffic import RuntimeSimProvider  # here, not at the top: services.traffic imports scheduling

        configured = planner.traffic_provider
        sim_provider = RuntimeSimProvider(self.traffic_rows)

        def use(mode: str) -> None:
            planner.traffic_provider = sim_provider if mode == "sim" else configured

        use(self._mode)
        self.on_switch(lambda _old, new: use(new))

    def to_dict(self) -> dict:
        return {"mode": self._mode, "modes": list(MODES), "sim_url": self.sim_url,
                "sim_reachable": self.sim_reachable() if self.is_sim else None}


def clear_monitor_caches(monitor) -> None:
    monitor._defaults = None
    monitor._calendar = None


_current: Optional[RuntimeState] = None


def set_runtime(state: Optional[RuntimeState]) -> None:
    global _current
    _current = state


def get_runtime() -> RuntimeState:
    """The app's runtime (set at startup); built from the environment if none was set."""
    global _current
    if _current is None:
        _current = RuntimeState.from_env()
    return _current
