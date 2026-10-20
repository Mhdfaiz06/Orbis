
from recommender.scoring import calculate_budget_score


def test_high_budget_and_low_entry_cost():
    assert calculate_budget_score(10000, 500) == 1


def test_high_budget_and_higher_entry_cost():
    assert calculate_budget_score(10000, 1500) == 0


def test_low_budget_and_low_entry_cost():
    assert calculate_budget_score(2000, 100) == 1


def test_low_budget_and_higher_entry_cost():
    assert calculate_budget_score(2000, 300) == 0


def test_entry_cost_exactly_ten_percent_of_budget():
    assert calculate_budget_score(5000, 500) == 1


def test_entry_cost_just_above_ten_percent():
    assert calculate_budget_score(5000, 501) == 0


def test_zero_entry_cost():
    assert calculate_budget_score(5000, 0) == 1




import pytest


@pytest.mark.parametrize(
    "budget, entry_cost",
    [
        (-1000, 100),
        (5000, -1),
        (0, 0),
    ],
)
def test_invalid_budget_or_entry_cost(budget, entry_cost):
    with pytest.raises(ValueError):
        calculate_budget_score(budget, entry_cost)


def test_zero_budget_with_positive_entry_cost():
    with pytest.raises(ValueError):
        calculate_budget_score(0, 100)
