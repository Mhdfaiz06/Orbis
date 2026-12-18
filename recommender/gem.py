"""Composite Gem Score, Bayesian rating, popularity blending, and offline signal/fact lookup (M2).

Composite formula (Task Guide 4 v3, Section 4):
    G = w_r * R + w_p * P + w_s * S + w_f * F - w_d * D

Missing positive components (R, P, S, F) remain ``None`` (never guessed as 0) and are
re-weighted across whichever positive components are available before subtracting ``w_d * D``.
"""

from __future__ import annotations

import json
import math
import os
from datetime import date
from pathlib import Path
from typing import Any, Mapping, Optional

from backend.app.places.planning_facts import smoothed_rating
from backend.app.signals.store import JsonSignalStore, SignalStore

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG_PATH = REPO_ROOT / "data" / "gem_weights.json"
DEFAULT_SNAPSHOT_PATH = REPO_ROOT / "data" / "signals_snapshot.json"

DEFAULT_WEIGHTS: dict[str, float] = {
    "r": 0.30,
    "p": 0.20,
    "s": 0.15,
    "f": 0.35,
    "d": 0.30,
}
PRIOR_COUNT = 50
POPULARITY_BLEND_K = 20
DEFAULT_HARD_HAZARD_LIMIT = 0.85
DEFAULT_CATEGORY_MEAN = 4.0

_POSITIVE_KEYS = ("r", "p", "s", "f")
_ALL_WEIGHT_KEYS = ("r", "p", "s", "f", "d")


