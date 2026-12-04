"""Record real Gemini replies once, replay them later without the network.

RECOMMENDER_RECORD_DIR=data/recorded -> every live reply is also saved
there (one JSON file per request)
RECOMMENDER_REPLAY=1                 -> a saved reply for the same request
is returned instead of calling Gemini
The key is a hash of the preferences and the candidate ids, so a replay only
happens for the same request.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Optional


def request_key(user_preferences: dict, pois: list[dict]) -> str:
    payload = json.dumps(
        {"p": user_preferences, "ids": [p["poi_id"] for p in pois]},
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


def _dir() -> Optional[Path]:
    d = os.getenv("RECOMMENDER_RECORD_DIR", "").strip()
    return Path(d) if d else None


def replay(user_preferences: dict, pois: list[dict]) -> Optional[dict]:
    d = _dir()
    if not d or os.getenv("RECOMMENDER_REPLAY", "0").strip().lower() not in (
        "1",
        "true",
        "yes",
        "on",
    ):
        return None
    f = d / f"{request_key(user_preferences, pois)}.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None


def record(user_preferences: dict, pois: list[dict], result: dict) -> None:
    d = _dir()
    if not d:
        return
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{request_key(user_preferences, pois)}.json").write_text(
        json.dumps(result, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
