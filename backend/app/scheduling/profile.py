"""Traveller profile (spec 16 section 2): what each wizard input does to the plan, as numbers and constraints.

Pure functions only; services/planner.py applies them around the scheduler. Nothing here reads prose.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from datetime import date, time
from pathlib import Path
from typing import Iterable, Optional

from .interests import BY_KEY, matches

PACES = ("fast", "moderate", "relaxed")
CROWD_POLICIES = ("avoid", "quiet_times", "ignore")


@dataclass(frozen=True)
class PaceProfile:
    key: str
    stay_scale: float
    max_stops_per_day: int
    buffer_minutes: int
    travel_share_cap: float
    visit_reward_weight: float
    travel_time_weight: float


# Starting values from spec 16 section 3. The calibration run (scripts/simulate_trips.py) records what plans made
# with them actually contain (data/pace_calibration.json); the wizard shows those measured numbers.
PACE_PROFILES: dict[str, PaceProfile] = {
    "fast": PaceProfile("fast", 0.75, 8, 5, 0.45, 1.3, 1.0),
    "moderate": PaceProfile("moderate", 1.0, 6, 10, 0.35, 1.0, 1.0),
    # relaxed keeps the moderate travel-share cap: at 0.28 (the first guess) the route repair emptied whole days whose
    # places are a long drive from the start (calibration run, 18 Dec)
    "relaxed": PaceProfile("relaxed", 1.35, 4, 15, 0.35, 1.0, 1.3),
}

CALIBRATION_FILE = Path(__file__).resolve().parents[3] / "data" / "pace_calibration.json"

# Members (spec 16 2.1): elders or young children shorten the longest drive and add a rest after each leg.
FAMILY_MAX_LEG_MINUTES = 35.0
FAMILY_REST_MINUTES = 5


@dataclass
class Members:
    adults: int = 1
    elders: int = 0
    children: int = 0
    infants: int = 0

    @property
    def group_size(self) -> int:
        return self.adults + self.elders + self.children + self.infants

    @property
    def needs_short_legs(self) -> bool:
        return self.elders > 0 or self.children > 0 or self.infants > 0


@dataclass
class Profile:
    members: Optional[Members] = None
    group_type: Optional[str] = None
    districts: list[str] = field(default_factory=list)
    # date -> 1..3 (start, end) windows, sorted, not overlapping
    day_windows: dict[date, list[tuple[time, time]]] = field(default_factory=dict)
    # interest key -> weight 1..100 (0 is never sent)
    interests: dict[str, int] = field(default_factory=dict)
    pace: str = "moderate"
    crowd_policy: str = "quiet_times"
    step_free: bool = False


# interest weights (spec 16 section 2.2)

def shares(weights: dict[str, int]) -> dict[str, float]:
    total = sum(w for w in weights.values() if w > 0)
    if total <= 0:
        return {}
    return {k: w / total for k, w in weights.items() if w > 0}


def only_keys(weights: dict[str, int]) -> list[str]:
    """Interests at 100 ("only this"): the hard filter. Several at 100 = their union."""
    return [k for k, w in weights.items() if w >= 100]


def passes_filter(poi: dict, weights: dict[str, int]) -> bool:
    keys = only_keys(weights)
    return not keys or any(matches(BY_KEY[k], poi) for k in keys if k in BY_KEY)


MULTI_MATCH_BONUS = 0.1


def preference(poi: dict, share_by_key: dict[str, float]) -> float:
    """Share-weighted match, 0..1, with a small bonus for a place that matches more than one chosen interest."""
    hits = [k for k in share_by_key if k in BY_KEY and matches(BY_KEY[k], poi)]
    if not hits:
        return 0.0
    return min(1.0, sum(share_by_key[k] for k in hits) + MULTI_MATCH_BONUS * (len(hits) - 1))


def primary_interest(poi: dict, share_by_key: dict[str, float]) -> Optional[str]:
    """The highest-share chosen interest the place matches. Ties go to the more specific interest (one matched by
    name, like waterfalls, before a broad category like nature), then catalogue order."""
    best = None
    for key in BY_KEY:
        if key in share_by_key and matches(BY_KEY[key], poi):
            if best is None or share_by_key[key] > share_by_key[best] or (
                    share_by_key[key] == share_by_key[best] and not BY_KEY[key].categories and BY_KEY[best].categories):
                best = key
    return best


def allocate(weights: dict[str, int], n: int, available: Optional[Iterable[str]] = None) -> dict[str, int]:
    """Stops per interest for `n` stops: largest remainder of share x n; at least 1 for a weight >= 30 that has a
    candidate (taken from the largest quota). The app's Mix bar runs the same rules (shared/interests.ts) on the
    vectors in tests/fixtures/interest_vectors.json."""
    s = shares(weights)
    if not s or n <= 0:
        return {k: 0 for k in s}
    order = [k for k in BY_KEY if k in s] + sorted(k for k in s if k not in BY_KEY)
    raw = {k: s[k] * n for k in order}
    out = {k: math.floor(raw[k] + 1e-9) for k in order}
    left = n - sum(out.values())
    for k in sorted(order, key=lambda k: (-round(raw[k] - out[k], 9), order.index(k)))[:left]:
        out[k] += 1
    can = set(available) if available is not None else set(order)
    for k in order:
        if out[k] == 0 and weights[k] >= 30 and k in can:
            donor = max(order, key=lambda d: (out[d], -order.index(d)))
            if out[donor] > 1:
                out[donor] -= 1
                out[k] = 1
    return out


def quota_pool(pois: list[dict], weights: dict[str, int], n: int, score, keep_ids: set[str],
               slack: float = 0.5) -> tuple[list[dict], dict[str, int], list[str]]:
    """Candidates per interest: the best `quota + slack` places whose primary interest it is (score(poi) ranks them),
    plus every place in `keep_ids` (must-visit). Returns (pool, quotas, warnings)."""
    s = shares(weights)
    by_key: dict[str, list[dict]] = {k: [] for k in s}
    for p in pois:
        k = primary_interest(p, s)
        if k is not None:
            by_key[k].append(p)
    quotas = allocate(weights, n, available=[k for k, rows in by_key.items() if rows])
    warnings = [f"No place here matches {BY_KEY[k].label.lower() if k in BY_KEY else k}; it is left out of the plan."
                for k, rows in by_key.items() if not rows]
    chosen: dict[str, dict] = {p["poi_id"]: p for p in pois if p["poi_id"] in keep_ids}
    for k, rows in by_key.items():
        take = quotas.get(k, 0)
        if take <= 0:
            continue
        # slack only for the biggest share: a small interest gets its quota and no more, so short stops of a small
        # interest do not crowd out longer ones of the big one (the fill-ins cover a quota place that does not fit)
        if s[k] == max(s.values()):
            take += max(1, math.ceil(take * slack))
        for p in sorted(rows, key=score, reverse=True)[:take]:
            chosen.setdefault(p["poi_id"], p)
    return list(chosen.values()), quotas, warnings


def mix(stops: list[dict], weights: dict[str, int]) -> list[dict]:
    """The plan's real split: each stop counts for its highest-share matching interest, else "other"."""
    s = shares(weights)
    counts: dict[str, int] = {}
    for p in stops:
        k = primary_interest(p, s) or "other"
        counts[k] = counts.get(k, 0) + 1
    total = len(stops)
    order = [k for k in BY_KEY if k in counts] + (["other"] if "other" in counts else [])
    return [{"key": k, "label": BY_KEY[k].label if k in BY_KEY else "Other", "stops": counts[k],
             "share": round(counts[k] / total, 3) if total else 0.0, "estimated": bool(k in BY_KEY and BY_KEY[k].estimated)}
            for k in order]


