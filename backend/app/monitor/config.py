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


def autorun() -> bool:
    """MONITOR_AUTORUN (default true): the monitor checks active trips by itself; false disables the loop."""

    return (os.getenv("MONITOR_AUTORUN") or "true").strip().lower() in ("1", "true", "yes")


def interval_s() -> float:
    """MONITOR_INTERVAL_S (default 60): real seconds between loop checks (at least 1)."""

    return float(max(1, _int("MONITOR_INTERVAL_S", 60)))


# Decision score (section 5B): propose when benefit - cost >= threshold.
#   benefit = sum(severity points x kind weight)      (rain weight x rain probability)
#   cost    = COST_MOVED x moved + COST_DROPPED x dropped + COST_SHIFT_PER_HOUR x shift_minutes / 60
SEVERITY_POINTS = {"low": 1, "medium": 2, "high": 3}
KIND_WEIGHTS = {"closure": 3.0, "rain": 2.0, "delay": 1.5, "fog": 1.5, "peak": 0.5}
COST_MOVED = 0.5
COST_DROPPED = 1.0
COST_SHIFT_PER_HOUR = 0.5


def _float(name: str, default: float) -> float:
    raw = os.getenv(name)

    if raw is None or raw.strip() == "":
        return default

    try:
        return float(raw)
    except ValueError as e:
        raise ValueError(f"{name} must be a number, got '{raw}'.") from e


def decision_threshold() -> float:
    """MONITOR_THRESHOLD (default 1.0): the net score (benefit - cost) a proposal needs."""

    return _float("MONITOR_THRESHOLD", 1.0)


# Learning from decisions (section 5C): once a kind has this many accepted + declined proposals, its threshold is
# decision_threshold() x (1 + decline rate), so a kind the traveller keeps declining needs a bigger net score.
LEARN_MIN_DECISIONS = 5

# Closing soon (section 5E): a stop whose predicted arrival is this close to its closing time is a delay impact.
CLOSING_SOON_MINUTES = 45
POSITION_READINGS = 5  # traveller positions kept per itinerary (the predicted-delay trigger compares the last two)


def stale_forecast_hours() -> float:
    """A forecast older than this (MONITOR_STALE_HOURS, default 3) is not trusted: the check is skipped."""

    return _float("MONITOR_STALE_HOURS", 3.0)


SIM_POLL_S = 2.0         # in sim mode the loop looks at the simulator clock this often (real seconds)
CLOCK_JUMP_MINUTES = 2.0  # a virtual-time move this far from what the speed predicts counts as a jump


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
