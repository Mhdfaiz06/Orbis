"""Discover service (M3): offline candidate sourcing, exclusions, Gem Score, MMR, and exploration slot."""

from __future__ import annotations

import calendar
from datetime import date, datetime
from pathlib import Path
from typing import Any, Mapping, Optional

from fetch_engine.enrichment.climate_hazard import poi_closed_in_month
from recommender.canned import INTEREST_CATEGORIES, _interest_score, _interest_tokens
from recommender.gem import (
    month_baseline_hazard,
    _lookup_signal,
    load_gem_config,
    load_signal_index,
    score_candidate_gem,
    summarize_place_stats,
)
from recommender.scoring import calculate_fit_score
from recommender.shortlist import fits_trip_days, seasonal_closure_reason

from .poi_repository import load_region_pois, load_region_pois_with_imports

DISCOVER_LIMIT = 12
EXPLORATION_INTERVAL = 5
MAX_EXPLORATION_VIEWS = 2.0

_EXTRA_INTEREST_CATEGORIES = {
    "waterfall": {"nature"},
    "waterfalls": {"nature"},
    "tea": {"museum", "nature"},
    "hill": {"viewpoint", "nature"},
    "hills": {"viewpoint", "nature"},
    "garden": {"nature", "leisure"},
    "gardens": {"nature", "leisure"},
    "boating": {"leisure", "nature"},
    "lake": {"nature", "leisure"},
    "dam": {"nature", "viewpoint"},
}


def _month_name(month: int) -> str:
    return calendar.month_name[month] if 1 <= month <= 12 else f"Month {month}"


def _parse_interests(interests: Optional[str | list[str]]) -> list[str]:
    if not interests:
        return []
    if isinstance(interests, str):
        return [part.strip() for part in interests.split(",") if part.strip()]
    return [str(part).strip() for part in interests if str(part).strip()]


def _expand_categories(interests: list[str]) -> set[str]:
    tokens = _interest_tokens(interests)
    cats: set[str] = set()
    for token in tokens:
        cats |= INTEREST_CATEGORIES.get(token, set())
        cats |= _EXTRA_INTEREST_CATEGORIES.get(token, set())
    return cats


def _place_stats_by_month(rows: list[dict], month: int) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {}
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        key = row.get("poi_key") or row.get("poi_id")
        if not isinstance(key, str) or not key.strip():
            continue
        if row.get("month"):
            try:
                if date.fromisoformat(str(row["month"])[:10]).month != month:
                    continue
            except ValueError:
                pass
        adds = float(row.get("adds") or 0.0)
        visits = float(row.get("visits") or 0.0)
        entry = out.setdefault(key.strip(), {"adds": 0.0, "visits": 0.0, "activity": 0.0})
        entry["adds"] += max(0.0, adds)
        entry["visits"] += max(0.0, visits)
        entry["activity"] = entry["adds"] + entry["visits"]
    return out


def _co_visit_partners(co_visits: list[dict], in_trip_ids: set[str]) -> dict[str, float]:
    if not co_visits or not in_trip_ids:
        return {}
    scores: dict[str, float] = {}
    for row in co_visits:
        if not isinstance(row, Mapping):
            continue
        a, b = row.get("poi_a"), row.get("poi_b")
        count = float(row.get("count") or 0.0)
        if count <= 0 or not isinstance(a, str) or not isinstance(b, str):
            continue
        if a in in_trip_ids and b not in in_trip_ids:
            scores[b] = scores.get(b, 0.0) + count
        elif b in in_trip_ids and a not in in_trip_ids:
            scores[a] = scores.get(a, 0.0) + count
    return scores


def _is_closed_for_discover(poi: Mapping[str, Any], month: int, trip_prefs: Optional[dict]) -> bool:
    if trip_prefs and trip_prefs.get("start_date"):
        if seasonal_closure_reason(dict(poi), trip_prefs) is not None:
            return True
        if not fits_trip_days(dict(poi), trip_prefs):
            return True
    return poi_closed_in_month(dict(poi), month)


