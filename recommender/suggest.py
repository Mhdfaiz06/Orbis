from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable, Literal, Optional

from pydantic import BaseModel, Field

from .canned import _category_score, _interest_score, _interest_tokens
from .shortlist import DEFAULT_OPENING, _env_float, _env_int


SUGGEST_MAX_EXTRA_MINUTES = _env_float("SUGGEST_MAX_EXTRA_MINUTES", 25.0)
SUGGEST_LIMIT = _env_int("SUGGEST_LIMIT", 5)
SUGGEST_MAX_LIMIT = 8
SUGGEST_MIN_FEASIBLE = 3

W_RANK = 0.40
W_DETOUR = 0.20
W_CONDITION = 0.20
W_INTEREST = 0.10
W_VARIETY = 0.10

SHORTLIST_RANK_FACTOR = 0.8
REGION_RANK_FACTOR = 0.6
NOT_INTERESTED_CATEGORY_WEIGHT = 0.5
TOO_FAR_FACTOR = 0.5
QUIET_BONUS = 0.15
PEAK_CONDITION_FACTOR = 0.25
CLOSES_SOON_MINUTES = 30

REASONS = ("not_interested", "too_far", "too_expensive", "been_there", "too_crowded", "other")
CLOSED_STATUSES = {"closed", "seasonal_closure"}


@dataclass
class Slot:
    day: int
    index: int
    earliest: datetime
    latest_end: datetime
    prev_poi_id: Optional[str] = None
    next_poi_id: Optional[str] = None


@dataclass
class NeutralConditions:
    status: str = "open"
    opens: Optional[str] = None
    closes: Optional[str] = None
    fit: float = 1.0
    flags: list = field(default_factory=list)
    queue_minutes: int = 0


def _neutral_conditions(poi: dict, start: datetime, end: datetime) -> NeutralConditions:
    return NeutralConditions()


@dataclass
class SuggestContext:
    candidates: list[dict]
    ranking: dict[str, float]
    preferences: dict
    in_itinerary: set[str]
    rejected: set[str]
    session_prefs: dict
    feasibility: Callable[[Slot, dict], Optional[dict]]
    conditions: Optional[Callable[[dict, datetime, datetime], object]] = None
    shortlist_ids: Optional[set[str]] = None
    shortlist_relevance: dict[str, float] = field(default_factory=dict)
    removed: Optional[dict] = None
    rain_windows: list[tuple[datetime, datetime]] = field(default_factory=list)


class SuggestionSlot(BaseModel):
    day: int
    index: int
    arrival: str = Field(pattern=r"^\d{2}:\d{2}$")
    departure: str = Field(pattern=r"^\d{2}:\d{2}$")
    extra_minutes: int
    extra_km: float
    extra_cost: float


class SuggestionFlag(BaseModel):
    code: Literal["open", "indoor", "quiet", "peak", "rain_ok", "closes_soon"]
    source: Literal["curated", "estimate", "forecast"]


class Suggestion(BaseModel):
    poi_id: str
    name: str
    category: str
    subcategory: Optional[str] = None
    lat: float
    lon: float
    source: Literal["recommender", "shortlist", "region"]
    rank_score: float = Field(ge=0, le=1)
    slot: SuggestionSlot
    flags: list[SuggestionFlag]
    reason: str
    estimates: list[str]


def normalise_ranking(scores: dict[str, float], scale: float = 10.0) -> dict[str, float]:
    """Recommender scores (0..scale) -> 0..1."""

    return {poi_id: min(1.0, max(0.0, score / scale)) for poi_id, score in scores.items()}


def apply_reason(ctx: SuggestContext, reason: Optional[str]) -> None:
    """Record what a removal reason means for later suggestions in this itinerary lineage."""

    if reason is not None and reason not in REASONS:
        raise ValueError(f"Unknown removal reason '{reason}'. Expected one of: {', '.join(REASONS)}.")

    removed = ctx.removed
    prefs = ctx.session_prefs

    if reason == "not_interested" and removed is not None:
        weights = prefs.setdefault("category_weights", {})
        weights[removed["category"]] = NOT_INTERESTED_CATEGORY_WEIGHT

        if removed.get("subcategory"):
            excluded = prefs.setdefault("excluded_subcategories", [])

            if removed["subcategory"] not in excluded:
                excluded.append(removed["subcategory"])

        ctx.rejected.add(removed["poi_id"])

    if reason == "been_there" and removed is not None:
        ctx.rejected.add(removed["poi_id"])

    if reason == "too_far":
        prefs["max_extra_minutes"] = SUGGEST_MAX_EXTRA_MINUTES * TOO_FAR_FACTOR

    if reason == "too_crowded":
        prefs["prefer_quiet"] = True


def _hhmm(value: datetime) -> str:
    return value.strftime("%H:%M")


def _minutes(hhmm: str) -> int:
    hours, minutes = hhmm.split(":")
    return int(hours) * 60 + int(minutes)


