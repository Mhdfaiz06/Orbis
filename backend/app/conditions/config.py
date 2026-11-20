from __future__ import annotations

import os

from ..config import REPO_ROOT


def _float(name: str, default: float) -> float:
    raw = os.getenv(name)

    if raw is None or raw.strip() == "":
        return default

    try:
        return float(raw)
    except ValueError as e:
        raise ValueError(f"{name} must be a number, got '{raw}'.") from e


def _int(name: str, default: int) -> int:
    raw = os.getenv(name)

    if raw is None or raw.strip() == "":
        return default

    try:
        return int(raw)
    except ValueError as e:
        raise ValueError(f"{name} must be an integer, got '{raw}'.") from e


DATA_DIR = REPO_ROOT / "data"

FORECAST_HORIZON_DAYS = _int("FORECAST_HORIZON_DAYS", 14)
WEATHER_FALLBACK = (os.getenv("WEATHER_FALLBACK") or "climatology").strip().lower()
RAIN_POP_THRESHOLD = _float("RAIN_POP_THRESHOLD", 0.6)
RAIN_MM_THRESHOLD = _float("RAIN_MM_THRESHOLD", 1.0)
HEAVY_RAIN_MM = _float("HEAVY_RAIN_MM", 4.0)
FOG_VISIBILITY_M = _float("FOG_VISIBILITY_M", 1000)
WEATHER_TIMEOUT_S = _float("WEATHER_TIMEOUT_S", 10.0)
WEATHER_RETRIES = _int("WEATHER_RETRIES", 1)

CROWD_FACTORS = {"high": 0.75, "medium": 1.0, "low": 1.1}
CROWD_ORDER = {"low": 0, "medium": 1, "high": 2}
OFF_SEASON_FACTOR = 0.8
CLOSES_SOON_MINUTES = 30

FIT_RAIN = {"high": 0.3, "medium": 0.6}
FIT_FOG = 0.5
FIT_OFF_SEASON = 0.8
FIT_CLOSES_SOON = 0.9

DEFAULT_OPENING = ("09:00", "18:00")
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")

if WEATHER_FALLBACK not in ("climatology", "none"):
    raise ValueError(f"WEATHER_FALLBACK must be 'climatology' or 'none', got '{WEATHER_FALLBACK}'.")
