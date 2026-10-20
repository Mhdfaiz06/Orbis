"""Categorisation into the fixed Orbis taxonomy.

Rules run first (free, deterministic). Only POIs the rules cannot place are sent
to Gemini, which must answer with a category from ``config.TAXONOMY``. Answers
outside the taxonomy are rejected, never accepted or guessed.
"""
from __future__ import annotations

import json
import logging
from typing import Iterable, Optional

import requests

from .. import config
from ..models import POI

log = logging.getLogger(__name__)

# Ordered: first matching keyword wins. Matched against lower-cased hints.
_RULES: list[tuple[str, str]] = [
    ("national_park", "wildlife_reserve"),
    ("nature_reserve", "wildlife_reserve"),
    ("wildlife", "wildlife_reserve"),
    ("sanctuary", "wildlife_reserve"),
    ("zoo", "wildlife_reserve"),
    ("place_of_worship", "worship_site"),
    ("temple", "worship_site"),
    ("church", "worship_site"),
    ("mosque", "worship_site"),
    ("hindu_temple", "worship_site"),
    ("tourism=museum", "museum_gallery"),
    ("tourism=gallery", "museum_gallery"),
    ("museum", "museum_gallery"),
    ("natural=beach", "beach_waterfront"),
    ("beach", "beach_waterfront"),
    ("tourism=viewpoint", "viewpoint"),
    ("viewpoint", "viewpoint"),
    ("natural=waterfall", "natural_landscape"),
    ("natural=peak", "natural_landscape"),
    ("natural=hot_spring", "natural_landscape"),
    ("waterfall", "natural_landscape"),
    ("mountain", "natural_landscape"),
    ("lake", "natural_landscape"),
    ("dam", "natural_landscape"),
    ("tourism=picnic_site", "natural_landscape"),
    ("marketplace", "local_market"),
    ("market", "local_market"),
    ("water_park", "adventure_sports"),
    ("sport=", "adventure_sports"),
    ("historic=", "heritage_monument"),
    ("fortification", "heritage_monument"),
    ("monument", "heritage_monument"),
    ("fort", "heritage_monument"),
    ("theme_park", "urban_leisure"),
    ("leisure=park", "urban_leisure"),
    ("leisure=garden", "urban_leisure"),
    ("park", "urban_leisure"),
    ("garden", "urban_leisure"),
]


def rule_category(poi: POI) -> Optional[str]:
    hints = [h.lower() for h in poi.hints]
    for keyword, category in _RULES:
        if any(keyword in h for h in hints):
            return category
    return None


def _build_prompt(batch: list[POI]) -> str:
    items = [
        {"i": i, "name": p.name, "hints": p.hints[:6], "description": p.description}
        for i, p in enumerate(batch)
    ]
    return (
        "Classify each tourist place into exactly one category from this list: "
        f"{list(config.TAXONOMY)}. Use only the information given; do not invent facts. "
        'Reply with JSON: {"results": [{"i": <int>, "category": "<one of the list>"}]}.\n'
        f"Places: {json.dumps(items, ensure_ascii=False)}"
    )


def parse_llm_response(content: str, batch_size: int) -> dict[int, str]:
    """Validate a model reply; keep only in-taxonomy answers for valid indices."""
    data = json.loads(content)
    out: dict[int, str] = {}
    for item in data.get("results", []):
        idx, cat = item.get("i"), item.get("category")
        if isinstance(idx, int) and 0 <= idx < batch_size and cat in config.TAXONOMY:
            out[idx] = cat
    return out


def _call_gemini(batch: list[POI]) -> dict[int, str]:
    key = config.require_env("GEMINI_API_KEY")
    resp = requests.post(
        config.GEMINI_BASE_URL + "chat/completions",
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        json={
            "model": config.GEMINI_MODEL,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [{"role": "user", "content": _build_prompt(batch)}],
        },
        timeout=config.HTTP_TIMEOUT_S,
    )
    resp.raise_for_status()
    return parse_llm_response(resp.json()["choices"][0]["message"]["content"], len(batch))


def categorize(pois: Iterable[POI], *, use_llm: bool = False, batch_size: int = 20) -> list[POI]:
    """Assign ``poi.category``. Returns all POIs; uncategorised ones keep ``None``."""
    pois = list(pois)
    for p in pois:
        p.category = rule_category(p)
    pending = [p for p in pois if p.category is None]
    log.info("Categorised by rules: %d, pending: %d", len(pois) - len(pending), len(pending))
    if use_llm and pending:
        for start in range(0, len(pending), batch_size):
            batch = pending[start : start + batch_size]
            answers = _call_gemini(batch)
            for idx, cat in answers.items():
                batch[idx].category = cat
        left = sum(1 for p in pending if p.category is None)
        if left:
            log.warning("%d POIs still uncategorised after LLM", left)
    return pois