def _validate_non_negative_number(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a number, got {value!r}.")
    num = float(value)
    if not math.isfinite(num) or num < 0.0:
        raise ValueError(f"{name} must be finite and >= 0, got {value!r}.")
    return num


def validate_weights(weights: Mapping[str, Any]) -> dict[str, float]:
    if not isinstance(weights, Mapping):
        raise ValueError("Gem weights must be a mapping.")
    cleaned: dict[str, float] = {}
    for key in _ALL_WEIGHT_KEYS:
        if key not in weights:
            raise ValueError(f"Gem weights missing required key '{key}'.")
        cleaned[key] = _validate_non_negative_number(weights[key], f"weights.{key}")
    if sum(cleaned[k] for k in _POSITIVE_KEYS) <= 0.0:
        raise ValueError("At least one positive weight (r, p, s, f) must be > 0.")
    return cleaned


def load_gem_config(config_path: Optional[Path] = None) -> dict[str, Any]:
    """Load and validate Gem weights and thresholds from JSON config (no code edits needed)."""

    env_path = os.getenv("GEM_WEIGHTS_FILE")
    explicit = config_path is not None or bool(env_path and env_path.strip())
    path = Path(config_path) if config_path is not None else (
        Path(env_path.strip()) if env_path and env_path.strip() else DEFAULT_CONFIG_PATH
    )

    if not path.exists():
        if explicit:
            raise ValueError(f"Gem config file not found: {path}")
        return {
            "weights": dict(DEFAULT_WEIGHTS),
            "prior_count": PRIOR_COUNT,
            "popularity_blend_k": POPULARITY_BLEND_K,
            "hard_hazard_limit": DEFAULT_HARD_HAZARD_LIMIT,
            "default_category_mean": DEFAULT_CATEGORY_MEAN,
        }

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Gem config {path} is not valid JSON: {exc}") from exc

    if not isinstance(raw, dict):
        raise ValueError(f"Gem config {path} must be a JSON object.")

    weights = validate_weights(raw.get("weights", DEFAULT_WEIGHTS))
    prior_count = int(raw.get("prior_count", PRIOR_COUNT))
    if isinstance(raw.get("prior_count"), bool) or prior_count <= 0:
        raise ValueError("prior_count must be a positive integer.")

    blend_k = int(raw.get("popularity_blend_k", POPULARITY_BLEND_K))
    if isinstance(raw.get("popularity_blend_k"), bool) or blend_k < 0:
        raise ValueError("popularity_blend_k must be >= 0.")

    hard_limit = float(raw.get("hard_hazard_limit", DEFAULT_HARD_HAZARD_LIMIT))
    if not math.isfinite(hard_limit) or not (0.0 < hard_limit <= 1.0):
        raise ValueError("hard_hazard_limit must be in (0, 1].")

    category_mean = float(raw.get("default_category_mean", DEFAULT_CATEGORY_MEAN))
    if not math.isfinite(category_mean) or not (0.0 <= category_mean <= 5.0):
        raise ValueError("default_category_mean must be in [0, 5].")

    return {
        "weights": weights,
        "prior_count": prior_count,
        "popularity_blend_k": blend_k,
        "hard_hazard_limit": hard_limit,
        "default_category_mean": category_mean,
    }


def load_weights(config_path: Optional[Path] = None) -> dict[str, float]:
    return load_gem_config(config_path)["weights"]


def bayes_rating(
    rating: Optional[float],
    count: Optional[int],
    category_mean: float = DEFAULT_CATEGORY_MEAN,
    *,
    prior_count: int = PRIOR_COUNT,
) -> Optional[float]:
    """Bayesian rating normalized to 0..1. Returns None if rating or count is missing/zero."""

    if rating is None or count is None:
        return None
    if isinstance(rating, bool) or not isinstance(rating, (int, float)):
        raise ValueError(f"rating must be numeric or None, got {rating!r}.")
    r_val = float(rating)
    if not math.isfinite(r_val) or not (0.0 <= r_val <= 5.0):
        raise ValueError(f"rating must be in [0, 5], got {rating!r}.")

    if isinstance(count, bool) or not isinstance(count, int):
        raise ValueError(f"count must be an integer or None, got {count!r}.")
    if count < 0:
        raise ValueError(f"count cannot be negative, got {count!r}.")
    if count == 0:
        return None

    if isinstance(category_mean, bool) or not isinstance(category_mean, (int, float)):
        raise ValueError(f"category_mean must be numeric, got {category_mean!r}.")
    mean_val = float(category_mean)
    if not math.isfinite(mean_val) or not (0.0 <= mean_val <= 5.0):
        raise ValueError(f"category_mean must be in [0, 5], got {category_mean!r}.")

    if isinstance(prior_count, bool) or not isinstance(prior_count, int) or prior_count <= 0:
        raise ValueError(f"prior_count must be a positive integer, got {prior_count!r}.")

    # the one Bayesian average in Orbis (planning_facts.smoothed_rating; the scheduler's rating_bonus uses it too)
    adjusted = smoothed_rating(r_val, count, mean_val, prior_count)
    return round(adjusted / 5.0, 6)


def popularity(
    count: Optional[int],
    learned: Optional[float] = None,
    n_trips: int = 0,
    k: int = POPULARITY_BLEND_K,
) -> Optional[float]:
    """Notability from review volume (log10 scale), blended toward learned popularity as trips grow.

    Returns ``None`` when both review count and learned popularity are unavailable. When ``count``
    is ``None`` (missing prior), ``learned`` is returned directly instead of blending against ``0.0``.
    """

    if count is not None:
        if isinstance(count, bool) or not isinstance(count, int) or count < 0:
            raise ValueError(f"count must be a non-negative integer or None, got {count!r}.")
    if learned is not None:
        if isinstance(learned, bool) or not isinstance(learned, (int, float)):
            raise ValueError(f"learned popularity must be numeric or None, got {learned!r}.")
        l_val = float(learned)
        if not math.isfinite(l_val) or not (0.0 <= l_val <= 1.0):
            raise ValueError(f"learned popularity must be in [0, 1], got {learned!r}.")
    else:
        l_val = None

    if isinstance(n_trips, bool) or not isinstance(n_trips, int) or n_trips < 0:
        raise ValueError(f"n_trips must be a non-negative integer, got {n_trips!r}.")
    if isinstance(k, bool) or not isinstance(k, int) or k < 0:
        raise ValueError(f"k must be a non-negative integer, got {k!r}.")

    if count is None:
        return round(l_val, 6) if l_val is not None else None

    prior = min(1.0, math.log10(count + 1) / 5.0) if count > 0 else 0.0
    if l_val is None:
        return round(prior, 6)
    if n_trips == 0 and k == 0:
        return round(l_val, 6)
    w = n_trips / (n_trips + k) if (n_trips + k) > 0 else 0.0
    return round((1.0 - w) * prior + w * l_val, 6)


def gem_score(parts: Mapping[str, Optional[float]], weights: Optional[Mapping[str, Any]] = None) -> float:
    """Compute G = w_r*R + w_p*P + w_s*S + w_f*F - w_d*D, re-weighting missing positive parts."""

    w = validate_weights(weights) if weights is not None else load_weights()

    used: dict[str, float] = {}
    for k in _POSITIVE_KEYS:
        val = parts.get(k)
        if val is not None:
            if isinstance(val, bool) or not isinstance(val, (int, float)):
                raise ValueError(f"Gem part '{k}' must be numeric or None, got {val!r}.")
            num = float(val)
            if not math.isfinite(num):
                raise ValueError(f"Gem part '{k}' must be finite, got {val!r}.")
            used[k] = min(1.0, max(0.0, num))

    total_w = sum(w[k] for k in used)
    if total_w > 0.0:
        positive = sum(w[k] * v for k, v in used.items()) / total_w
    else:
        positive = 0.0

    raw_d = parts.get("d")
    if raw_d is None:
        d_val = 0.0
    else:
        if isinstance(raw_d, bool) or not isinstance(raw_d, (int, float)):
            raise ValueError(f"Gem part 'd' must be numeric or None, got {raw_d!r}.")
        d_num = float(raw_d)
        if not math.isfinite(d_num) or d_num < 0.0:
            raise ValueError(f"Gem part 'd' must be finite and >= 0, got {raw_d!r}.")
        d_val = min(1.0, d_num)

    return round(max(0.0, positive - w["d"] * d_val), 6)


def parse_trip_month(user_preferences: Mapping[str, Any]) -> Optional[int]:
    raw_date = user_preferences.get("start_date")
    if not isinstance(raw_date, str) or not raw_date.strip():
        return None
    try:
        return date.fromisoformat(raw_date.strip()[:10]).month
    except ValueError:
        return None


def summarize_place_stats(place_stats_rows: Optional[Any], month: Optional[int] = None) -> dict[str, dict[str, Any]]:
    """Aggregate ``place_stats`` rows (or mapping) into ``poi_key -> {learned, visits, n_trips, trend}``.

    Handles empty, ``None``, or malformed entries safely without raising on missing stats.
    """

    if not place_stats_rows:
        return {}

    if isinstance(place_stats_rows, Mapping):
        if "place_stats" in place_stats_rows and isinstance(place_stats_rows["place_stats"], list):
            rows = place_stats_rows["place_stats"]
        else:
            # Already keyed mapping poi_key -> metrics
            out: dict[str, dict[str, Any]] = {}
            for key, info in place_stats_rows.items():
                if not isinstance(info, Mapping):
                    continue
                visits = info.get("visits") if info.get("visits") is not None else info.get("learned_visits")
                learned = info.get("learned")
                n_trips = info.get("n_trips")
                trend = info.get("trend")
                out[str(key)] = {
                    "learned": float(learned) if isinstance(learned, (int, float)) and not isinstance(learned, bool) else None,
                    "visits": round(float(visits), 2) if isinstance(visits, (int, float)) and not isinstance(visits, bool) else None,
                    "n_trips": int(n_trips) if isinstance(n_trips, int) and not isinstance(n_trips, bool) else int(round(float(visits or 0))),
                    "trend": str(trend) if trend is not None else None,
                }
            return out
    elif isinstance(place_stats_rows, list):
        rows = place_stats_rows
    else:
        return {}

    totals: dict[str, dict[str, float]] = {}
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        poi_key = row.get("poi_key") or row.get("poi_id")
        if not isinstance(poi_key, str) or not poi_key.strip():
            continue
        if month is not None and row.get("month"):
            try:
                row_month = date.fromisoformat(str(row["month"])[:10]).month
            except ValueError:
                row_month = None
            if row_month is not None and row_month != month:
                continue

        entry = totals.setdefault(poi_key.strip(), {"adds": 0.0, "visits": 0.0, "removes": 0.0, "skips": 0.0})
        for field in ("adds", "visits", "removes", "skips"):
            val = row.get(field)
            if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val)):
                entry[field] += max(0.0, float(val))

    if not totals:
        return {}

    raw_scores = {
        k: max(0.0, v["visits"] + 0.5 * v["adds"] - 0.5 * v["removes"] - 0.25 * v["skips"])
        for k, v in totals.items()
    }
    max_score = max(raw_scores.values()) if raw_scores else 0.0

    summary: dict[str, dict[str, Any]] = {}
    for k, vals in totals.items():
        net = raw_scores[k]
        engagement = vals["visits"] + vals["adds"]
        learned_val = round(net / max_score, 6) if max_score > 0.0 else 0.0
        n_trips = int(round(engagement))
        trend_label = None
        if engagement > 0:
            if vals["adds"] >= 5 or vals["visits"] >= 5:
                trend_label = "popular_on_orbis"
            else:
                trend_label = "active"
        summary[k] = {
            "learned": learned_val,
            "visits": round(vals["visits"], 2),
            "n_trips": max(0, n_trips),
            "trend": trend_label,
        }
    return summary


