"""Plain language -> UserPreferences fields.

Rule layer first; an optional LLM layer is validated against the same vocabulary.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Callable, Optional

from .recommendation import MODEL, TIMEOUT_S, get_llm_client

CATEGORIES = {
    "historical",
    "nature",
    "religious",
    "museum",
    "adventure",
    "wildlife",
    "shopping",
    "viewpoint",
    "beach",
    "leisure",
}

TRAVEL_MODES = {"walking", "cycling", "driving", "transit"}

WORDS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "a": 1,
    "couple": 2,
    # Common Hinglish & Malayalam (Latin script) number words
    "ek": 1,
    "teen": 3,
    "char": 4,
    "paanch": 5,
    "onnu": 1,
    "randu": 2,
    "moonu": 3,
    "naalu": 4,
    "anju": 5,
}

SYNONYMS = {  # words people use -> (interest, category)
    "tea": ("tea", "museum"),
    "chai": ("tea", "museum"),
    "chaya": ("tea", "museum"),
    "thottam": ("tea", "museum"),
    "waterfall": ("nature", "nature"),
    "waterfalls": ("nature", "nature"),
    "waterfal": ("nature", "nature"),
    "watrfall": ("nature", "nature"),
    "jharna": ("nature", "nature"),
    "vellachattam": ("nature", "nature"),
    "vellachaattam": ("nature", "nature"),
    "trek": ("trekking", "adventure"),
    "trekking": ("trekking", "adventure"),
    "treking": ("trekking", "adventure"),
    "treck": ("trekking", "adventure"),
    "hiking": ("trekking", "adventure"),
    "hike": ("trekking", "adventure"),
    "adventure": ("adventure", "adventure"),
    "photo": ("photography", "viewpoint"),
    "photos": ("photography", "viewpoint"),
    "photography": ("photography", "viewpoint"),
    "photograpy": ("photography", "viewpoint"),
    "sunrise": ("photography", "viewpoint"),
    "sunset": ("photography", "viewpoint"),
    "view": ("nature", "viewpoint"),
    "views": ("nature", "viewpoint"),
    "viewpoint": ("nature", "viewpoint"),
    "viewpoints": ("nature", "viewpoint"),
    "viewpont": ("nature", "viewpoint"),
    "hill": ("nature", "nature"),
    "hills": ("nature", "nature"),
    "pahad": ("nature", "viewpoint"),
    "pahar": ("nature", "viewpoint"),
    "mala": ("nature", "viewpoint"),
    "wildlife": ("wildlife", "wildlife"),
    "wildilfe": ("wildlife", "wildlife"),
    "animals": ("wildlife", "wildlife"),
    "elephants": ("wildlife", "wildlife"),
    "safari": ("wildlife", "wildlife"),
    "jungle": ("wildlife", "wildlife"),
    "kadu": ("wildlife", "wildlife"),
    "kaadu": ("wildlife", "wildlife"),
    "history": ("history", "historical"),
    "histroy": ("history", "historical"),
    "historical": ("history", "historical"),
    "heritage": ("heritage", "historical"),
    "hertiage": ("heritage", "historical"),
    "itihaas": ("history", "historical"),
    "charithram": ("history", "historical"),
    "temple": ("religious", "religious"),
    "temples": ("religious", "religious"),
    "mandir": ("religious", "religious"),
    "ambalam": ("religious", "religious"),
    "kshetram": ("religious", "religious"),
    "church": ("religious", "religious"),
    "churches": ("religious", "religious"),
    "palli": ("religious", "religious"),
    "religious": ("religious", "religious"),
    "museum": ("museum", "museum"),
    "museums": ("museum", "museum"),
    "musium": ("museum", "museum"),
    "muesum": ("museum", "museum"),
    "shopping": ("shopping", "shopping"),
    "shoping": ("shopping", "shopping"),
    "spices": ("shopping", "shopping"),
    "spice": ("shopping", "shopping"),
    "market": ("shopping", "shopping"),
    "bazaar": ("shopping", "shopping"),
    "kharidari": ("shopping", "shopping"),
    "beach": ("beach", "beach"),
    "beaches": ("beach", "beach"),
    "relax": ("leisure", "leisure"),
    "relaxing": ("leisure", "leisure"),
    "rest": ("leisure", "leisure"),
    "chill": ("leisure", "leisure"),
    "leisure": ("leisure", "leisure"),
    "peaceful": ("leisure", "leisure"),
    "aaram": ("leisure", "leisure"),
    "aram": ("leisure", "leisure"),
    "nature": ("nature", "nature"),
    "natrue": ("nature", "nature"),
    "garden": ("nature", "nature"),
    "gardens": ("nature", "nature"),
    "lake": ("nature", "nature"),
    "dam": ("nature", "nature"),
    "forest": ("nature", "nature"),
}

BUDGET_WORDS = {
    "low": 3000,
    "cheap": 3000,
    "budget": None,
    "medium": 6000,
    "mid": 6000,
    "high": 12000,
    "luxury": 12000,
}

WEEKDAYS = [
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
]

MONTHS = {
    m: i + 1
    for i, m in enumerate(
        ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
    )
}

DESTINATIONS = {
    "munnar": "Munnar",
    "munar": "Munnar",
    "munnaar": "Munnar",
    "thekkady": "Thekkady",
    "alleppey": "Alleppey",
    "alappuzha": "Alleppey",
    "kochi": "Kochi",
    "varkala": "Varkala",
    "wayanad": "Wayanad",
}

REQUIRED_FIELDS = ["destination", "start_date", "number_of_days", "budget", "interests"]


@dataclass
class ParsedPreferences:
    """Output of parsing plain-language trip preferences."""

    preferences: dict = field(default_factory=dict)
    missing: list[str] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)
    source: str = "rules"


def _num(tok: str) -> Optional[int]:
    return int(tok) if tok.isdigit() else WORDS.get(tok)


def _extract_days(t: str) -> Optional[int]:
    m = re.search(r"\b(\w+)[- ](?:days?|din|divasam)\b", t)
    if m and _num(m.group(1)):
        return _num(m.group(1))

    nd = (
        re.search(r"\b\d+\s*n\s*[/\- ]?\s*(\d+)\s*d\b", t)
        or re.search(r"\b(\d+)\s*d\s*[/\- ]?\s*\d+\s*n\b", t)
    )
    if nd:
        return int(nd.group(1))

    if "weekend" in t:
        return 2

    return None


def _extract_group_size(t: str) -> Optional[int]:
    g = (
        re.search(r"\b(\w+)\s+(?:of us|friends|people|persons|pax|members|log|peru|aalkar)\b", t)
        or re.search(r"\b(?:family|group|party) of (\w+)\b", t)
    )
    if g and _num(g.group(1)):
        return _num(g.group(1))
    if re.search(r"\b(solo|alone|myself|akele|ottakku|ottaykku)\b", t):
        return 1
    if re.search(r"\b(couple|wife|husband|partner)\b", t):
        return 2
    return None


def _extract_budget(t: str, assume: list[str]) -> Optional[float]:
    m = (
        re.search(
            r"(?:under|around|about|upto|up to|within|max|budget of|budget)\s*"
            r"(?:rs\.?|inr|₹)?\s*(\d[\d,]*)(?:\s*(k))?\b",
            t,
        )
        or re.search(r"(?:rs\.?|inr|₹)\s*(\d[\d,]*)(?:\s*(k))?\b", t)
    )
    if m:
        amount = float(m.group(1).replace(",", ""))
        if m.group(2):
            amount *= 1000.0
        if amount > 0:
            return amount

    for word, value in BUDGET_WORDS.items():
        if value and re.search(rf"\b{word}\b", t):
            assume.append(f"'{word}' budget taken as {value} INR in total")
            return float(value)

    return None


def _extract_start_date(t: str, today: date) -> Optional[str]:
    d: Optional[date] = None
    m = re.search(
        r"\b(\d{1,2})(?:st|nd|rd|th)?\s+"
        r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b",
        t,
    )
    if m:
        month = MONTHS[m.group(2)]
        day = int(m.group(1))
        try:
            d = date(today.year, month, day)
            if d < today:
                d = date(today.year + 1, month, day)
        except ValueError:
            d = None
    elif re.search(r"\b(tomorrow|tmrw|tomorow|nale)\b", t):
        d = today + timedelta(days=1)
    else:
        for i, wd in enumerate(WEEKDAYS):
            if re.search(rf"\b(next |this )?{wd}\b", t):
                d = today + timedelta(days=(i - today.weekday()) % 7 or 7)
                break

    return d.isoformat() if d else None


def _extract_travel_mode(t: str) -> Optional[str]:
    if re.search(r"\b(walk|walks|walking|on foot)\b", t):
        return "walking"
    if re.search(r"\b(cycling|cycle|bicycle)\b", t):
        return "cycling"
    if re.search(r"\b(driving|drive|car|cab|taxi)\b", t):
        return "driving"
    if re.search(r"\b(transit|bus|train)\b", t):
        return "transit"
    return None


def _rules(text: str, today: date) -> ParsedPreferences:
    """Rules-first extraction that works offline and never raises on odd input."""

    t = str(text or "").lower()
    out: dict = {}
    assume: list[str] = []

    days = _extract_days(t)
    if days is not None and 1 <= days <= 30:
        out["number_of_days"] = days

    group_size = _extract_group_size(t)
    if group_size is not None and 1 <= group_size <= 30:
        out["group_size"] = group_size

    budget = _extract_budget(t, assume)
    if budget is not None:
        out["budget"] = budget

    interests: list[str] = []
    cats: list[str] = []
    for word in re.findall(r"[a-z]+", t):
        if word in SYNONYMS:
            interest, cat = SYNONYMS[word]
            if interest not in interests:
                interests.append(interest)
            if cat not in cats:
                cats.append(cat)

    if interests:
        out["interests"] = interests
        out["preferred_categories"] = [c for c in cats if c in CATEGORIES]

    start_date = _extract_start_date(t, today)
    if start_date:
        out["start_date"] = start_date

    if re.search(
        r"\b(wheelchair|elderly|accessible|old parents|grandparents|senior|seniors|mobility)\b",
        t,
    ):
        out["accessibility_required"] = True

    for key, canonical in DESTINATIONS.items():
        if re.search(rf"\b{key}\b", t):
            out["destination"] = canonical
            break

    travel_mode = _extract_travel_mode(t)
    if travel_mode:
        out["travel_mode"] = travel_mode

    missing = [k for k in REQUIRED_FIELDS if k not in out]
    return ParsedPreferences(out, missing, assume, "rules")


def _strip_code_fences(raw: str) -> str:
    content = raw.strip()
    if content.startswith("```"):
        lines = content.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        content = "\n".join(lines).strip()
    return content


def _clean_llm(raw: str) -> dict:
    """Validate Gemini JSON output against allowed fields and vocabularies."""

    if not isinstance(raw, str):
        raise ValueError("LLM reply must be a string")

    data = json.loads(_strip_code_fences(raw))
    if not isinstance(data, dict):
        raise ValueError("not an object")

    out: dict = {}
    for k in ("destination", "start_date", "daily_start_time", "daily_end_time", "currency"):
        val = data.get(k)
        if isinstance(val, str) and val.strip():
            out[k] = val.strip()

    for k in ("number_of_days", "group_size"):
        val = data.get(k)
        if isinstance(val, int) and not isinstance(val, bool) and 1 <= val <= 30:
            out[k] = val

    budget_val = data.get("budget")
    if (
        isinstance(budget_val, (int, float))
        and not isinstance(budget_val, bool)
        and math.isfinite(budget_val)
        and budget_val > 0
    ):
        out["budget"] = float(budget_val)

    if isinstance(data.get("travel_mode"), str) and data["travel_mode"] in TRAVEL_MODES:
        out["travel_mode"] = data["travel_mode"]

    if isinstance(data.get("preferred_categories"), list):
        out["preferred_categories"] = [
            c for c in data["preferred_categories"] if isinstance(c, str) and c in CATEGORIES
        ]

    if isinstance(data.get("interests"), list):
        out["interests"] = [
            str(i).strip().lower()
            for i in data["interests"]
            if isinstance(i, str) and i.strip()
        ][:8]

    if isinstance(data.get("accessibility_required"), bool):
        out["accessibility_required"] = data["accessibility_required"]

    return out


def parse_preferences(
    text: str,
    today: date,
    llm: Optional[Callable[[str], str]] = None,
) -> ParsedPreferences:
    """Parse plain-language travel text into UserPreferences fields."""

    try:
        base = _rules(text, today)
    except Exception:
        base = ParsedPreferences({}, list(REQUIRED_FIELDS), [], "rules")

    if llm is None:
        return base

    try:
        extra = _clean_llm(llm(text))
    except Exception:
        return base

    merged = {**base.preferences, **extra}
    missing = [k for k in REQUIRED_FIELDS if k not in merged]
    return ParsedPreferences(merged, missing, base.assumptions, "llm")


def gemini_nl(text: str) -> str:
    """Optional Gemini layer: send plain-language text and return raw JSON string."""

    allowed_categories = ", ".join(sorted(CATEGORIES))
    allowed_modes = ", ".join(sorted(TRAVEL_MODES))
    system_prompt = (
        "Return only valid JSON (no Markdown fences) with any of these keys: "
        "destination, start_date (YYYY-MM-DD), number_of_days (integer 1-30), "
        "group_size (integer 1-30), budget (positive number), currency, "
        "daily_start_time (HH:MM), daily_end_time (HH:MM), "
        f"travel_mode (one of: {allowed_modes}), "
        f"preferred_categories (array using only: {allowed_categories}), "
        "interests (array of short lowercase keywords), "
        "accessibility_required (boolean). "
        "Only include fields mentioned or clearly implied by the text."
    )

    response = get_llm_client().chat.completions.create(
        model=MODEL,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": str(text or "")},
        ],
        temperature=0.1,
        max_tokens=500,
        timeout=TIMEOUT_S,
    )

    if not response.choices:
        return ""
    return response.choices[0].message.content or ""
