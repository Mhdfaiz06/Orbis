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
    assert set(RECOMMENDER_CATEGORY.values()) == set(CATEGORY_TO_POI_TYPE)


def test_religious_places_split_by_name():
    assert poi_type_for("religious", "St. Thomas Church") is POIType.CHURCH
    assert poi_type_for("religious", "Juma Masjid") is POIType.MOSQUE
    assert poi_type_for("religious", "Sree Subramanya Temple") is POIType.TEMPLE


def test_religious_subcategory_beats_name_guess():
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
    assert [(w.start, w.end) for w in poi.opening_windows] == [(time(9), time(18))]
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
    assert poi_rows[1]["entry_cost"] == 30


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
    assert known["fx_003"] is False and known["fx_001"] is False


def test_load_region_pois_preserves_external_identifiers_and_legacy_rows(tmp_path):
    rows = [
        {
            "poi_id": "munnar_001",
            "poi_key": " osm:node/101 ",
            "osm_id": "node/101",
            "wikidata_id": "Q101",
            "google_place_id": " ChIJ_abc101 ",
            "name": "Tea Estate Viewpoint",
            "category": "viewpoint",
            "description": "Scenic valley viewpoint.",
            "latitude": 10.0889,
            "longitude": 77.0595,
            "visit_duration_minutes": 45,
            "entry_cost": 0,
            "indoor": False,
            "outdoor": True,
        },
        {
            "poi_id": "munnar_002",
            "name": "Legacy Shrine",
            "category": "religious",
            "subcategory": None,
            "wikidata_id": None,
            "google_place_id": "   ",
            "description": "Old legacy entry without external IDs.",
            "latitude": 10.0910,
            "longitude": 77.0610,
            "visit_duration_minutes": 30,
            "entry_cost": 0,
            "indoor": True,
            "outdoor": False,
        },
    ]
    (tmp_path / "munnar_pois.json").write_text(json.dumps(rows), encoding="utf-8")

    loaded = {p["poi_id"]: p for p in load_region_pois("munnar", tmp_path)}
    p1 = loaded["munnar_001"]
    assert p1["poi_key"] == "osm:node/101"
    assert p1["osm_id"] == "node/101"
    assert p1["wikidata_id"] == "Q101"
    assert p1["google_place_id"] == "ChIJ_abc101"
    assert set(recommender_view(p1)) == {
        "poi_id", "name", "category", "description", "latitude", "longitude",
        "visit_duration_minutes", "entry_cost", "indoor", "outdoor",
    }

    p2 = loaded["munnar_002"]
    assert "poi_key" not in p2
    assert "osm_id" not in p2
    assert "google_place_id" not in p2
    assert "wikidata_id" not in p2


def test_exporter_google_matcher_and_poi_repository_roundtrip(tmp_path):
    from fetch_engine.export import to_recommender_json, write_json
    from fetch_engine.models import POI
    from fetch_engine.sources.google_match import match_pois_to_google

    raw_pois = [
        POI(
            name="KDHP Tea Museum",
            latitude=10.0889,
            longitude=77.0595,
            sources=["osm", "wikidata"],
            osm_id="node/3",
            wikidata_id="Q333",
            category="museum_gallery",
        ),
        POI(
            name="Temple",
            latitude=10.0774,
            longitude=77.0583,
            sources=["osm"],
            osm_id="node/4",
            category="worship_site",
        ),
    ]
    exported = to_recommender_json(raw_pois, "munnar", include_ids=True)
    matched, report = match_pois_to_google(
        exported,
        search_fn=lambda poi: [
            {
                "id": "ChIJ_kdhp_tea",
                "displayName": {"text": "KDHP Tea Museum"},
                "location": {"latitude": poi["latitude"], "longitude": poi["longitude"]},
            }
        ],
        dry_run=False,
    )
    assert len(report["proposed"]) == 1
    assert len(report["skipped_generic"]) == 1

    write_json(matched, tmp_path / "munnar_pois.json")
    loaded = {p["name"]: p for p in load_region_pois("munnar", tmp_path)}

    museum = loaded["KDHP Tea Museum"]
    assert museum["poi_key"] == "osm:node/3"
    assert museum["osm_id"] == "node/3"
    assert museum["wikidata_id"] == "Q333"
    assert museum["google_place_id"] == "ChIJ_kdhp_tea"

    temple = loaded["Temple"]
    assert temple["poi_key"] == "osm:node/4"
    assert temple["osm_id"] == "node/4"
    assert "google_place_id" not in temple