def load_signal_index(signal_store: Optional[SignalStore] = None) -> dict[str, dict]:
    """Read cached signal entries once offline; never initiates network requests."""

    if signal_store is None:
        env_dir = os.getenv("ORBIS_DATA_DIR")
        snap_path = (Path(env_dir) / "signals_snapshot.json") if env_dir else DEFAULT_SNAPSHOT_PATH
        if not snap_path.exists():
            return {}
        signal_store = JsonSignalStore(snap_path)

    load_all = getattr(signal_store, "load_all", None)
    if callable(load_all):
        return load_all()
    return {}


def _norm_label(name: Any) -> str:
    return " ".join(str(name or "").lower().split())


def _compatible_signal(sig: Optional[dict], poi: Mapping[str, Any], key_used: str) -> bool:
    if sig is None:
        return False
    # Guard against legacy sequential ID collisions (e.g., recommender/data/pois.json vs data/munnar_pois.json).
    if key_used != poi.get("poi_key") and sig.get("name") and poi.get("name"):
        return _norm_label(sig["name"]) == _norm_label(poi["name"])
    return True


def _lookup_signal(poi: Mapping[str, Any], signal_store: Optional[SignalStore], signal_index: Optional[dict[str, dict]]) -> Optional[dict]:
    keys = [
        k.strip()
        for k in (poi.get("poi_key"), poi.get("poi_id"))
        if isinstance(k, str) and k.strip()
    ]
    if signal_index:
        for k in keys:
            sig = signal_index.get(k)
            if _compatible_signal(sig, poi, k):
                return sig
    if signal_store is not None:
        for k in keys:
            sig = signal_store.get(k)
            if _compatible_signal(sig, poi, k):
                return sig
    return None


