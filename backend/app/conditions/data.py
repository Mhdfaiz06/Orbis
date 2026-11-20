from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Iterable, Optional

from . import config
from .models import Calendar

VALID_SOURCES = ("osm", "curated", "estimate", "manual")
RAIN_PREFS = ("avoid", "ok", "prefer")
LEVELS = ("low", "medium", "high")
DAY_SETS = ("all", "weekday", "weekend", "holiday")


class ConditionDataError(ValueError):
    """A condition data file is missing a required value or has a malformed one."""


def _read(path: Path) -> dict:
    try:
        with path.open(encoding="utf-8") as f:
            return json.load(f)
    except json.JSONDecodeError as e:
        raise ConditionDataError(f"{path} is not valid JSON: {e}") from e


def _month_day(value: str, where: str) -> tuple[int, int]:
    try:
        month, day = (int(x) for x in value.split("-"))
        date(2024, month, day)
    except (ValueError, AttributeError) as e:
        raise ConditionDataError(f"Bad MM-DD '{value}' in {where}.") from e

    return month, day


def in_month_day_range(day: date, start: str, end: str) -> bool:
    """True when `day` falls in the yearly range start..end (MM-DD, inclusive); handles Dec -> Jan."""

    here = (day.month, day.day)
    lo, hi = _month_day(start, "range"), _month_day(end, "range")

    if lo <= hi:
        return lo <= here <= hi

    return here >= lo or here <= hi


def _source(value: Optional[str], default: str, where: str) -> str:
    source = value or default

    if source not in VALID_SOURCES and not str(source).startswith("http"):
        raise ConditionDataError(f"Unknown source '{source}' in {where}; use {VALID_SOURCES} or a URL.")

    return source


def _check_crowd(entries: Iterable[dict], where: str, default_source: str) -> list[dict]:
    result = []

    for entry in entries:
        if entry.get("level") not in LEVELS:
            raise ConditionDataError(f"Crowd level must be one of {LEVELS} in {where}: {entry}.")

        days = entry.get("days", "all")

        if days not in DAY_SETS and not set(str(days).split(",")) <= set(config.WEEKDAYS):
            raise ConditionDataError(f"Crowd 'days' must be one of {DAY_SETS} or weekday names in {where}: {entry}.")

        result.append({**entry, "days": days, "source": _source(entry.get("source"), default_source, where)})

    return result


def load_defaults(path: Optional[Path] = None) -> dict:
    path = path or config.DATA_DIR / "conditions" / "defaults.json"
    data = _read(path)

    if "categories" not in data or "calendar" not in data:
        raise ConditionDataError(f"{path} needs 'categories' and 'calendar'.")

    source = _source(data.get("source"), "estimate", str(path))

    for name, entry in data["categories"].items():
        entry["crowd"] = _check_crowd(entry.get("crowd", []), f"{path} ({name})", source)

        if entry.get("rain", "ok") not in RAIN_PREFS:
            raise ConditionDataError(f"'rain' must be one of {RAIN_PREFS} in {path} ({name}).")

    data["source"] = source
    return data


def load_calendar(defaults: dict) -> Calendar:
    cal = defaults.get("calendar", {})

    for vacation in cal.get("school_vacations", []):
        _month_day(vacation["from"], "school_vacations")
        _month_day(vacation["to"], "school_vacations")

    for holiday in cal.get("holidays", []):
        date.fromisoformat(holiday["date"])

        if holiday.get("crowd_level", "high") not in LEVELS:
            raise ConditionDataError(f"Bad crowd_level in holiday {holiday}.")

    return Calendar(
        holidays=list(cal.get("holidays", [])),
        school_vacations=list(cal.get("school_vacations", [])),
        season_notes=list(cal.get("season_notes", [])),
        source=defaults.get("source", "estimate"),
    )


def load_climate(region: str, data_dir: Optional[Path] = None) -> Optional[dict]:
    path = (data_dir or config.DATA_DIR) / "climate" / f"{region}.json"

    if not path.exists():
        return None

    data = _read(path)
    months = data.get("months", {})

    if sorted(months, key=int) != [str(m) for m in range(1, 13)]:
        raise ConditionDataError(f"{path} needs 'months' 1..12.")

    for month, values in months.items():
        for key in ("rain_days", "rain_mm", "fog_days", "tmin", "tmax"):
            if not isinstance(values.get(key), (int, float)):
                raise ConditionDataError(f"{path} month {month} needs a number for '{key}'.")

    data["source"] = _source(data.get("source"), "estimate", str(path))
    return data


