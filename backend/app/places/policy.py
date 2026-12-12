"""When Google Places may be called, for which field groups, and how long each group stays fresh (spec 11, section 4).

Never in bulk and never for the whole candidate pool. Only these triggers:
  plan_commit    a trip is saved: its stops only, G1 + G2 + G3 when missing or expired
  day_of_travel  navigation starts: today's remaining stops, G1 status + today's hours, once a day per stop
  sheet_open     the user opens a stop sheet: cached/free data at once, missing groups in the background
  refresh        the user taps "Refresh details": all display groups, at most once per place per hour
  user_add       the user adds a place (search, editor): G1 + G2 for that place only

Group TTLs (days, each clamped to PLACES_GOOGLE_MAX_DAYS, itself at most 30: Google lets us keep only the place id
indefinitely; latitude/longitude at most 30 days, and we hold every other Google field to the same limit):
  G1 status 7 (1 for today's stops)   G2 hours 7 (today's current hours 1)   G3 rating/price 30   G4 contact 30
Past its TTL a group is "stale": still shown, marked "may be out of date", ranked below OpenStreetMap and Wikidata.
Past the maximum it is deleted (the place id stays).
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta
from typing import Iterable, Optional

from .fields import G1, G2, G3, G4, GROUPS

PLAN_COMMIT, DAY_OF_TRAVEL, SHEET_OPEN, REFRESH, USER_ADD = "plan_commit", "day_of_travel", "sheet_open", "refresh", "user_add"
TRIGGERS = (PLAN_COMMIT, DAY_OF_TRAVEL, SHEET_OPEN, REFRESH, USER_ADD)

PURPOSE_GROUPS: dict[str, tuple[str, ...]] = {
    PLAN_COMMIT: (G1, G2, G3),
    DAY_OF_TRAVEL: (G1, G2),
    SHEET_OPEN: (G1, G2, G3, G4),
    REFRESH: (G1, G2, G3, G4),
    USER_ADD: (G1, G2),
}

GOOGLE_MAX_DAYS = 30          # never above this, whatever the env says
NO_MATCH_DAYS = 30            # "no Google result near this place" is remembered this long
REFUSED_RETRY = timedelta(hours=1)  # after a budget refusal, do not ask again for an hour
REFRESH_EVERY_MIN = 60        # "Refresh details": once per place per hour

# Curated field -> the group that brings it from Google (for provenance and ages).
FIELD_GROUP = {"name": G1, "status": G1, "maps_url": G1, "address": G1, "location": G1,
               "opening_hours": G2, "rating": G3, "rating_count": G3, "price_level": G3,
               "phone": G4, "website": G4}


def _env_days(name: str, default: int) -> int:
    try:
        return int((os.getenv(name) or "").strip() or default)
    except ValueError:
        return default


def max_days() -> int:
    return max(1, min(GOOGLE_MAX_DAYS, _env_days("PLACES_GOOGLE_MAX_DAYS", GOOGLE_MAX_DAYS)))


def ttl(group: str, today: bool = False) -> timedelta:
    """How long a group stays fresh; never above the terms maximum."""
    defaults = {G1: ("PLACES_TTL_STATUS_DAYS", 7), G2: ("PLACES_TTL_HOURS_DAYS", 7),
                G3: ("PLACES_TTL_RATING_DAYS", 30), G4: ("PLACES_TTL_CONTACT_DAYS", 30)}
    name, default = defaults[group]
    days = 1 if today and group in (G1, G2) else _env_days(name, default)
    return timedelta(days=max(1, min(days, max_days())))


def groups_for(trigger: str) -> tuple[str, ...]:
    return PURPOSE_GROUPS[trigger]


def _at(value: Optional[str]) -> Optional[datetime]:
    return datetime.fromisoformat(value) if value else None


def fresh(state: dict, group: str, now: datetime, today: bool = False) -> bool:
    at = _at((state.get("groups") or {}).get(group))
    if at is None:
        return False
    if today and group == G2 and _at(state.get("today_hours_at")) is None:
        return False  # today's stops need today's current hours once
    if today and group == G2 and now - _at(state["today_hours_at"]) >= ttl(G2, today=True):
        return False
    return now - at < ttl(group, today)


def missing(state: dict, wanted: Iterable[str], now: datetime, today: bool = False) -> list[str]:
    """Groups that must be fetched: never fetched, or past their TTL. A fresh group is never asked for again."""
    return [g for g in wanted if not fresh(state, g, now, today)]


def blocked(state: dict, now: datetime) -> Optional[str]:
    """Why no call should be tried now: a remembered no-match, or a recent budget refusal."""
    none_until = _at(state.get("none_until"))
    if none_until and now < none_until:
        return "no_match"
    retry = _at(state.get("retry_after"))
    if retry and now < retry:
        return state.get("refused") or "budget_paused"
    return None


def purge(state: dict, now: datetime) -> dict:
    """Delete Google fields older than the maximum the terms allow (the place id is kept)."""
    limit = timedelta(days=max_days())
    groups = dict(state.get("groups") or {})
    fields = dict(state.get("fields") or {})
    for g, at in list(groups.items()):
        if now - datetime.fromisoformat(at) >= limit:
            del groups[g]
            for f in GROUPS[g]:
                fields.pop(f, None)
            if g == G2:
                fields.pop("currentOpeningHours", None)
    out = {**state, "groups": groups, "fields": fields}
    if out.get("today_hours_at") and now - datetime.fromisoformat(out["today_hours_at"]) >= limit:
        out["today_hours_at"] = None
    return out


def group_expires(state: dict, group: str, today: bool = False) -> Optional[str]:
    at = _at((state.get("groups") or {}).get(group))
    return None if at is None else (at + ttl(group, today)).isoformat(timespec="seconds")