def _data_source(poi: dict) -> str:
    """'curated' only when an override with a real source (a URL) backs the place."""

    return "curated" if poi.get("override_source") not in (None, "", "estimate") else "estimate"


def estimates(poi: dict) -> list[str]:
    """Fields whose value is an estimate (or a default), not a checked fact."""

    verified = bool(poi.get("override_source")) and poi["override_source"] != "estimate"
    fields = []

    if not poi.get("entry_cost_known") or not verified:
        fields.append("entry_cost")

    if not verified:
        fields.append("duration")

    if not poi.get("opening_windows") or not verified:
        fields.append("opening_hours")

    return fields


def _closing_time(poi: dict, arrival: datetime) -> Optional[str]:
    minute = arrival.hour * 60 + arrival.minute

    for start, end in poi.get("opening_windows") or [DEFAULT_OPENING]:
        if _minutes(start) <= minute < _minutes(end):
            return end

    return None


def _overlaps(start: datetime, end: datetime, windows: list[tuple[datetime, datetime]]) -> bool:
    return any(start < w_end and w_start < end for w_start, w_end in windows)


def _flag_codes(conditions) -> dict[str, dict]:
    return {flag["code"]: flag for flag in getattr(conditions, "flags", []) or []}


def _interest(poi: dict, tokens: set[str], preferred: set[str]) -> float:
    interest, _ = _interest_score({"name": poi["name"], "description": poi.get("description", ""), "category": poi["category"]}, tokens)
    category = _category_score(poi, preferred)
    return (interest / 3 + category / 2) / 2


def _category_cap(ctx: SuggestContext) -> Optional[int]:
    needed_keys = {"daily_start_time", "daily_end_time", "number_of_days"}

    if not needed_keys <= set(ctx.preferences):
        return None

    from .service import category_cap

    return category_cap(ctx.preferences, ctx.candidates)


def _itinerary_categories(ctx: SuggestContext) -> dict[str, int]:
    counts: dict[str, int] = {}

    for poi in ctx.candidates:
        if poi["poi_id"] in ctx.in_itinerary:
            counts[poi["category"]] = counts.get(poi["category"], 0) + 1

    return counts


def _rank(ctx: SuggestContext, poi: dict, tokens: set[str], preferred: set[str]) -> tuple[str, float]:
    poi_id = poi["poi_id"]

    if poi_id in ctx.ranking:
        return "recommender", min(1.0, max(0.0, ctx.ranking[poi_id]))

    in_shortlist = ctx.shortlist_ids is None or poi_id in ctx.shortlist_ids

    if in_shortlist:
        relevance = ctx.shortlist_relevance.get(poi_id, _interest(poi, tokens, preferred))
        return "shortlist", relevance * SHORTLIST_RANK_FACTOR

    return "region", _interest(poi, tokens, preferred) * REGION_RANK_FACTOR


def _reason_text(poi: dict, fit: dict, flags: list[dict], closes: Optional[str], cost_known: bool) -> str:
    parts = []

    if closes:
        parts.append(f"Open until {closes}" + ("" if poi.get("opening_windows") else " (usual hours, estimate)"))

    extra = fit["extra_minutes"]
    parts.append(f"+{extra} min drive" if extra > 0 else "no extra driving")

    if fit["extra_cost"] > 0:
        parts.append(f"+₹{fit['extra_cost']:.0f}" + ("" if cost_known else " (estimate)"))
    elif cost_known:
        parts.append("free entry")

    codes = {f["code"] for f in flags}

    if "indoor" in codes and "rain_ok" in codes:
        parts.append("indoor, fits the rain window")
    elif "indoor" in codes:
        parts.append("indoor")

    if "quiet" in codes:
        parts.append("usually quiet then (estimate)")

    if "closes_soon" in codes:
        parts.append("closes soon after your visit")

    return " · ".join(parts)


