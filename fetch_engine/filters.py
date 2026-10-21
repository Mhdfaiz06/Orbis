"""Name-based filtering of conflated POIs (runs after dedup, before categorisation).

OSM tags are added by volunteers and are sometimes wrong (a car park tagged
``leisure=park``, a lodge tagged ``tourism=attraction``). Names are a cheap
second signal. Every dropped place is logged with its reason; nothing is
removed silently.
"""
from __future__ import annotations

import logging
import re

from .models import POI

log = logging.getLogger(__name__)

# Whole words only, so "Spice Garden" is not caught by "spa".
_EXCLUDE_WORDS = ("parking", "resort", "stay", "hotel", "lodge", "homestay", "spa", "shop", "store")
_EXCLUDE_RE = re.compile(r"\b(" + "|".join(_EXCLUDE_WORDS) + r")\b", re.IGNORECASE)
# Numbered placeholders such as "Point #9" or "Spot 3".
_PLACEHOLDER_RE = re.compile(r"^(point|spot|view\s*point)\s*#?\s*\d+$", re.IGNORECASE)
_MIN_NAME_LEN = 4  # "Tea" says nothing about the place
# Schools and colleges (often tagged as worship sites when they run a chapel).
_SCHOOL_RE = re.compile(
    r"\b(school|schools|college|polytechnic|academy|institute|university|vidyalaya|vidyalayam|kindergarten|nursery)\b",
    re.IGNORECASE,
)
# Kerala school acronyms, upper case only: GHSS, LFGHS, SMHSS, GLPS, AUPS.
_SCHOOL_ACRONYM_RE = re.compile(r"\b[A-Z]{0,6}(HSS?|LPS|UPS)\b")
# OSM fragments of a larger place ("Part of Mount Carmel Church").
_PART_OF_RE = re.compile(r"^part of\s", re.IGNORECASE)


def exclusion_reason(name: str) -> str | None:
    """Why a place with this name is not a tourist POI, or ``None`` to keep it."""
    clean = name.strip()
    match = _EXCLUDE_RE.search(clean)
    if match:
        return f"name contains '{match.group(1).lower()}'"
    if _PLACEHOLDER_RE.match(clean):
        return "placeholder name"
    school = _SCHOOL_RE.search(clean)
    if school:
        return f"name contains '{school.group(1).lower()}' (school/college)"
    if _SCHOOL_ACRONYM_RE.search(clean):
        return "school acronym in name"
    if _PART_OF_RE.match(clean):
        return "fragment of another place ('Part of ...')"
    if len(re.sub(r"[^A-Za-z0-9]", "", clean)) < _MIN_NAME_LEN:
        return "name too short to identify the place"
    return None


def drop_non_tourist(pois: list[POI]) -> list[POI]:
    kept: list[POI] = []
    for p in pois:
        reason = exclusion_reason(p.name)
        if reason:
            log.info("Dropped %r (%s): %s", p.name, p.key, reason)
        else:
            kept.append(p)
    if len(kept) < len(pois):
        log.info("Name filter dropped %d of %d POIs", len(pois) - len(kept), len(pois))
    return kept