def _build_badges(facts: Mapping[str, Any], month: int) -> list[dict[str, str]]:
    badges: list[dict[str, str]] = []
    m_name = _month_name(month)
    demand = facts.get("demand_index")
    hazard_level = facts.get("hazard_level")

    if demand is not None:
        if demand >= 0.65 and hazard_level in (None, "low"):
            badges.append({"kind": "season", "text": f"Good in {m_name} (estimated demand)", "level": "ok"})
        elif demand < 0.45:
            badges.append({"kind": "season", "text": f"Off-peak in {m_name} (estimated demand)", "level": "warn"})
        else:
            badges.append({"kind": "season", "text": f"Visit in {m_name} (estimated demand)", "level": "ok"})

    if hazard_level == "high":
        # climate normals: what is typical for the month, never a forecast (the weather chip and alerts are live)
        badges.append({"kind": "hazard", "text": f"High rain hazard, typical for {m_name}", "level": "danger"})
    elif hazard_level == "medium":
        badges.append({"kind": "hazard", "text": f"Some rain risk, typical for {m_name}", "level": "warn"})
    elif hazard_level == "low":
        badges.append({"kind": "hazard", "text": f"Low rain risk, typical for {m_name}", "level": "ok"})

    return badges


def _build_reasons(
    poi: Mapping[str, Any],
    facts: Mapping[str, Any],
    *,
    trending_row: Optional[dict[str, float]],
    co_visit_count: float,
    matched_tokens: list[str],
    region: str,
    month: int,
) -> list[str]:
    reasons: list[str] = []
    rating = facts.get("rating")
    rating_count = facts.get("rating_count")
    if rating is not None and rating_count is not None:
        reasons.append(f"{rating:g} on Google from {rating_count:,} reviews")
    elif rating is not None:
        reasons.append(f"Rated {rating:g} on Google")

    if trending_row and trending_row["activity"] > 0:
        adds = int(round(trending_row["adds"]))
        visits = int(round(trending_row["visits"]))
        if visits > 0 and adds > 0:
            reasons.append(f"Trending: {adds} adds and {visits} visits this month")
        elif visits > 0:
            reasons.append(f"Trending: {visits} visits this month")
        else:
            reasons.append(f"Trending: added in {adds} trips this month")

    if co_visit_count > 0:
        reasons.append("Often paired with stops in your trip")

    if matched_tokens:
        reasons.append("Matches interests: " + ", ".join(matched_tokens))

    season_note = facts.get("season_note")
    if season_note:
        reasons.append(str(season_note))
    elif facts.get("hazard_level") == "low":
        reasons.append(f"Good conditions in {_month_name(month)}")

    if not reasons:
        reasons.append(f"{poi['category'].replace('_', ' ').title()} attraction in {region.title()}")
    return reasons


def _mmr_pick(remaining: list[dict[str, Any]], chosen_categories: set[str]) -> dict[str, Any]:
    if not chosen_categories:
        return min(remaining, key=lambda c: (-c["gem_score"], c["poi_id"]))

    def mmr_key(cand: dict[str, Any]) -> tuple[float, float, str]:
        sim = 1.0 if cand["category"] in chosen_categories else 0.0
        mmr = 0.7 * cand["gem_score"] - 0.3 * sim
        return (-round(mmr, 8), -cand["gem_score"], cand["poi_id"])

    return min(remaining, key=mmr_key)


def _exploration_pick(remaining: list[dict[str, Any]]) -> dict[str, Any]:
    low_views = [
        cand for cand in remaining
        if (cand["facts"].get("learned_visits") or 0.0) <= MAX_EXPLORATION_VIEWS
    ]
    pool = low_views or remaining

    def explore_key(cand: dict[str, Any]) -> tuple[int, float, float, str]:
        r_val = cand["parts"].get("r")
        # Prefer highest real Bayesian rating R among low-view places; fall back deterministically to Gem Score.
        has_r = 0 if r_val is not None else 1
        return (has_r, -(r_val or 0.0), -cand["gem_score"], cand["poi_id"])

    return min(pool, key=explore_key)


