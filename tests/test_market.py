import pytest

from football_quant.market import compare_market, devig_1x2, kelly_fraction


def test_devig_probabilities_sum_to_one_and_remove_overround():
    odds = (2.0, 3.4, 4.0)
    probabilities = devig_1x2(odds)
    assert sum(probabilities) == pytest.approx(1)
    assert sum(1 / value for value in odds) > 1


def test_kelly_is_zero_for_negative_expected_value():
    assert kelly_fraction(0.4, 2.0) == 0
    assert kelly_fraction(0.6, 2.0) == pytest.approx(0.2)


def test_market_comparison_caps_selection_and_total_exposure():
    comparison = compare_market(
        (0.7, 0.2, 0.1),
        (2.0, 4.0, 8.0),
        bankroll=10_000,
        min_edge=0,
        max_selection_fraction=0.01,
        max_total_fraction=0.015,
    )
    assert all(selection.stake_fraction <= 0.01 for selection in comparison.selections)
    assert sum(selection.stake_fraction for selection in comparison.selections) <= 0.015
    assert sum(selection.stake for selection in comparison.selections) <= 150


def test_minimum_edge_can_force_no_stake():
    comparison = compare_market(
        (0.5, 0.3, 0.2), (2.0, 3.2, 4.5), bankroll=1_000, min_edge=0.5
    )
    assert all(selection.stake == 0 for selection in comparison.selections)


def test_staking_fractions_cannot_exceed_one():
    with pytest.raises(ValueError, match="cannot exceed 1"):
        compare_market(
            (0.7, 0.2, 0.1), (2.0, 4.0, 8.0), max_selection_fraction=1.5
        )
    with pytest.raises(ValueError, match="cannot exceed 1"):
        compare_market(
            (0.7, 0.2, 0.1), (2.0, 4.0, 8.0), max_total_fraction=1.5
        )


def test_consensus_probabilities_are_separate_from_best_prices():
    comparison = compare_market(
        (0.5, 0.3, 0.2),
        (2.1, 3.6, 4.5),
        market_probabilities=(0.45, 0.30, 0.25),
        min_edge=0,
    )
    assert [selection.market_probability for selection in comparison.selections] == [
        0.45,
        0.30,
        0.25,
    ]
    assert comparison.selections[0].expected_return == pytest.approx(0.05)


@pytest.mark.parametrize("odds", [(1, 3, 3), (2, 3), (2, float("inf"), 3)])
def test_invalid_decimal_odds_are_rejected(odds):
    with pytest.raises(ValueError):
        devig_1x2(odds)
