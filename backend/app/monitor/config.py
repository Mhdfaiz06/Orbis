"""Monitor settings (V1_API_AND_DATA.md section 10). Read at call time so tests can change them."""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

from ..conditions import config as conditions_config

SEVERE_RAIN_MM = 5.0
IST = timezone(timedelta(hours=5, minutes=30))


def _int(name: str, default: int) -> int:
    raw = os.getenv(name)

    if raw is None or raw.strip() == "":
        return default

    try:
        return int(raw)
    except ValueError as e:
        raise ValueError(f"{name} must be an integer, got '{raw}'.") from e


def lookahead_hours() -> int:
    return _int("MONITOR_LOOKAHEAD_HOURS", 24)


def dedup_hours() -> int:
    return _int("PROPOSAL_DEDUP_HOURS", 6)


def max_retries() -> int:
    return max(1, _int("MONITOR_MAX_RETRIES", 2))


def propose_peak() -> bool:
    return (os.getenv("MONITOR_PROPOSE_PEAK") or "false").strip().lower() in ("1", "true", "yes")


def monitor_token() -> str:
    return (os.getenv("MONITOR_TOKEN") or "").strip()


def explain_mode() -> str:
    mode = (os.getenv("MONITOR_EXPLAIN") or "deterministic").strip().lower()

    if mode not in ("deterministic", "llm"):
        raise ValueError(f"MONITOR_EXPLAIN must be 'deterministic' or 'llm', got '{mode}'.")

    return mode


def rain_pop() -> float:
    return conditions_config.RAIN_POP_THRESHOLD


def rain_mm() -> float:
    return conditions_config.RAIN_MM_THRESHOLD


def fog_visibility_m() -> float:
    return conditions_config.FOG_VISIBILITY_M


def local_now() -> datetime:
    """Wall-clock time in Kerala as a naive datetime (itinerary times are naive local times)."""

    return datetime.now(IST).replace(tzinfo=None, microsecond=0)
