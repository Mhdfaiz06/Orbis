"""Stage 3, taxonomy mapping (Low et al. 2021; LLM step after Roumeliotis et al. 2025).

Order: exact map tables (Google primaryType/types, our stored category, OSM tag rules) -> strict trigram match of the
name/types to the taxonomy names (>= 0.95, the paper's cosine threshold; start strict) -> zero-shot LLM with an
enum-constrained JSON reply. The paper's zero-shot accuracy averaged about 75% (64-86%), so rules come first and LLM
answers are logged with confidence "llm". An LLM answer outside the enum is rejected: the place keeps its rule
category, or, if it has none, is flagged `taxonomy_unmapped` for review (never guessed).

The same LLM call tags safety notes, accessibility and monsoon/landslide risk (enums plus a short text).
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Callable, Optional

from fetch_engine.config import TAXONOMY
from fetch_engine.dedup import similarity
from fetch_engine.enrichment.llm_categorize import rule_category, worship_subcategory
from fetch_engine.export import RECOMMENDER_CATEGORY
from fetch_engine.models import POI

from .models import CONF_LLM, CONF_RULE, SourceRecord

logger = logging.getLogger(__name__)

TRIGRAM_THRESHOLD = 0.95
ACCESSIBILITY = ("step_free", "partly_step_free", "not_step_free", "unknown")
MONSOON_RISK = ("low", "medium", "high", "unknown")

# Google Places (New) types -> our taxonomy. Types that say nothing about the kind of visit (tourist_attraction,
# point_of_interest, establishment) are left out on purpose.
GOOGLE_TYPES = {
    "hindu_temple": "worship_site", "church": "worship_site", "mosque": "worship_site", "synagogue": "worship_site",
    "place_of_worship": "worship_site", "museum": "museum_gallery", "art_gallery": "museum_gallery",
    "national_park": "wildlife_reserve", "zoo": "wildlife_reserve", "wildlife_park": "wildlife_reserve",
    "wildlife_refuge": "wildlife_reserve", "beach": "beach_waterfront", "marina": "beach_waterfront",
    "hiking_area": "natural_landscape", "state_park": "natural_landscape", "botanical_garden": "urban_leisure",
    "garden": "urban_leisure", "park": "urban_leisure", "amusement_park": "urban_leisure",
    "water_park": "adventure_sports", "adventure_sports_center": "adventure_sports",
    "historical_landmark": "heritage_monument", "historical_place": "heritage_monument", "monument": "heritage_monument",
    "market": "local_market", "farmers_market": "local_market", "observation_deck": "viewpoint",
    "scenic_spot": "viewpoint",
}
FROM_STORED = {v: k for k, v in RECOMMENDER_CATEGORY.items()}  # our exported vocabulary back to the taxonomy
_TAXONOMY_WORDS = {t: t.replace("_", " ") for t in TAXONOMY}
_SUBCATEGORY = {"hindu_temple": "temple", "church": "church", "mosque": "mosque"}

LLMCall = Callable[[str], str]  # prompt -> JSON text


@dataclass
class TaxonomyResult:
    category: Optional[str]
    subcategory: Optional[str]
    source: Optional[str]          # which record or "llm"
    confidence: Optional[str]      # rule | llm
    reason: Optional[str] = None   # taxonomy_unmapped when nothing valid was found
    safety: Optional[str] = None
    accessibility: Optional[str] = None
    monsoon_risk: Optional[str] = None
    log: list[str] = field(default_factory=list)


def _from_google(rec: SourceRecord) -> Optional[tuple[str, Optional[str]]]:
    for t in [rec.primary_type, *rec.types]:
        if t and t in GOOGLE_TYPES:
            return GOOGLE_TYPES[t], _SUBCATEGORY.get(t)
    return None


def _from_rules(rec: SourceRecord) -> Optional[tuple[str, Optional[str]]]:
    stored = next((h.split("=", 1)[1] for h in rec.hints if h.startswith("category=")), None)
    if stored in TAXONOMY:
        return stored, None
    if stored in FROM_STORED:
        return FROM_STORED[stored], None
    shim = POI(name=rec.name or "", latitude=rec.lat or 0.0, longitude=rec.lon or 0.0, sources=[rec.source],
               hints=[h for h in rec.hints if not h.startswith("category=")] + rec.types)
    cat = rule_category(shim)
    if cat:
        return cat, worship_subcategory(shim) if cat == "worship_site" else None
    return None


def _from_trigram(rec: SourceRecord) -> Optional[tuple[str, Optional[str]]]:
    for text in [*(t.replace("_", " ") for t in rec.types), rec.name or ""]:
        for cat, words in _TAXONOMY_WORDS.items():
            if text and similarity(text, words) >= TRIGRAM_THRESHOLD:
                return cat, None
    return None


def build_prompt(name: str, types: list[str], description: Optional[str], need_category: bool) -> str:
    ask = {
        "category": f"one of {list(TAXONOMY)} or null if none fits" if need_category else "null",
        "accessibility": f"one of {list(ACCESSIBILITY)}",
        "monsoon_risk": f"one of {list(MONSOON_RISK)} (landslide, flooding or slippery paths in the rains)",
        "safety": "one short sentence of safety advice for visitors, or null",
    }
    return ("You classify a tourist place in Kerala, India. Use only the information given; do not invent facts. "
            "If you are unsure, answer null or unknown. Reply with JSON only, exactly these keys: "
            f"{json.dumps(ask)}.\nPlace: {json.dumps({'name': name, 'types': types[:8], 'description': description})}")


def parse_llm(text: str) -> dict:
    """Validate the reply against the enums; anything outside them becomes None."""

    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    out: dict = {}
    if data.get("category") in TAXONOMY:
        out["category"] = data["category"]
    elif data.get("category") not in (None, "null"):
        out["rejected_category"] = str(data.get("category"))[:60]
    if data.get("accessibility") in ACCESSIBILITY:
        out["accessibility"] = data["accessibility"]
    if data.get("monsoon_risk") in MONSOON_RISK:
        out["monsoon_risk"] = data["monsoon_risk"]
    safety = data.get("safety")
    if isinstance(safety, str) and safety.strip() and safety.strip().lower() != "null":
        out["safety"] = safety.strip()[:200]
    return out


def map_taxonomy(records: list[SourceRecord], llm: Optional[LLMCall] = None,
                 description: Optional[str] = None) -> TaxonomyResult:
    """Rules over every record (Google first: most specific types), then trigram, then the LLM."""

    ordered = sorted(records, key=lambda r: {"google": 0, "osm": 1, "wikidata": 2}.get(r.source, 3))
    found: Optional[tuple[str, Optional[str], str]] = None
    for rec in ordered:
        hit = _from_google(rec) if rec.source == "google" else _from_rules(rec)
        if hit:
            found = (*hit, rec.source)
            break
    if not found:
        for rec in ordered:
            hit = _from_trigram(rec)
            if hit:
                found = (*hit, rec.source)
                break

    result = TaxonomyResult(category=found[0] if found else None, subcategory=found[1] if found else None,
                            source=found[2] if found else None, confidence=CONF_RULE if found else None)
    if found:
        result.log.append(f"rule: {found[0]} from {found[2]}")

    if llm is not None:
        name = next((r.name for r in ordered if r.name), "")
        types = sorted({t for r in ordered for t in r.types})
        try:
            answer = parse_llm(llm(build_prompt(name, types, description, need_category=not found)))
        except Exception as e:  # the LLM is optional; a failure leaves rules only, and is logged
            logger.warning("taxonomy LLM failed for %r: %s", name, e)
            answer = {}
        if not found and answer.get("category"):
            result.category, result.source, result.confidence = answer["category"], "llm", CONF_LLM
            result.log.append(f"llm: {answer['category']}")
        if answer.get("rejected_category"):
            result.log.append(f"llm answer outside the taxonomy rejected: {answer['rejected_category']}")
        result.safety = answer.get("safety")
        result.accessibility = answer.get("accessibility")
        result.monsoon_risk = answer.get("monsoon_risk")

    if result.category is None:
        result.reason = "taxonomy_unmapped"
    elif result.category == "worship_site" and result.subcategory is None:
        shim = POI(name=next((r.name for r in ordered if r.name), ""), latitude=0.0, longitude=0.0, sources=[],
                   hints=[t for r in ordered for t in r.types])
        result.subcategory = worship_subcategory(shim)
    return result
