
from recommender.weather_scoring import calculate_weather_score


def test_rainy_weather_with_indoor_poi():
    assert calculate_weather_score("rainy", True, False) == 1


def test_rainy_weather_with_outdoor_poi():
    assert calculate_weather_score("rainy", False, True) == 0


def test_clear_weather_with_outdoor_poi():
    assert calculate_weather_score("clear", False, True) == 1


def test_clear_weather_with_indoor_poi():
    assert calculate_weather_score("clear", True, False) == 0


def test_cloudy_weather_with_outdoor_poi():
    assert calculate_weather_score("cloudy", False, True) == 1


def test_hot_weather_with_indoor_poi():
    assert calculate_weather_score("hot", True, False) == 1


def test_hot_weather_with_outdoor_poi():
    assert calculate_weather_score("hot", False, True) == 0


def test_unknown_weather_returns_zero():
    assert calculate_weather_score("snowy", True, True) == 0


def test_weather_condition_is_case_insensitive():
    assert calculate_weather_score("RAINY", True, False) == 1


import pytest


@pytest.mark.parametrize(
    "weather, indoor, outdoor",
    [
        ("rainy", "yes", False),
        ("clear", True, 1),
        ("hot", None, False),
    ],
)
def test_invalid_indoor_outdoor_flags_are_rejected(
    weather, indoor, outdoor
):
    with pytest.raises(ValueError):
        calculate_weather_score(weather, indoor, outdoor)


def test_empty_weather_condition_returns_zero():
    assert calculate_weather_score("", True, False) == 0


def test_whitespace_weather_condition_returns_zero():
    assert calculate_weather_score("   ", True, False) == 0


def test_weather_condition_with_surrounding_spaces():
    assert calculate_weather_score(" rainy ", True, False) == 1
