"""Backend settings, read from environment variables (see .env.example)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[2]

load_dotenv(REPO_ROOT / ".env")

WEATHER_MODES = ("live", "mock")


def _int_env(name: str, default: int) -> int:
    raw = os.getenv(name)

    if raw is None or raw.strip() == "":
        return default

    try:
        return int(raw)
    except ValueError as e:
        raise ValueError(f"{name} must be an integer, got '{raw}'.") from e


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    # Explicit POI file; when unset, data/<region>_pois.json is used.
    poi_data_file: Optional[Path]
    recommender_mode: str
    # none (fail with 502) or canned (labelled canned_fallback)
    recommender_fallback: str
    weather_mode: str
    mock_weather: str
    alns_iterations: int
    random_seed: int
    trace_buffer_size: int


def get_settings() -> Settings:
    """Read settings from the environment on each call (tests patch env)."""

    weather_mode = os.getenv("WEATHER_MODE", "mock").strip().lower()

    if weather_mode not in WEATHER_MODES:
        raise ValueError(
            f"Unknown WEATHER_MODE '{weather_mode}'. "
            f"Expected one of: {', '.join(WEATHER_MODES)}."
        )

    poi_file = os.getenv("POI_DATA_FILE")

    return Settings(
        data_dir=Path(os.getenv("ORBIS_DATA_DIR", str(REPO_ROOT / "data"))),
        poi_data_file=Path(poi_file) if poi_file else None,
        recommender_mode=os.getenv("RECOMMENDER_MODE", "live").strip().lower(),
        recommender_fallback=os.getenv("RECOMMENDER_FALLBACK", "none").strip().lower(),
        weather_mode=weather_mode,
        mock_weather=os.getenv("MOCK_WEATHER", "clear").strip().lower(),
        alns_iterations=_int_env("ALNS_ITERATIONS", 60),
        random_seed=_int_env("SCHEDULER_SEED", 42),
        trace_buffer_size=_int_env("TRACE_BUFFER_SIZE", 2000),
    )
