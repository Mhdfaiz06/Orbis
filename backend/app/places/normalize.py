"""Stage 2 helpers (schema standardisation): phone, URL, address and opening hours into one shape. Pure functions.

Unknown or unparseable input gives None (never a guess); callers keep the raw value in the source record.
"""

from __future__ import annotations

import re
from typing import Optional
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

DEFAULT_COUNTRY_CODE = "91"  # India
_TRACKING = re.compile(r"^(utm_[a-z]+|fbclid|gclid|dclid|msclkid|mc_[a-z]+|ref|ref_src|igshid|_ga)$", re.I)
_PIN = re.compile(r"\b(6[7-9]\d{4})\b")  # Kerala PIN codes 67xxxx-69xxxx
DAYS = ("sun", "mon", "tue", "wed", "thu", "fri", "sat")  # Google's day numbering: 0 = Sunday


def normalise_phone(raw: Optional[str], default_cc: str = DEFAULT_COUNTRY_CODE) -> Optional[str]:
    """E.164 ("+914862231516"), India by default. None when it cannot be a phone number."""

    if not raw or not isinstance(raw, str):
        return None
    text = raw.strip()
    first = text.split("/")[0].split(",")[0]  # "0486 2231516 / 2231517": keep the first number
    plus = first.strip().startswith("+")
    digits = re.sub(r"\D", "", first)
    if not digits:
        return None
    if plus:
        number = digits
    elif digits.startswith("00"):
        number = digits[2:]
    elif digits.startswith("0"):
        number = default_cc + digits[1:]
    elif len(digits) == 10:
        number = default_cc + digits
    elif len(digits) == 12 and digits.startswith(default_cc):
        number = digits
    else:
        return None
    if not 10 <= len(number) <= 15:
        return None
    if number.startswith(default_cc) and len(number) != len(default_cc) + 10:
        return None  # Indian numbers are 10 digits after +91 (landlines with STD code included)
    return "+" + number


def normalise_url(raw: Optional[str]) -> Optional[str]:
    """https, lower-case host, tracking parameters removed, no fragment. None when there is no host."""

    if not raw or not isinstance(raw, str):
        return None
    text = raw.strip()
    if not re.match(r"^[a-z][a-z0-9+.-]*://", text, re.I):
        text = "https://" + text
    try:
        parts = urlsplit(text)
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https"):
        return None
    host = (parts.hostname or "").lower()
    if not host or "." not in host or " " in host:
        return None
    netloc = host + (f":{parts.port}" if parts.port and parts.port not in (80, 443) else "")
    query = urlencode([(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if not _TRACKING.match(k)])
    path = parts.path if parts.path not in ("", "/") else ""
    return urlunsplit(("https", netloc, path, query, ""))


def url_host(url: Optional[str]) -> Optional[str]:
    if not url:
        return None
    host = (urlsplit(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host or None


def normalise_address(raw: Optional[str]) -> Optional[dict]:
    """{"line": one line, "parts": {...}} from a formatted address; parts only where they are recognisable."""

    if not raw or not isinstance(raw, str) or not raw.strip():
        return None
    line = re.sub(r"\s+", " ", raw.strip())
    parts: dict = {}
    pin = _PIN.search(line)
    if pin:
        parts["postal_code"] = pin.group(1)
    if re.search(r"\bkerala\b", line, re.I):
        parts["state"] = "Kerala"
    if re.search(r"\bindia\b", line, re.I):
        parts["country"] = "IN"
    chunks = [c.strip() for c in line.split(",") if c.strip()]
    locality = [c for c in chunks if not re.search(r"\d{6}|kerala|india", c, re.I)]
    if locality:
        parts["locality"] = locality[-1]
    return {"line": line, "parts": parts}


def _hhmm(hour: int, minute: int) -> str:
    return f"{hour:02d}:{minute:02d}"


def google_hours(regular: Optional[dict], current: Optional[dict] = None) -> Optional[dict]:
    """Google Places (New) regularOpeningHours/currentOpeningHours into
    {"periods": [{"day": "mon", "open": "09:00", "close": "17:00"}], "open_now": bool|None, "special_days": [...],
     "text": [...]} or None."""

    if not regular or not isinstance(regular, dict):
        return None
    periods = []
    for p in regular.get("periods") or []:
        o, c = p.get("open") or {}, p.get("close")
        if "day" not in o:
            continue
        if c is None:  # open 24 hours (Google sends an open with no close)
            periods.append({"day": DAYS[o["day"] % 7], "open": "00:00", "close": "24:00"})
            continue
        periods.append({"day": DAYS[o["day"] % 7], "open": _hhmm(o.get("hour", 0), o.get("minute", 0)),
                        "close": _hhmm(c.get("hour", 0), c.get("minute", 0))})
    if not periods:
        return None
    special = []
    for d in (current or {}).get("specialDays") or []:
        date = d.get("date") or {}
        if {"year", "month", "day"} <= set(date):
            special.append(f"{date['year']:04d}-{date['month']:02d}-{date['day']:02d}")
    open_now = (current or {}).get("openNow")
    return {"periods": periods, "open_now": open_now if isinstance(open_now, bool) else None,
            "special_days": special, "text": list(regular.get("weekdayDescriptions") or [])}


_OSM_DAYS = {"mo": "mon", "tu": "tue", "we": "wed", "th": "thu", "fr": "fri", "sa": "sat", "su": "sun"}
_OSM_ORDER = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


def osm_hours(raw: Optional[str]) -> Optional[dict]:
    """The common OSM opening_hours forms ("Mo-Su 09:00-17:00", "Mo-Fr 10:00-17:00; Sa 10:00-13:00", "24/7").
    Anything else gives None (the raw text stays in the source record)."""

    if not raw or not isinstance(raw, str):
        return None
    text = raw.strip()
    if text == "24/7":
        return {"periods": [{"day": d, "open": "00:00", "close": "24:00"} for d in _OSM_ORDER], "open_now": None,
                "special_days": [], "text": [text]}
    periods = []
    for rule in [r.strip() for r in text.split(";") if r.strip()]:
        m = re.fullmatch(r"((?:Mo|Tu|We|Th|Fr|Sa|Su)(?:-(?:Mo|Tu|We|Th|Fr|Sa|Su))?(?:,(?:Mo|Tu|We|Th|Fr|Sa|Su)(?:-(?:Mo|Tu|We|Th|Fr|Sa|Su))?)*)"
                         r"\s+(\d{2}:\d{2})-(\d{2}:\d{2})", rule)
        if not m:
            return None
        days: list[str] = []
        for part in m.group(1).split(","):
            a, _, b = part.partition("-")
            ia, ib = _OSM_ORDER.index(_OSM_DAYS[a.lower()]), _OSM_ORDER.index(_OSM_DAYS[(b or a).lower()])
            span = range(ia, ib + 1) if ia <= ib else list(range(ia, 7)) + list(range(0, ib + 1))
            days += [_OSM_ORDER[i] for i in span]
        for d in days:
            periods.append({"day": d, "open": m.group(2), "close": m.group(3)})
    return {"periods": periods, "open_now": None, "special_days": [], "text": [text]} if periods else None


def hours_today(hours: Optional[dict], weekday: int) -> Optional[list[dict]]:
    """Periods for a Python weekday (0 = Monday)."""

    if not hours:
        return None
    day = _OSM_ORDER[weekday]
    return [p for p in hours.get("periods", []) if p["day"] == day]
