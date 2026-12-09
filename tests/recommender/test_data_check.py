"""Tests for ORBiS Phase II (M3): recommender/data_check.py."""

import copy
from pathlib import Path

from recommender.data_check import (
    check_file,
    check_place,
    check_poi,
    check_poi_dataset,
    check_poi_file,
)

GOOD = {
    "match": ["Tea Museum"],
    "source": "https://example.org/x",
    "visit_duration_minutes": 60,
    "opening_windows": [["09:00", "17:00"]],
    "entry_cost": 100,
    "closed_weekdays": [0],
    "rain": "ok",
}


def test_good_place_has_no_errors_or_warnings():
    assert check_place(GOOD, "x") == ([], [])


def test_estimate_is_a_warning_not_an_error():
    e, w = check_place({**GOOD, "source": "estimate"}, "x")
    assert e == [] and len(w) == 1


def test_each_mistake_is_named():
    cases = [
        ({"source": "trust me"}, "source"),
        ({"visit_duration_minutes": 0}, "visit_duration_minutes"),
        ({"opening_windows": [["17:00", "09:00"]]}, "closes before"),
        ({"closed_weekdays": [7]}, "closed_weekdays"),
        ({"rain": "maybe"}, "rain"),
        ({"match": []}, "match"),
        (
            {
                "seasonal_closures": [
                    {"from": "12-20", "to": "01-10", "reason": "x", "source": "curated"}
                ]
            },
            "source_url",
        ),
    ]
    for patch, word in cases:
        e, _ = check_place({**copy.deepcopy(GOOD), **patch}, "x")
        assert any(word in m for m in e), (patch, e)


def test_real_munnar_file_has_no_errors():
    errors, warns, n = check_file(Path("data/overrides/munnar.json"))
    assert errors == [] and n == 22 and len(warns) == 12


GOOD_POI = {
    "poi_id": "munnar_001",
    "name": "Mattupetty Dam",
    "category": "nature",
    "description": "Concrete gravity dam and reservoir in the hills near Munnar.",
    "latitude": 10.106389,
    "longitude": 77.123889,
    "source": "https://www.dtpcidukki.com/destination/mattupetty-dam",
}


def test_valid_poi_has_no_errors_or_warnings():
    assert check_poi(GOOD_POI, "poi") == ([], [])


def test_valid_poi_with_fetch_sources_has_no_errors_or_warnings():
    poi = {
        **GOOD_POI,
        "category": "religious",
        "subcategory": "temple",
        "sources": ["osm", "wikidata"],
    }
    poi.pop("source")
    assert check_poi(poi, "poi") == ([], [])


def test_null_empty_and_placeholder_descriptions_are_warnings():
    for desc, snippet in [
        (None, "missing description"),
        ("", "empty description"),
        ("   ", "empty description"),
        ("Mattupetty Dam (nature).", "placeholder"),
    ]:
        e, w = check_poi({**GOOD_POI, "description": desc}, "poi")
        assert e == []
        assert any(snippet in m for m in w), (desc, w)


def test_poi_missing_name_id_category_and_invalid_coords_are_errors():
    cases = [
        ({"poi_id": ""}, "poi_id"),
        ({"poi_id": None}, "poi_id"),
        ({"name": ""}, "name"),
        ({"name": None}, "name"),
        ({"category": ""}, "category"),
        ({"category": None}, "category"),
        ({"category": "invalid_cat"}, "invalid category"),
        ({"latitude": 91.0}, "latitude"),
        ({"latitude": -95.0}, "latitude"),
        ({"latitude": True}, "latitude"),
        ({"longitude": 181.0}, "longitude"),
        ({"longitude": None}, "longitude"),
    ]
    for patch, word in cases:
        e, _ = check_poi({**GOOD_POI, **patch}, "poi")
        assert any(word in m for m in e), (patch, e)


def test_poi_missing_and_invalid_source():
    no_src = dict(GOOD_POI)
    no_src.pop("source")
    e, w = check_poi(no_src, "poi")
    assert e == [] and any("missing source" in m for m in w)

    for est in ["estimate", " estimate ", "estimate ", " Estimate"]:
        e_est, w_est = check_poi({**GOOD_POI, "source": est}, "poi")
        assert e_est == [] and any("estimate" in m for m in w_est), est

    for valid_src in [" https://www.dtpcidukki.com/destination/mattupetty-dam ", " osm ", "wikidata"]:
        e_val, w_val = check_poi({**GOOD_POI, "source": valid_src}, "poi")
        assert (e_val, w_val) == ([], []), valid_src

    for bad_patch in [{"source": "trust me"}, {"source": ""}, {"source": "   "}, {"sources": []}]:
        e_bad, _ = check_poi({**GOOD_POI, **bad_patch}, "poi")
        assert e_bad, bad_patch


def test_poi_missing_and_invalid_subcategory():
    no_sub_nature = dict(GOOD_POI)
    e_ok, w_ok = check_poi(no_sub_nature, "poi")
    assert e_ok == [] and w_ok == []

    no_sub_religious = {**GOOD_POI, "category": "religious"}
    e_rel, w_rel = check_poi(no_sub_religious, "poi")
    assert e_rel == [] and any("subcategory" in m for m in w_rel)

    bad_sub = {**GOOD_POI, "category": "religious", "subcategory": "other"}
    e_bad, _ = check_poi(bad_sub, "poi")
    assert any("invalid subcategory" in m for m in e_bad)


def test_poi_dataset_duplicate_ids_and_duplicate_names_coords():
    dup_id_rows = [
        GOOD_POI,
        {**GOOD_POI, "name": "Different Place", "latitude": 10.2, "longitude": 77.2},
    ]
    e_id, _ = check_poi_dataset(dup_id_rows, "pois")
    assert any("duplicate poi_id" in m for m in e_id)

    dup_coord_rows = [
        GOOD_POI,
        {**GOOD_POI, "poi_id": "munnar_002", "name": "Mattupetty Dam!", "latitude": 10.1064, "longitude": 77.1239},
    ]
    e_coord, w_coord = check_poi_dataset(dup_coord_rows, "pois")
    assert e_coord == []
    assert any("duplicate normalized name" in m for m in w_coord)

    # Distinct viewpoints ~600m apart sharing a name must not trigger duplicate coordinate warning.
    nearby_distinct_rows = [
        {**GOOD_POI, "poi_id": "munnar_089", "name": "Photo Point", "category": "viewpoint",
         "latitude": 10.039943, "longitude": 77.11287},
        {**GOOD_POI, "poi_id": "munnar_090", "name": "Photo Point", "category": "viewpoint",
         "latitude": 10.04529, "longitude": 77.11248},
    ]
    e_near, w_near = check_poi_dataset(nearby_distinct_rows, "pois")
    assert e_near == [] and not any("duplicate" in m for m in w_near)


_REPO = Path(__file__).resolve().parents[2]


def test_existing_poi_files_validate_without_errors():
    # recommender/data/pois.json is committed and always checked. The data/*_pois.json files are generated by the fetch
    # engine and git-ignored (.gitignore: data/*_pois.json), so they are checked whenever they exist on this machine.
    committed = [_REPO / "recommender/data/pois.json"]
    generated = [p for p in (_REPO / "data/munnar_pois.json", _REPO / "data/munnar_pois.generated.json") if p.is_file()]
    for path in committed + generated:
        errors, warns, n = check_poi_file(path)
        assert errors == [] and n > 0
        assert len(warns) >= n  # existing JSON datasets omit 'source'
