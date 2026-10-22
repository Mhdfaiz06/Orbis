import json
from datetime import time

import pytest

from backend.app.scheduling.models import POIType, WeatherCondition
from backend.app.services.pipeline import (
    CATEGORY_TO_POI_TYPE,
    AdapterError,
    parse_weather,
    poi_type_for,
    to_scheduler_pois,
    to_trip_request,
)
from backend.app.services.poi_repository import (
    POIDataError,
    apply_overrides,
    load_overrides,
    load_region_pois,
    recommender_view,
)
from fetch_engine.export import RECOMMENDER_CATEGORY
from recommender.models import Recommendation, UserPreferences

from .conftest import make_preferences


def recommendation(poi, score=7, mandatory=False):
    return Recommendation(
        poi_id=poi["poi_id"],
        name=poi["name"],
        score_breakdown={
            "interest_match": 2,
            "category_match": 2,
            "must_visit": 2 if mandatory else 0,
            "poi_relevance": 1,
            "budget_match": 1,
            "weather_suitability": 1,
        },
        recommendation_score=score,
        reason="test",
        mandatory=mandatory,
    )


def test_every_recommender_category_is_mapped():
    # The fetch engine's export vocabulary is the source of recommender categories.
    assert set(RECOMMENDER_CATEGORY.values()) == set(CATEGORY_TO_POI_TYPE)


def test_religious_places_split_by_name():
    assert poi_type_for("religious", "St. Thomas Church") is POIType.CHURCH
    assert poi_type_for("religious", "Juma Masjid") is POIType.MOSQUE
    assert poi_type_for("religious", "Sree Subramanya Temple") is POIType.TEMPLE


def test_religious_subcategory_beats_name_guess():
    # "Christ Church Temple Road" would be guessed as a church; the data says temple.
    assert poi_type_for("religious", "Christ Church Temple Road", "temple") is POIType.TEMPLE
    assert poi_type_for("religious", "CSI Munnar", "church") is POIType.CHURCH
    with pytest.raises(AdapterError, match="subcategory"):
        poi_type_for("religious", "X", "synagogue")


def test_unknown_category_is_rejected():
    with pytest.raises(AdapterError, match="No POIType mapping"):
        poi_type_for("spaceport", "Moon Base")


def test_weather_aliases():
    assert parse_weather("rainy") is WeatherCondition.RAIN
    assert parse_weather("Heavy Rain") is WeatherCondition.HEAVY_RAIN
    with pytest.raises(AdapterError):
        parse_weather("volcanic")


def test_scheduler_poi_fields_come_from_data(poi_rows):
    lake = poi_rows[1]
    [poi] = to_scheduler_pois([recommendation(lake, score=8)], poi_rows)

    assert poi.id == lake["poi_id"]
    assert (poi.location.latitude, poi.location.longitude) == (lake["latitude"], lake["longitude"])
    assert poi.entry_cost == lake["entry_cost"]
    assert poi.visit_duration_minutes == lake["visit_duration_minutes"]
    assert poi.preference_score == 8
    assert poi.poi_type is POIType.NATURE
    # Default opening window when no override exists.
    assert [(w.start, w.end) for w in poi.opening_windows] == [(time(9), time(18))]
    # Outdoor-only places are not suitable in rain; indoor ones are.
    assert not poi.is_weather_suitable(WeatherCondition.RAIN)
    [museum] = to_scheduler_pois([recommendation(poi_rows[8])], poi_rows)
    assert museum.is_weather_suitable(WeatherCondition.RAIN)


def test_unknown_recommended_id_is_rejected(poi_rows):
    fake = dict(poi_rows[0], poi_id="invented_999")

    with pytest.raises(AdapterError, match="not in the POI data"):
        to_scheduler_pois([recommendation(fake)], poi_rows)


def test_trip_request_splits_budget_per_day():
    request = to_trip_request(UserPreferences(**make_preferences(budget=3000, number_of_days=3)))

    assert request.budget == 1000
    assert request.must_visit == []
    assert request.start_date.isoformat() == "2026-11-03"
    assert request.daily_end_time == time(18)


def test_trip_request_rejects_bad_times():
    with pytest.raises(AdapterError):
        to_trip_request(UserPreferences(**make_preferences(daily_start_time="18:00", daily_end_time="09:00")))


def test_overrides_merge_by_name(data_dir):
    pois = load_region_pois("munnar", data_dir)
    museum = next(p for p in pois if p["name"] == "Fixture Tea Museum")

    assert museum["opening_windows"] == [["10:00", "17:00"]]
    assert museum["closed_weekdays"] == [0]
    assert museum["override_source"] == "estimate"
    # The recommender only ever sees the contract fields.
    assert set(recommender_view(museum)) == {
        "poi_id", "name", "category", "description", "latitude", "longitude",
        "visit_duration_minutes", "entry_cost", "indoor", "outdoor",
    }

    [poi] = to_scheduler_pois([recommendation(museum)], pois)
    assert poi.operating_days == {1, 2, 3, 4, 5, 6}
    assert [(w.start, w.end) for w in poi.opening_windows] == [(time(10), time(17))]


def test_override_without_source_is_rejected(tmp_path):
    (tmp_path / "overrides").mkdir()
    (tmp_path / "overrides" / "munnar.json").write_text(
        json.dumps({"places": [{"match": ["x"], "entry_cost": 10}]}), encoding="utf-8"
    )

    with pytest.raises(POIDataError, match="source"):
        load_overrides("munnar", tmp_path)


def test_override_entry_cost_applies(poi_rows):
    patched = apply_overrides(poi_rows, [{"poi_id": "fx_002", "entry_cost": 99, "source": "estimate"}])

    assert patched[1]["entry_cost"] == 99
    assert poi_rows[1]["entry_cost"] == 30  # input not mutated


def test_missing_poi_file_fails_loudly(tmp_path):
    with pytest.raises(POIDataError, match="fetch_engine.pipeline"):
        load_region_pois("munnar", tmp_path)


def test_repo_munnar_overrides_file_is_valid():
    from backend.app.config import REPO_ROOT

    places = load_overrides("munnar", REPO_ROOT / "data")

    assert len(places) >= 7
    assert all(p["source"] for p in places)


def test_entry_cost_known_only_when_an_override_sets_it(poi_rows):
    patched = apply_overrides(
        poi_rows,
        [
            {"poi_id": "fx_002", "entry_cost": 99, "source": "estimate"},
            {"poi_id": "fx_003", "visit_duration_minutes": 30, "source": "estimate"},
        ],
    )
    known = {p["poi_id"]: p["entry_cost_known"] for p in patched}

    assert known["fx_002"] is True
    # An override without entry_cost, and the fetch default 0, are not known prices.
    assert known["fx_003"] is False and known["fx_001"] is False