def _evaluate(ctx: SuggestContext, slot: Slot, poi: dict, reason: Optional[str], cap: Optional[int],
              counts: dict[str, int], tokens: set[str], preferred: set[str]) -> Optional[dict]:
    prefs = ctx.session_prefs
    removed = ctx.removed

    if poi.get("subcategory") and poi["subcategory"] in prefs.get("excluded_subcategories", []):
        return None

    if reason == "too_expensive" and removed is not None and poi["entry_cost"] > removed["entry_cost"]:
        return None

    fit = ctx.feasibility(slot, poi)

    if fit is None:
        return None

    max_extra = prefs.get("max_extra_minutes", SUGGEST_MAX_EXTRA_MINUTES)

    if "max_extra_minutes" in prefs and fit["extra_minutes"] > max_extra:
        return None

    arrival, departure = fit["arrival"], fit["departure"]
    conditions = (ctx.conditions or _neutral_conditions)(poi, arrival, departure)

    if getattr(conditions, "status", "open") in CLOSED_STATUSES:
        return None

    indoor = bool(poi.get("indoor"))
    raw_flags = _flag_codes(conditions)
    rain = raw_flags.get("rain_risk")

    if not indoor and (_overlaps(arrival, departure, ctx.rain_windows) or (rain and rain.get("level") == "high")):
        return None

    data_source = _data_source(poi)
    flags = [{"code": "open", "source": data_source}]

    if indoor:
        flags.append({"code": "indoor", "source": data_source})

        if _overlaps(arrival, departure, ctx.rain_windows) or rain:
            flags.append({"code": "rain_ok", "source": "forecast"})

    for code in ("quiet", "peak"):
        if code in raw_flags:
            flags.append({"code": code, "source": raw_flags[code].get("source", "estimate")})

    closes = getattr(conditions, "closes", None) or _closing_time(poi, arrival)
    closes_soon = getattr(conditions, "status", "") == "closes_soon" or (
        closes is not None and _minutes(closes) - (departure.hour * 60 + departure.minute) <= CLOSES_SOON_MINUTES
    )

    if closes_soon:
        flags.append({"code": "closes_soon", "source": data_source})

    source, rank = _rank(ctx, poi, tokens, preferred)
    detour = min(1.0, max(0.0, 1 - fit["extra_minutes"] / max_extra))
    condition = min(1.0, max(0.0, float(getattr(conditions, "fit", 1.0))))
    quiet_bonus = 0.0

    if prefs.get("prefer_quiet"):
        if "quiet" in raw_flags:
            quiet_bonus = QUIET_BONUS
        if "peak" in raw_flags:
            condition *= PEAK_CONDITION_FACTOR

    variety = 0.0 if cap is not None and counts.get(poi["category"], 0) >= cap else 1.0
    score = (
        W_RANK * rank
        + W_DETOUR * detour
        + W_CONDITION * condition
        + W_INTEREST * _interest(poi, tokens, preferred)
        + W_VARIETY * variety
        + quiet_bonus
    ) * prefs.get("category_weights", {}).get(poi["category"], 1.0)

    return {
        "poi_id": poi["poi_id"],
        "name": poi["name"],
        "category": poi["category"],
        "subcategory": poi.get("subcategory"),
        "lat": poi["latitude"],
        "lon": poi["longitude"],
        "source": source,
        "rank_score": round(min(1.0, score), 4),
        "slot": {
            "day": slot.day,
            "index": fit.get("index", slot.index),
            "arrival": _hhmm(arrival),
            "departure": _hhmm(departure),
            "extra_minutes": int(fit["extra_minutes"]),
            "extra_km": round(float(fit["extra_km"]), 1),
            "extra_cost": float(fit["extra_cost"]),
        },
        "flags": flags,
        "reason": _reason_text(poi, fit, flags, closes, bool(poi.get("entry_cost_known"))),
        "estimates": estimates(poi),
        "_score": score,
    }


def suggest_replacements(ctx: SuggestContext, slot: Slot, reason: Optional[str], limit: int = SUGGEST_LIMIT) -> list[dict]:
    """3-5 feasible replacements for a slot, best first; deterministic, data only."""

    limit = max(1, min(limit, SUGGEST_MAX_LIMIT))
    apply_reason(ctx, reason)

    tokens = _interest_tokens(ctx.preferences.get("interests", []))
    preferred = set(ctx.preferences.get("preferred_categories", []))
    cap = _category_cap(ctx)
    counts = _itinerary_categories(ctx)
    removed_id = ctx.removed["poi_id"] if ctx.removed else None
    excluded = ctx.in_itinerary | ctx.rejected | ({removed_id} if removed_id else set())

    seen: set[str] = set()
    primary, region = [], []

    for poi in ctx.candidates:
        if poi["poi_id"] in excluded or poi["poi_id"] in seen:
            continue

        seen.add(poi["poi_id"])
        is_region = poi["poi_id"] not in ctx.ranking and ctx.shortlist_ids is not None and poi["poi_id"] not in ctx.shortlist_ids
        (region if is_region else primary).append(poi)

    def scored(pool):
        out = []

        for poi in pool:
            item = _evaluate(ctx, slot, poi, reason, cap, counts, tokens, preferred)

            if item is not None:
                out.append(item)

        return out

    results = scored(primary)

    if len(results) < SUGGEST_MIN_FEASIBLE:
        results += scored(region)

    results.sort(key=lambda s: (-round(s["_score"], 9), s["poi_id"]))

    for item in results:
        del item["_score"]

    return results[:limit]


def validate_suggestions(suggestions: list[dict]) -> list[Suggestion]:
    return [Suggestion.model_validate(s) for s in suggestions]


__all__ = [
    "Slot", "SuggestContext", "Suggestion", "NeutralConditions", "REASONS",
    "suggest_replacements", "apply_reason", "normalise_ranking", "estimates", "validate_suggestions",
]