def discover_places(
    *,
    region: Optional[str] = None,
    month: Optional[int] = None,
    interests: Optional[str | list[str]] = None,
    itinerary_id: Optional[str] = None,
    planner,
    signal_store=None,
    event_store=None,
    data_dir: Optional[Path] = None,
    poi_data_file: Optional[Path] = None,
    config_path: Optional[Path] = None,
    fetched_store: Any = None,
) -> list[dict[str, Any]]:
    """Build up to 12 ranked, MMR-diversified Discover cards completely offline."""

    stored = None
    in_trip_ids: set[str] = set()
    trip_prefs: Optional[dict[str, Any]] = None
    default_day: Optional[int] = None

    if itinerary_id:
        stored = planner.repository.get(itinerary_id)
        for day_num, route in sorted(stored.itinerary.daily_routes.items()):
            if default_day is None:
                default_day = day_num
            for visit in route.visits:
                in_trip_ids.add(visit.poi.id)
        trip_prefs = dict(stored.preferences or {})
        req = stored.itinerary.trip_request
        trip_prefs.setdefault("start_date", req.start_date.isoformat())
        trip_prefs.setdefault("number_of_days", req.number_of_days)
        trip_prefs.setdefault("daily_start_time", req.daily_start_time.strftime("%H:%M"))
        trip_prefs.setdefault("daily_end_time", req.daily_end_time.strftime("%H:%M"))
        trip_prefs.setdefault("budget", stored.trip_budget)
        trip_prefs.setdefault("group_size", req.group_size)
        trip_prefs.setdefault("weather_condition", "clear")

    resolved_region = (
        (region or (stored.region if stored else None) or "munnar").strip().lower()
    )
    resolved_month = (
        month
        if month is not None
        else (stored.itinerary.trip_request.start_date.month if stored else datetime.now().month)
    )
    if not (1 <= resolved_month <= 12):
        raise ValueError(f"Month must be between 1 and 12, got {resolved_month}.")

    raw_interests = _parse_interests(interests)
    if not raw_interests and stored is not None:
        raw_interests = _parse_interests(stored.preferences.get("interests"))

    resolved_data_dir = data_dir if data_dir is not None else planner.settings.data_dir
    if poi_data_file is not None:
        resolved_poi_file = poi_data_file
    elif region is not None and stored is None and resolved_region != "munnar":
        resolved_poi_file = None
    else:
        resolved_poi_file = planner.settings.poi_data_file
    resolved_fetched_store = fetched_store if fetched_store is not None else getattr(planner, "fetched_store", None)
    pois = load_region_pois_with_imports(
        resolved_region,
        resolved_data_dir,
        resolved_poi_file,
        fetched_store=resolved_fetched_store,
    )

    cfg = load_gem_config(config_path)
    signal_index = load_signal_index(signal_store)

    all_stats = {}
    if event_store is not None:
        try:
            all_stats = event_store.stats() or {}
        except Exception:
            all_stats = {}

    place_stats_rows = list(all_stats.get("place_stats") or [])
    co_visits_rows = list(all_stats.get("co_visits") or [])

    stats_map = summarize_place_stats(place_stats_rows, month=resolved_month)
    trending_map = _place_stats_by_month(place_stats_rows, resolved_month)
    co_visit_map = _co_visit_partners(co_visits_rows, in_trip_ids)

    preferred_categories = _expand_categories(raw_interests)
    tokens = _interest_tokens(raw_interests)
    eval_prefs: dict[str, Any] = {
        **(trip_prefs or {}),
        "destination": resolved_region.title(),
        "start_date": f"2026-{resolved_month:02d}-15",
        "number_of_days": (trip_prefs or {}).get("number_of_days", 2),
        "budget": (trip_prefs or {}).get("budget", 5000.0),
        "weather_condition": (trip_prefs or {}).get("weather_condition", "clear"),
        "interests": raw_interests,
        "preferred_categories": sorted(preferred_categories),
        "must_visit": [],
    }

    candidates_by_key: dict[str, dict[str, Any]] = {}
    for poi in pois:
        pid = poi["poi_id"]
        canonical = str(poi.get("poi_key") or pid).strip()
        if pid in in_trip_ids or canonical in in_trip_ids:
            continue
        if _is_closed_for_discover(poi, resolved_month, trip_prefs):
            continue

        sig = _lookup_signal(poi, signal_store, signal_index)
        learned = stats_map.get(canonical) or stats_map.get(pid)
        fit = calculate_fit_score(eval_prefs, poi)
        evaluated = score_candidate_gem(
            poi,
            fit_score=fit,
            signal_row=sig,
            learned_row=learned,
            month=resolved_month,
            config=cfg,
            baseline_hazard=month_baseline_hazard(signal_index, resolved_month),
        )
        if evaluated["hard_hazard_blocked"] or evaluated["facts"].get("closed_in_month"):
            continue

        trending_row = trending_map.get(canonical) or trending_map.get(pid)
        co_visit_count = co_visit_map.get(canonical, co_visit_map.get(pid, 0.0))
        interest_score, matched_tokens = _interest_score(poi, tokens)
        interest_matched = bool(
            tokens and (interest_score > 0 or poi.get("category") in preferred_categories)
        )

        # Source attribution across merged trending / similar / internet streams
        if trending_row and trending_row["activity"] > 0:
            primary_source = "trending"
        elif co_visit_count > 0 or interest_matched:
            primary_source = "similar"
        else:
            primary_source = "internet"

        # Small deterministic boost for active trending / co-visit hits without breaking 0..1 scale
        boosted_score = evaluated["gem_score"]
        if co_visit_count > 0:
            boosted_score = min(1.0, round(boosted_score + min(0.08, 0.02 * co_visit_count), 6))

        candidates_by_key[canonical] = {
            "canonical_key": canonical,
            "poi_id": pid,
            "poi": poi,
            "category": poi["category"],
            "gem_score": boosted_score,
            "parts": evaluated["parts"],
            "facts": evaluated["facts"],
            "primary_source": primary_source,
            "trending_row": trending_row,
            "co_visit_count": co_visit_count,
            "matched_tokens": matched_tokens,
            "interest_matched": interest_matched,
        }

    pool = list(candidates_by_key.values())
    if tokens:
        narrowed = [c for c in pool if c["interest_matched"]]
        if narrowed:
            pool = narrowed

    pool.sort(key=lambda c: (-c["gem_score"], c["poi_id"]))

    remaining = list(pool)
    chosen: list[dict[str, Any]] = []
    chosen_categories: set[str] = set()
    target_count = min(DISCOVER_LIMIT, len(remaining))

    # Reserve exploration candidates for every 5th slot (positions 5 and 10) so MMR
    # does not consume the top hidden gem ahead of the dedicated exploration slot.
    reserved_explore: dict[int, dict[str, Any]] = {}
    explore_indices = [i for i in range(target_count) if (i + 1) % EXPLORATION_INTERVAL == 0]
    for slot_idx in explore_indices:
        pick = _exploration_pick(remaining)
        reserved_explore[slot_idx] = pick
        remaining.remove(pick)

    for idx in range(target_count):
        if idx in reserved_explore:
            picked = reserved_explore[idx]
            is_exploration = True
            card_source = "internet"
        else:
            picked = _mmr_pick(remaining, chosen_categories)
            remaining.remove(picked)
            is_exploration = False
            card_source = picked["primary_source"]

        chosen_categories.add(picked["category"])

        poi = picked["poi"]
        facts = picked["facts"]
        reasons = _build_reasons(
            poi,
            facts,
            trending_row=picked["trending_row"],
            co_visit_count=picked["co_visit_count"],
            matched_tokens=picked["matched_tokens"],
            region=resolved_region,
            month=resolved_month,
        )
        badges = _build_badges(facts, resolved_month)
        chosen.append(
            {
                "poi": {
                    "poi_id": poi["poi_id"],
                    "name": poi["name"],
                    "category": poi["category"],
                    "lat": poi["latitude"],
                    "lon": poi["longitude"],
                },
                "poi_id": poi["poi_id"],
                "name": poi["name"],
                "category": poi["category"],
                "score": round(float(picked["gem_score"]), 4),
                "reasons": reasons,
                "badges": badges,
                "source": card_source,
                "in_trip": False,
                "hidden_gem": is_exploration,
                "day": default_day,
            }
        )

    return chosen