# pace (spec 16 section 3)

def load_calibration(path: Path = CALIBRATION_FILE) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def pace_profiles(calibration: Optional[dict] = None) -> list[dict]:
    cal = (calibration if calibration is not None else load_calibration()).get("paces", {})
    out = []
    for key in PACES:
        p = PACE_PROFILES[key]
        measured = cal.get(key, {})
        out.append({
            "key": key,
            "max_stops_per_day": p.max_stops_per_day,
            "stay_scale": p.stay_scale,
            "buffer_minutes": p.buffer_minutes,
            "avg_stops_per_day": measured.get("avg_stops_per_day"),
            "avg_stay_minutes": measured.get("avg_stay_minutes"),
            "avg_travel_minutes_per_stop": measured.get("avg_travel_minutes_per_stop"),
            "calibrated": bool(measured),
        })
    return out


CALIBRATION_WINDOW_MINUTES = 480  # 09:00-18:00 minus the lunch hour, the sample trips' day


def capacity_estimate(window_minutes: int, pace: str = "moderate", calibration: Optional[dict] = None) -> int:
    """About how many stops fit in `window_minutes` at this pace: the measured stops a day (sample trips with an
    8-hour day) scaled to the window, never more than the pace's daily maximum. Without a calibration: the window
    over the profile's stay + 25 minutes of travel + the rest buffer per stop."""
    p = PACE_PROFILES.get(pace, PACE_PROFILES["moderate"])
    measured = (calibration if calibration is not None else load_calibration()).get("paces", {}).get(pace, {})
    if window_minutes <= 0:
        return 0
    if measured.get("avg_stops_per_day"):
        stops = round(measured["avg_stops_per_day"] * window_minutes / CALIBRATION_WINDOW_MINUTES)
    else:
        stops = int(window_minutes // (60 * p.stay_scale + 25 + p.buffer_minutes))
    return max(0, min(p.max_stops_per_day, stops))


# day windows (spec 16 section 2.1)

MIN_WINDOW_MINUTES = 60
MIN_GAP_MINUTES = 30
MAX_WINDOWS = 3


def _m(t: time) -> int:
    return t.hour * 60 + t.minute


def check_windows(windows: list[tuple[time, time]]) -> Optional[str]:
    """None when the day's windows are valid, else the reason."""
    if not 1 <= len(windows) <= MAX_WINDOWS:
        return f"A day has 1 to {MAX_WINDOWS} windows."
    ordered = sorted(windows)
    for start, end in ordered:
        if _m(end) - _m(start) < MIN_WINDOW_MINUTES:
            return f"Each window is at least {MIN_WINDOW_MINUTES} minutes ({start:%H:%M}-{end:%H:%M} is shorter)."
    for (_, end), (start, _) in zip(ordered, ordered[1:]):
        if _m(start) - _m(end) < MIN_GAP_MINUTES:
            return f"Windows must not overlap and need a {MIN_GAP_MINUTES}-minute gap ({end:%H:%M} to {start:%H:%M})."
    return None
