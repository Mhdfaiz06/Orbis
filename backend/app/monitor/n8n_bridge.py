"""Backend -> n8n Cloud weather bridge, with no tunnel: the backend calls out, n8n answers.

Every N8N_SYNC_MINUTES the backend POSTs the places it watches (`flatten(fetch_targets(...))`) to the n8n Cloud
webhook N8N_WEBHOOK_URL, with the X-Monitor-Token header. n8n fetches the weather, detects changes and replies with
rain windows per trip:

    {"results": [{"trip_id": "...", "environmental_data": {"weather": {"rain": {"YYYY-MM-DD": [["HH:MM", "HH:MM"]]}}}}]}

Each result goes through the same function as POST /api/agent/environmental-update (called directly, no HTTP), so
the agent proposes a replan and nothing changes until the traveller accepts. An empty `results` means no change.
`sync()` never raises: a network error or a non-2xx reply comes back as `error`.

Mock weather only. The agent applies reported rain only with WEATHER_MODE=mock (it is written into the mock forecast
the monitor reads). With WEATHER_MODE=live the monitor already reads the same Open-Meteo cells itself, so the sync is
skipped without calling n8n and the thread does not start.
"""

from __future__ import annotations

import logging
import os
import threading
from datetime import datetime
from typing import Callable, Optional

import httpx

from ..observability import span, trace
from . import config
from ..conditions.weather import weather_mode
from .targets import fetch_targets, flatten

logger = logging.getLogger(__name__)

TIMEOUT_S = 90.0
FIRST_RUN_DELAY_S = 30.0
LIVE_SKIP = "WEATHER_MODE is live: the monitor reads the Open-Meteo forecast itself; n8n rain is for mock mode."


def webhook_url() -> str:
    return (os.getenv("N8N_WEBHOOK_URL") or "").strip()


def sync_minutes() -> float:
    try:
        value = float(os.getenv("N8N_SYNC_MINUTES") or 30)
    except ValueError:
        return 30.0
    return value if value > 0 else 30.0


def _iso(value: datetime) -> str:
    return value.replace(microsecond=0).isoformat()


def _agent_update(monitor, trip_id: str, environmental_data: dict) -> dict:
    """The agent route's own function, called in-process. Returns {trip_id, status[, error]}."""

    from agentic_ai.app.routes import EnvironmentalUpdateIn, environmental_update  # agentic_ai imports this package

    try:
        body = EnvironmentalUpdateIn.model_validate({"trip_id": trip_id, "environmental_data": environmental_data})
        out = environmental_update(body, monitor)
    except Exception as e:  # a malformed result from n8n is reported, never raised
        return {"trip_id": trip_id, "status": "error", "error": f"{type(e).__name__}: {e}"}

    if isinstance(out, dict):
        return {"trip_id": trip_id, "status": out.get("status")}

    # an error response (JSONResponse) from the route
    try:
        import json
        message = json.loads(out.body)["error"]["message"]
    except Exception:
        message = f"HTTP {getattr(out, 'status_code', '?')}"
    return {"trip_id": trip_id, "status": "error", "error": message}


def sync(monitor, loop, now: datetime, *, url: Optional[str] = None, token: Optional[str] = None,
         post: Optional[Callable[..., httpx.Response]] = None) -> dict:
    """Send the watched places to n8n and hand its rain windows to the agent. Never raises."""

    url = webhook_url() if url is None else url
    token = config.monitor_token() if token is None else token
    post = post or httpx.post
    result: dict = {"sent": 0, "results": 0, "agent": [], "error": None}

    with trace():
        with span("n8n.sync", component="monitor", input={"now": _iso(now)}) as s:
            if weather_mode() != "mock":
                result = {"sent": 0, "results": 0, "skipped": LIVE_SKIP}
                s.output = result
                return result

            try:
                ids = loop.active_ids(now)
                targets = fetch_targets(monitor.repository, ids, now)
            except Exception as e:
                logger.exception("n8n sync could not list the targets")
                result["error"] = f"targets: {type(e).__name__}: {e}"
                s.output = result
                return result

            if not targets:
                result = {"sent": 0, "results": 0, "skipped": "no trips to watch"}
                s.output = result
                return result

            fetches = flatten(targets)
            result["sent"] = len(fetches)

            if not url:
                result["error"] = "N8N_WEBHOOK_URL is not set."
                s.output = result
                return result

            try:
                response = post(url, json={"now": _iso(now), "fetches": fetches},
                                headers={"X-Monitor-Token": token}, timeout=TIMEOUT_S)
            except httpx.HTTPError as e:
                result["error"] = f"n8n webhook unreachable: {type(e).__name__}: {e}"
                s.output = result
                return result

            if not 200 <= response.status_code < 300:
                result["error"] = f"n8n webhook answered HTTP {response.status_code}: {response.text[:300]}"
                s.output = result
                return result

            try:
                reply = response.json()
                if not isinstance(reply, dict):
                    raise ValueError("the reply is not an object")
                results = reply.get("results") or []
                if not isinstance(results, list):
                    raise ValueError("'results' is not a list")
            except Exception as e:
                result["error"] = f"n8n webhook reply is not {{'results': [...]}}: {e}"
                s.output = result
                return result

            result["results"] = len(results)

            for item in results:
                if not isinstance(item, dict) or not item.get("trip_id"):
                    result["agent"].append({"trip_id": None, "status": "error", "error": "result has no trip_id"})
                    continue
                result["agent"].append(_agent_update(monitor, str(item["trip_id"]),
                                                     item.get("environmental_data") or {}))

            s.output = result

    return result


class N8nSync:
    """Runs `sync()` on a background thread (first run 30 s after start) and keeps the last result."""

    def __init__(self, monitor, loop, now: Callable[[], datetime]) -> None:
        self.monitor = monitor
        self.loop = loop
        self._now = now
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.last_result: Optional[dict] = None
        self.last_run_at: Optional[datetime] = None

    def run(self) -> dict:
        with self._lock:
            try:
                now = self._now()
                result = sync(self.monitor, self.loop, now)
            except Exception as e:  # e.g. the simulator clock is unreachable
                logger.exception("n8n sync failed")
                result = {"sent": 0, "results": 0, "agent": [], "error": f"{type(e).__name__}: {e}"}
            self.last_result = result
            self.last_run_at = config.local_now()
            if result.get("error"):
                logger.warning("n8n sync: %s", result["error"])
            return result

    def last(self) -> dict:
        return {"last_run_at": None if self.last_run_at is None else _iso(self.last_run_at),
                "result": self.last_result, "running": self.running,
                "interval_minutes": sync_minutes(), "configured": bool(webhook_url())}

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> bool:
        if not webhook_url():
            return False
        if weather_mode() != "mock":
            logger.info("n8n sync not started: %s", LIVE_SKIP)
            return False
        if self.running:
            return True
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="orbis-n8n-sync", daemon=True)
        self._thread.start()
        logger.info("n8n sync started (every %.0f min).", sync_minutes())
        return True

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)
        self._thread = None

    def _run(self) -> None:
        if self._stop.wait(FIRST_RUN_DELAY_S):
            return
        while not self._stop.is_set():
            self.run()
            self._stop.wait(sync_minutes() * 60)