def load_region(region: str, data_dir: Optional[Path] = None) -> Optional[dict]:
    """data/regions/<id>.json (created by the platform work, P2), or None when it does not exist yet."""

    path = (data_dir or config.DATA_DIR) / "regions" / f"{region}.json"
    return _read(path) if path.exists() else None


def _windows_by_weekday(poi: dict) -> tuple[dict[str, list[list[str]]], str]:
    source = poi.get("override_source") or "estimate"

    if poi.get("opening_hours"):
        hours = {day: [list(w) for w in poi["opening_hours"].get(day, [])] for day in config.WEEKDAYS}
        return hours, source

    windows = [list(w) for w in poi.get("opening_windows") or []]
    closed = set(poi.get("closed_weekdays", []))

    if not windows:
        windows, source = [list(config.DEFAULT_OPENING)], "estimate"

    return {day: ([] if i in closed else windows) for i, day in enumerate(config.WEEKDAYS)}, source


def poi_meta(poi: dict, defaults: dict) -> dict:
    """Condition view of a verified POI dict (after overrides), each value with its source.

    Values from the POI's override carry the override's source; anything filled from the category defaults is
    'estimate'. Nothing is invented: a missing value without a default stays empty.
    """

    category = poi.get("category", "")
    cat = defaults.get("categories", {}).get(category, {})
    own = poi.get("override_source")
    own_source = own if own else "estimate"
    hours, hours_source = _windows_by_weekday(poi)
    sources = {"opening_hours": hours_source}

    def pick(key: str, fallback=None):
        if key in poi:
            sources[key] = own_source
            return poi[key]

        if key in cat:
            sources[key] = "estimate"
            return cat[key]

        sources[key] = "estimate"
        return fallback

    crowd_own = poi.get("crowd_profile")
    crowd = _check_crowd(crowd_own, poi.get("name", ""), own_source) if crowd_own else list(cat.get("crowd", []))

    closures = []

    for closure in poi.get("seasonal_closures", []):
        _month_day(closure["from"], poi.get("name", "")), _month_day(closure["to"], poi.get("name", ""))
        closures.append({**closure, "source": _source(closure.get("source"), own_source, poi.get("name", ""))})

    rain = pick("rain", "ok")

    if rain not in RAIN_PREFS:
        raise ConditionDataError(f"'rain' must be one of {RAIN_PREFS} for {poi.get('name')}.")

    return {
        "poi_id": poi["poi_id"],
        "name": poi.get("name", ""),
        "category": category,
        "subcategory": poi.get("subcategory"),
        "indoor": bool(poi.get("indoor")),
        "outdoor": bool(poi.get("outdoor", not poi.get("indoor"))),
        "opening_hours": hours,
        "seasonal_closures": closures,
        "closures": list(poi.get("closures", [])),
        "best_months": list(pick("best_months", []) or []),
        "avoid_months": list(pick("avoid_months", []) or []),
        "crowd_profile": crowd,
        "queue_minutes": pick("queue_minutes", {}) or {},
        "rain": rain,
        "fog_sensitive": bool(pick("fog_sensitive", False)),
        "sources": sources,
    }


def meta_from_scheduler_poi(poi, defaults: dict, extra: Optional[dict] = None) -> dict:
    """Condition view of a scheduler POI (what StoredItinerary keeps), plus optional condition keys."""

    windows = [[w.start.strftime("%H:%M"), w.end.strftime("%H:%M")] for w in poi.opening_windows]
    closed = [d for d in range(7) if d not in poi.operating_days]
    row = {
        "poi_id": poi.id,
        "name": poi.name,
        "category": poi.categories[0] if poi.categories else "",
        "indoor": poi.indoor,
        "outdoor": poi.outdoor,
        "opening_windows": windows,
        "closed_weekdays": closed,
        **(extra or {}),
    }
    return poi_meta(row, defaults)


def seasonal_closure_on(poi: dict, day: date) -> Optional[dict]:
    """The seasonal closure (from a POI dict or meta) covering `day`, if any."""

    return next(
        (c for c in poi.get("seasonal_closures", []) if in_month_day_range(day, c["from"], c["to"])),
        None,
    )
