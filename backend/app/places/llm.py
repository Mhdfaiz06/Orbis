"""The zero-shot LLM for stage 3 (taxonomy leftovers and safety tags): Gemini through its OpenAI-compatible endpoint,
JSON reply, temperature 0. Used only when GEMINI_API_KEY is set and PLACES_LLM is not "off". Tests inject a fake."""

from __future__ import annotations

import os
from typing import Optional

from fetch_engine import config as fe_config

from .taxonomy import LLMCall


def gemini_json(prompt: str) -> str:
    import requests

    key = (os.getenv("GEMINI_API_KEY") or "").strip()
    if not key:
        raise RuntimeError("GEMINI_API_KEY is not set")
    r = requests.post(
        fe_config.GEMINI_BASE_URL + "chat/completions",
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        json={"model": fe_config.GEMINI_MODEL, "temperature": 0, "response_format": {"type": "json_object"},
              "messages": [{"role": "user", "content": prompt}]},
        timeout=8,
    )
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"]


def make_llm() -> Optional[LLMCall]:
    if (os.getenv("PLACES_LLM") or "auto").strip().lower() == "off":
        return None
    return gemini_json if (os.getenv("GEMINI_API_KEY") or "").strip() else None
