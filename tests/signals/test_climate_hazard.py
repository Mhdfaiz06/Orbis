"""Unit tests for climate hazard scoring, seasonal closures, missing climate data, and snapshot generation (M1)."""

from __future__ import annotations

from pathlib import Path

from backend.app.signals import JsonSignalStore
from fetch_engine.enrichment.climate_hazard import (
    MUNNAR_DEMAND_ESTIMATES,
    build_poi_season_rows,
    monthly_hazard_score,
    poi_closed_in_month,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = REPO_ROOT / "data"


def test_monthly_hazard_score_distinguishes_outdoor_monsoon_from_indoor():
    jun = {"rain_mm": 445.4, "rain_days": 28.7}
    jan = {"rain_mm": 24.1, "rain_days": 5.4}

    outdoor_poi = {"indoor": False, "outdoor": True}
    indoor_poi = {"indoor": True, "outdoor": False}

    jun_out, jun_lvl = monthly_hazard_score(jun, outdoor_poi)
    jan_out, jan_lvl = monthly_hazard_score(jan, outdoor_poi)
    jun_in, jun_in_lvl = monthly_hazard_score(jun, indoor_poi)

    assert jun_out is not None and jun_lvl == "high"
    assert jan_out is not None and jan_lvl == "low"
    assert jun_out > jan_out
    assert jun_in is not None and jun_in_lvl == "low"
    assert jun_in < jun_out


def test_monthly_hazard_score_returns_none_when_climate_missing():
    assert monthly_hazard_score(None, {"outdoor": True}) == (None, None)
    assert monthly_hazard_score({"rain_mm": None, "rain_days": 10}, {"outdoor": True}) == (None, None)


def test_eravikulam_closure_is_poi_specific_not_region_demand_drop():
    eravikulam = {
        "poi_id": "munnar_043",
        "name": "Eravikulam National Park",
        "indoor": False,
        "outdoor": True,
        "seasonal_closures": [{"from": "02-01", "to": "03-31", "reason": "Nilgiri tahr calving season"}],
    }
    rows, note = build_poi_season_rows(eravikulam, "munnar", data_dir=DATA_DIR)
    assert len(rows) == 12
    by_month = {r["month"]: r for r in rows}

    assert poi_closed_in_month(eravikulam, 2) is True
    assert poi_closed_in_month(eravikulam, 3) is True
    assert poi_closed_in_month(eravikulam, 12) is False
    assert by_month[2]["closed"] is True
    assert by_month[3]["closed"] is True
    assert by_month[12]["closed"] is False

    # Munnar-wide demand_index remains uniform across POIs and labelled as an estimate.
    assert by_month[2]["demand_index"] == MUNNAR_DEMAND_ESTIMATES[2][0]
    assert by_month[2]["demand_estimated"] is True
    assert by_month[2]["source"] == "web"
    assert "keralatourism.org" in by_month[2]["source_url"]
    assert note and "calving" in note.lower()


def test_missing_region_climate_produces_unknown_hazard_without_crashing(tmp_path):
    rows, _ = build_poi_season_rows({"poi_id": "x_1", "outdoor": True}, "unknown_region", data_dir=tmp_path)
    assert len(rows) == 12
    assert all(r["hazard"] is None and r["hazard_level"] is None and r["demand_index"] is None for r in rows)


def test_generated_signals_snapshot_validates_offline():
    snap_path = DATA_DIR / "signals_snapshot.json"
    assert snap_path.exists()
    store = JsonSignalStore(snap_path)
    meta = store.get_metadata()
    assert meta is not None
    assert meta["demand_is_estimate"] is True
    assert len(meta["sources"]) >= 3

    sample = store.get("munnar_001")
    assert sample is not None
    assert sample["stale"] is False
    assert sample["rating"] is None
    assert sample["rating_count"] is None
    assert sample["price_level"] is None
    assert len(sample["season"]) == 12