def _season_for_month(signal_row: Optional[Mapping[str, Any]], poi: Mapping[str, Any], month: Optional[int]) -> dict[str, Any]:
    season_list = (signal_row or {}).get("season") or poi.get("season")
    if month is not None and isinstance(season_list, list):
        for entry in season_list:
            if isinstance(entry, Mapping) and entry.get("month") == month:
                return dict(entry)
    return {}


def extract_poi_facts(
    poi: Mapping[str, Any],
    *,
    month: Optional[int] = None,
    signal_row: Optional[Mapping[str, Any]] = None,
    learned_row: Optional[Mapping[str, Any]] = None,
) -> dict[str, Any]:
    """Assemble factual candidate metadata strictly from stored POI, SignalStore, and place_stats."""

    rating = poi.get("rating") if poi.get("rating") is not None else (signal_row or {}).get("rating")
    rating_count = (
        poi.get("rating_count")
        if poi.get("rating_count") is not None
        else (signal_row or {}).get("rating_count")
    )
    price_level = (
        poi.get("price_level")
        if poi.get("price_level") is not None
        else (signal_row or {}).get("price_level")
    )
    season_note = (
        poi.get("season_note")
        if poi.get("season_note") is not None
        else (signal_row or {}).get("season_note")
    )

    month_row = _season_for_month(signal_row, poi, month)
    hazard = poi.get("hazard") if poi.get("hazard") is not None else month_row.get("hazard")
    demand_index = (
        poi.get("demand_index")
        if poi.get("demand_index") is not None
        else month_row.get("demand_index")
    )
    closed_in_month = bool(month_row.get("closed")) if month_row else False

    learned_visits = (
        poi.get("learned_visits")
        if poi.get("learned_visits") is not None
        else (learned_row or {}).get("visits")
    )
    trend = poi.get("trend") if poi.get("trend") is not None else (learned_row or {}).get("trend")
    learned_score = (
        poi.get("learned_popularity")
        if poi.get("learned_popularity") is not None
        else (learned_row or {}).get("learned")
    )
    n_trips = (learned_row or {}).get("n_trips", 0)

    return {
        "id": poi["poi_id"],
        "poi_id": poi["poi_id"],
        "name": poi["name"],
        "category": poi["category"],
        "rating": round(float(rating), 2) if isinstance(rating, (int, float)) and not isinstance(rating, bool) else None,
        "rating_count": int(rating_count) if isinstance(rating_count, int) and not isinstance(rating_count, bool) else None,
        "price_level": int(price_level) if isinstance(price_level, int) and not isinstance(price_level, bool) else None,
        "season_note": str(season_note).strip() if isinstance(season_note, str) and season_note.strip() else None,
        "hazard": round(float(hazard), 4) if isinstance(hazard, (int, float)) and not isinstance(hazard, bool) else None,
        "hazard_level": month_row.get("hazard_level"),
        "demand_index": round(float(demand_index), 4) if isinstance(demand_index, (int, float)) and not isinstance(demand_index, bool) else None,
        "closed_in_month": closed_in_month,
        "trend": str(trend).strip() if isinstance(trend, str) and trend.strip() else None,
        "learned_visits": round(float(learned_visits), 2) if isinstance(learned_visits, (int, float)) and not isinstance(learned_visits, bool) else None,
        "learned_popularity": float(learned_score) if isinstance(learned_score, (int, float)) and not isinstance(learned_score, bool) else None,
        "n_trips": int(n_trips) if isinstance(n_trips, int) and not isinstance(n_trips, bool) else 0,
        "entry_cost": poi.get("entry_cost"),
        "visit_duration_minutes": poi.get("visit_duration_minutes"),
    }


