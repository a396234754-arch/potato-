import math

import pytest

from football_quant.probabilities import (
    actual_label,
    brier_score,
    fair_odds,
    log_loss,
    normalize_1x2,
)


def test_normalize_1x2():
    assert normalize_1x2([2, 1, 1]) == pytest.approx((0.5, 0.25, 0.25))


def test_fair_odds_are_reciprocals():
    assert fair_odds([0.5, 0.25, 0.25]) == pytest.approx((2.0, 4.0, 4.0))


def test_scores_reward_correct_confident_prediction():
    strong = (0.8, 0.1, 0.1)
    weak = (0.4, 0.3, 0.3)
    assert log_loss("home", strong) < log_loss("home", weak)
    assert brier_score("home", strong) < brier_score("home", weak)


def test_zero_probability_has_infinite_fair_odds():
    assert math.isinf(fair_odds([1, 0, 0])[1])


@pytest.mark.parametrize(
    ("home_goals", "away_goals", "expected"),
    [(2, 0, "home"), (1, 1, "draw"), (0, 3, "away")],
)
def test_actual_label(home_goals, away_goals, expected):
    assert actual_label(home_goals, away_goals) == expected


@pytest.mark.parametrize("values", [[], [1, 2], [1, 2, 3, 4], [-1, 1, 1], [0, 0, 0]])
def test_invalid_probabilities(values):
    with pytest.raises(ValueError):
        normalize_1x2(values)
