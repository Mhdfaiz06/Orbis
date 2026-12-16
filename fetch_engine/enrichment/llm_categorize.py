from __future__ import annotations

import json
import logging
import re
from typing import Iterable, Optional

import requests

from .. import config
from ..models import POI

log = logging.getLogger(__name__)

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


WORSHIP_SUBCATEGORIES = ("church", "temple", "mosque")
_RELIGION_TAG = {
    "religion=christian": "church",
    "religion=muslim": "mosque",
    "religion=hindu": "temple",
    "religion=jain": "temple",
    "religion=buddhist": "temple",
}
_WORSHIP_WORDS = (
    (re.compile(r"\b(mosque|masjid|juma|jamaath?)\b", re.IGNORECASE), "mosque"),
    (re.compile(r"\b(church|cathedral|chapel|basilica|forane)\b", re.IGNORECASE), "church"),
    (re.compile(r"\b(temple|kshetram|kovil|ambalam|devasthanam|mandir)\b", re.IGNORECASE), "temple"),
)
_ADVENTURE_WORDS = re.compile(
    r"\b("
    r"jeep\s+safaris?|"
    r"safaris?|"
    r"trekking|"
    r"treks?|"
    r"rafting|"
    r"kayaking|"
    r"paragliding|"
    r"ziplining|"
    r"zip[\s-]?lines?|"
    r"rock\s+climbing|"
    r"rappel(?:ling|ing)|"
    r"adventure\s+activit(?:y|ies)|"
    r"adventure\s+(?:park|sports?|camp|zone|trail)"
    r")\b",
    re.IGNORECASE,
)


def worship_subcategory(poi: POI) -> Optional[str]:
    for hint in poi.hints:
        if hint.lower() in _RELIGION_TAG:
            return _RELIGION_TAG[hint.lower()]
    text = " ".join([poi.name, *poi.hints])
    for pattern, sub in _WORSHIP_WORDS:
        if pattern.search(text):
            return sub
    return None


SKIP = "skip"


def rule_category(poi: POI) -> Optional[str]:
    name = getattr(poi, "name", None) or ""
    if any(pattern.search(name) for pattern, _ in _WORSHIP_WORDS):
        return "worship_site"
    hints = [h.lower().replace(" ", "_") for h in (getattr(poi, "hints", None) or [])]
    for keyword, category in _RULES:
        if any(keyword in h for h in hints):
            return category
    description = getattr(poi, "description", None) or ""
    if _ADVENTURE_WORDS.search(f"{name} {description}"):
        return "adventure_sports"
    return None


def _build_prompt(batch: list[POI]) -> str:
    items = [
        {"i": i, "name": p.name, "hints": p.hints[:6], "description": p.description}
        for i, p in enumerate(batch)
    ]
    return (
        "Classify each place into exactly one category from this list: "
        f"{list(config.TAXONOMY)}. If a place is not somewhere a tourist would visit "
        f"(lodging, shop, office, parking, private property), answer \"{SKIP}\" instead. "
        "Use only the information given; do not invent facts. "
        'Reply with JSON: {"results": [{"i": <int>, "category": "<one of the list>"}]}.\n'
        f"Places: {json.dumps(items, ensure_ascii=False)}"
    )


def parse_llm_response(content: str, batch_size: int) -> dict[int, str]:
    """Validate a model reply; keep only in-taxonomy answers for valid indices."""
    data = json.loads(content)
    out: dict[int, str] = {}
    for item in data.get("results", []):
        idx, cat = item.get("i"), item.get("category")
        if isinstance(idx, int) and 0 <= idx < batch_size and (cat in config.TAXONOMY or cat == SKIP):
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
        for p in pending:
            if p.category == SKIP:
                log.info("Dropped %r (%s): LLM says not a tourist place", p.name, p.key)
        pois = [p for p in pois if p.category != SKIP]
    unknown = 0
    for p in pois:
        p.subcategory = worship_subcategory(p) if p.category == "worship_site" else None
        if p.category == "worship_site" and p.subcategory is None:
            unknown += 1
    if unknown:
        log.warning("%d worship sites have no church/temple/mosque sub-type", unknown)
    return pois