_BASELINE_MEMO: dict[tuple[int, int, Optional[int]], tuple[Any, Optional[float]]] = {}


def _baseline_once(signal_index: Optional[Mapping[str, Any]], month: Optional[int]) -> Optional[float]:
    """month_baseline_hazard for the same index and month asked once per place in a loop: computed once (a district
    has thousands of places and the median scan made planning quadratic). The memo keeps the index object itself, so
    an id reused by a later index never returns a stale value."""
    key = (id(signal_index), len(signal_index or ()), month)
    hit = _BASELINE_MEMO.get(key)
    if hit is not None and hit[0] is signal_index:
        return hit[1]
    if len(_BASELINE_MEMO) > 64:
        _BASELINE_MEMO.clear()
    value = month_baseline_hazard(signal_index, month)
    _BASELINE_MEMO[key] = (signal_index, value)
    return value


def month_baseline_hazard(signal_index: Optional[Mapping[str, Any]], month: Optional[int]) -> Optional[float]:
    """The region's median hazard for `month` across the places that have one (None when nothing is known).

    Used as D for a place with no hazard of its own, so a place without climate data never outranks a place with
    data just because its penalty is missing (in the monsoon the median is about 0.24, not 0). Never used for the hard
    block, and the place's facts still say its hazard is unknown.
    """

    if month is None or not signal_index:
        return None
    values = sorted(
        float(entry["hazard"])
        for row in signal_index.values() if isinstance(row, Mapping)
        for entry in (row.get("season") or []) if isinstance(entry, Mapping)
        if entry.get("month") == month and isinstance(entry.get("hazard"), (int, float))
        and not isinstance(entry.get("hazard"), bool)
    )
    if not values:
        return None
    mid = len(values) // 2
    return round(values[mid] if len(values) % 2 else (values[mid - 1] + values[mid]) / 2, 6)


