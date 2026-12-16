"""Monthly climate hazard and seasonal demand enrichment for ORBiS POIs (M1).

Climate hazards are derived deterministically from measured Open-Meteo 1991-2020 rainfall
climatology in ``data/climate/<region>.json`` and POI indoor/outdoor attributes.

Monthly ``demand_index`` values for Munnar are clearly labelled qualitative estimates
(``demand_estimated: true``, ``source: "web"``) — NOT measured visitor statistics — derived from:
  - Kerala Tourism seasons overview: https://www.keralatourism.org/kerala-at-a-glance/
  - Kerala Tourism Munnar guide: https://www.keralatourism.org/destination/munnar/202/
  - DTPC Idukki Munnar guide: https://www.dtpcidukki.com/destination/munnar
  - Kerala Academic Calendar 2026-27 vacations & climate file: data/conditions/defaults.json
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Optional

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA_DIR = Path(os.getenv("ORBIS_DATA_DIR", str(REPO_ROOT / "data")))

MUNNAR_SEASONALITY_METADATA = {
    "region": "munnar",
    "demand_is_estimate": True,
    "demand_note": (
        "Monthly demand_index values (0-1) are qualitative estimates derived from official seasonal "
        "descriptions, Kerala school vacation calendars, and historical climatology — NOT measured "
        "visitor arrival statistics."
    ),
    "methodology": (
        "Baseline seasonal tiers combine Kerala Tourism season windows (cool dry winter Dec-Feb, "
        "summer hill escape Mar-May, heavy southwest monsoon Jun-Aug, post-monsoon transition Sep-Nov) "
        "with verified Kerala school vacation periods (Apr-May summer break, late-Aug Onam break, "
        "late-Dec Christmas break) and Open-Meteo 1991-2020 precipitation normals. "
        "POI-specific closures (such as Eravikulam National Park's Feb-Mar calving closure) are tracked "
        "per-POI via closed=true without altering Munnar-wide monthly demand."
    ),
    "sources": [
        {
            "name": "Kerala Tourism — Seasons & Climate Overview",
            "url": "https://www.keralatourism.org/kerala-at-a-glance/",
            "role": "Official seasonal periods (Monsoons Jun-Sep & Oct-Nov, Summer Feb-May, Winter)",
        },
        {
            "name": "Kerala Tourism — Munnar Destination Profile",
            "url": "https://www.keralatourism.org/destination/munnar/202/",
            "role": "Official Munnar destination context",
        },
        {
            "name": "DTPC Idukki — Munnar Guide",
            "url": "https://www.dtpcidukki.com/destination/munnar",
            "role": "Official district note highlighting March-September hill-station appeal",
        },
        {
            "name": "Kerala Tourism Statistics",
            "url": "https://www.keralatourism.org/tourismstatistics/",
            "role": "Confirms Idukki annual district totals are published without monthly breakdown",
        },
    ],
}

# Qualitative monthly demand_index estimates (0..1) for Munnar; NOT measured visitor statistics.
MUNNAR_DEMAND_ESTIMATES: dict[int, tuple[float, str]] = {
    1: (0.85, "Peak cool dry winter; New Year and Pongal travel"),
    2: (0.80, "Clear dry late winter across Munnar (POI closures tracked separately)"),
    3: (0.70, "Early summer transition; DTPC travel window opens before school break"),
    4: (0.80, "Kerala Summer school vacation hill-station escape from plains heat"),
    5: (0.75, "Summer school vacation continues with rising pre-monsoon showers"),
    6: (0.30, "Southwest monsoon onset with heavy rain; low outdoor sightseeing demand"),
    7: (0.25, "Peak southwest monsoon rainfall; lowest outdoor sightseeing demand"),
    8: (0.40, "Late southwest monsoon partially offset by Onam school vacation"),
    9: (0.55, "Retreating monsoon shoulder; lush greenery and waterfalls"),
    10: (0.70, "Post-monsoon autumn shoulder and festive holiday travel"),
    11: (0.80, "Pre-winter shoulder as rainfall eases into clear mornings"),
    12: (0.95, "Peak cool winter and Christmas school vacation"),
}

_MONTH_NAMES = (
    "", "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
)


def load_climate_months(region: str, data_dir: Optional[Path] = None) -> tuple[dict[int, dict], dict]:
    """Load measured monthly climate averages from ``data/climate/<region>.json`` safely."""

    base = Path(data_dir) if data_dir is not None else DEFAULT_DATA_DIR
    path = base / "climate" / f"{region}.json"
    if not path.exists():
        return {}, {}

    data = json.loads(path.read_text(encoding="utf-8"))
    raw_months = data.get("months") if isinstance(data, dict) else None
    if not isinstance(raw_months, dict):
        return {}, {}

    months: dict[int, dict] = {}
    for k, vals in raw_months.items():
        try:
            m = int(k)
        except (TypeError, ValueError):
            continue
        if 1 <= m <= 12 and isinstance(vals, dict):
            months[m] = dict(vals)
    return months, {
        "source_url": data.get("source"),
        "fog_days_source": data.get("fog_days_source"),
    }


def _hazard_level(score: float) -> str:
    if score >= 0.65:
        return "high"
    if score >= 0.35:
        return "medium"
    return "low"


def monthly_hazard_score(climate_row: Optional[dict], poi: dict) -> tuple[Optional[float], Optional[str]]:
    """Compute a 0..1 climate hazard score and level for one POI in one month.

    Returns ``(None, None)`` when climate inputs are missing — never guesses weather metrics.
    """

    if not isinstance(climate_row, dict):
        return None, None

    rain_mm = climate_row.get("rain_mm")
    rain_days = climate_row.get("rain_days")
    if not isinstance(rain_mm, (int, float)) or not isinstance(rain_days, (int, float)):
        return None, None

    rain_norm = min(1.0, max(0.0, float(rain_mm)) / 450.0)
    wet_day_ratio = min(1.0, max(0.0, float(rain_days)) / 30.0)
    base_hazard = 0.85 * rain_norm + 0.15 * wet_day_ratio

    indoor = bool(poi.get("indoor"))
    outdoor = bool(poi.get("outdoor", not indoor))
    rain_pref = str(poi.get("rain") or "").strip().lower()

    if (indoor and not outdoor) or rain_pref == "prefer":
        multiplier = 0.25
    else:
        multiplier = 1.0

    score = round(min(1.0, max(0.0, base_hazard * multiplier)), 4)
    return score, _hazard_level(score)


def _month_day_tuple(mm_dd: str) -> Optional[tuple[int, int]]:
    try:
        m, d = (int(part) for part in mm_dd.split("-"))
        if 1 <= m <= 12 and 1 <= d <= 31:
            return (m, d)
    except (ValueError, AttributeError):
        return None
    return None


def poi_closed_in_month(poi: dict, month: int) -> bool:
    """Return True only if the entire calendar month falls inside a POI-specific seasonal closure."""

    for closure in poi.get("seasonal_closures") or []:
        lo = _month_day_tuple(str(closure.get("from", "")))
        hi = _month_day_tuple(str(closure.get("to", "")))
        if lo is None or hi is None:
            continue
        start_m, start_d = lo
        end_m, end_d = hi
        if lo <= hi:
            # Consider the month closed when closure spans nearly the whole month or full range.
            if (start_m < month < end_m) or (month == start_m and start_d <= 5 and (end_m > month or end_d >= 25)) or (month == end_m and end_d >= 25 and (start_m < month or start_d <= 5)):
                return True
        else:
            if month > start_m or month < end_m or (month == start_m and start_d <= 5) or (month == end_m and end_d >= 25):
                return True
    return False


def _format_month_list(months: list[int]) -> str:
    return ", ".join(_MONTH_NAMES[m] for m in months if 1 <= m <= 12)


def build_season_note(poi: dict, season_rows: list[dict]) -> Optional[str]:
    """Create a concise human-readable seasonal summary strictly from computed rows & closures."""

    parts: list[str] = []
    closed_months = [r["month"] for r in season_rows if r.get("closed")]
    if closed_months:
        closures = poi.get("seasonal_closures") or []
        reason = next((c.get("reason") for c in closures if c.get("reason")), "seasonal closure")
        parts.append(f"Closed {_format_month_list(closed_months)} ({reason})")

    low_months = [r["month"] for r in season_rows if r.get("hazard_level") == "low" and not r.get("closed")]
    high_months = [r["month"] for r in season_rows if r.get("hazard_level") == "high" and not r.get("closed")]

    if low_months:
        parts.append(f"Low weather hazard: {_format_month_list(low_months)}")
    if high_months:
        parts.append(f"High rain hazard: {_format_month_list(high_months)}")
    elif not parts and season_rows:
        parts.append("Low weather disruption year-round")

    return "; ".join(parts) + "." if parts else None


def build_poi_season_rows(
    poi: dict,
    region: str,
    *,
    data_dir: Optional[Path] = None,
) -> tuple[list[dict[str, Any]], Optional[str]]:
    """Build 12 monthly hazard + demand rows and a seasonal note for one POI."""

    climate_months, _ = load_climate_months(region, data_dir=data_dir)
    region_key = region.strip().lower()
    demand_table = MUNNAR_DEMAND_ESTIMATES if region_key == "munnar" else {}
    primary_source_url = (
        "https://www.keralatourism.org/kerala-at-a-glance/"
        if region_key == "munnar"
        else None
    )

    rows: list[dict[str, Any]] = []
    for month in range(1, 13):
        hazard, level = monthly_hazard_score(climate_months.get(month), poi)
        demand_entry = demand_table.get(month)
        demand_index = demand_entry[0] if demand_entry else None
        closed = poi_closed_in_month(poi, month)

        row: dict[str, Any] = {
            "month": month,
            "hazard": hazard,
            "hazard_level": level,
            "demand_index": demand_index,
            "demand_estimated": bool(demand_index is not None),
            "closed": closed,
            "source": "web" if demand_index is not None else "estimate",
        }
        if primary_source_url and demand_index is not None:
            row["source_url"] = primary_source_url
        rows.append(row)

    note = build_season_note(poi, rows)
    return rows, note
