"""Tests for ORBiS Phase II (M3): recommender/data_check.py."""

import copy
from pathlib import Path

from recommender.data_check import check_file, check_place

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