def score_candidate_gem(
    poi: Mapping[str, Any],
    *,
    fit_score: Optional[float],
    signal_row: Optional[Mapping[str, Any]] = None,
    learned_row: Optional[Mapping[str, Any]] = None,
    month: Optional[int] = None,
    config: Optional[Mapping[str, Any]] = None,
    baseline_hazard: Optional[float] = None,
) -> dict[str, Any]:
    """Evaluate Gem components, hard hazard status, composite Gem Score, and candidate facts.

    `baseline_hazard` (month_baseline_hazard): D for a place with no hazard of its own; never triggers the block.
    """

    cfg = dict(config) if config is not None else load_gem_config()
    facts = extract_poi_facts(poi, month=month, signal_row=signal_row, learned_row=learned_row)

    r_val = bayes_rating(
        facts["rating"],
        facts["rating_count"],
        category_mean=cfg["default_category_mean"],
        prior_count=cfg["prior_count"],
    )
    p_val = popularity(
        facts["rating_count"],
        learned=facts["learned_popularity"],
        n_trips=facts["n_trips"],
        k=cfg["popularity_blend_k"],
    )
    s_val = facts["demand_index"]
    f_val = round(float(fit_score), 6) if fit_score is not None else None
    d_val = facts["hazard"]

    hard_blocked = d_val is not None and d_val >= cfg["hard_hazard_limit"]
    d_source = "place" if d_val is not None else ("region_month_median" if baseline_hazard is not None else None)
    parts = {"r": r_val, "p": p_val, "s": s_val, "f": f_val, "d": d_val if d_val is not None else baseline_hazard}
    score = 0.0 if hard_blocked else gem_score(parts, weights=cfg["weights"])

    return {
        "gem_score": score,
        "parts": parts,
        "d_source": d_source,
        "hard_hazard_blocked": hard_blocked,
        "facts": facts,
    }


def rank_by_gem(
    user_preferences: Mapping[str, Any],
    pois: list[dict],
    *,
    signal_store: Optional[SignalStore] = None,
    place_stats: Optional[Any] = None,
    config_path: Optional[Path] = None,
) -> list[dict[str, Any]]:
    """Rank POIs offline by Gem Score, preserving mandatory places and dropping hazard-blocked ones."""

    from .scoring import calculate_fit_score

    cfg = load_gem_config(config_path)
    month = parse_trip_month(user_preferences)
    stats_map = summarize_place_stats(place_stats, month=month)
    signal_index = load_signal_index(signal_store)
    must_visit = set(user_preferences.get("must_visit") or [])

    ranked: list[dict[str, Any]] = []
    for poi in pois:
        pid = poi["poi_id"]
        is_mandatory = pid in must_visit or poi["name"] in must_visit
        sig = _lookup_signal(poi, signal_store, signal_index)
        learned = stats_map.get(poi.get("poi_key") or pid) or stats_map.get(pid)
        fit = calculate_fit_score(user_preferences, poi)
        evaluated = score_candidate_gem(
            poi,
            fit_score=fit,
            signal_row=sig,
            learned_row=learned,
            month=month,
            config=cfg,
            baseline_hazard=_baseline_once(signal_index, month),
        )
        if evaluated["hard_hazard_blocked"] and not is_mandatory:
            continue
        ranked.append(
            {
                "poi": poi,
                "mandatory": is_mandatory,
                "gem_score": evaluated["gem_score"],
                "parts": evaluated["parts"],
                "facts": evaluated["facts"],
            }
        )

    ranked.sort(key=lambda item: (not item["mandatory"], -item["gem_score"], item["poi"]["poi_id"]))
    return ranked
