"""Bookmaker margin removal, model comparison, and constrained staking."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from math import isfinite
from typing import Iterable

from .probabilities import LABELS, normalize_1x2


def _decimal_odds(values: Iterable[float]) -> tuple[float, float, float]:
    odds = tuple(float(value) for value in values)
    if len(odds) != 3:
        raise ValueError("1X2 odds must contain exactly three values")
    if any(not isfinite(value) or value <= 1 for value in odds):
        raise ValueError("decimal odds must be finite and greater than 1")
    return odds  # type: ignore[return-value]


def devig_1x2(values: Iterable[float]) -> tuple[float, float, float]:
    """Remove the bookmaker margin with proportional normalization."""
    odds = _decimal_odds(values)
    return normalize_1x2(1 / value for value in odds)


def kelly_fraction(probability: float, decimal_odds: float) -> float:
    """Return full Kelly, floored at zero for non-positive expected value."""
    probability = float(probability)
    decimal_odds = float(decimal_odds)
    if not isfinite(probability) or not 0 <= probability <= 1:
        raise ValueError("probability must be between 0 and 1")
    if not isfinite(decimal_odds) or decimal_odds <= 1:
        raise ValueError("decimal odds must be finite and greater than 1")
    net_odds = decimal_odds - 1
    value = (net_odds * probability - (1 - probability)) / net_odds
    return max(0.0, value)


@dataclass(frozen=True)
class MarketSelection:
    outcome: str
    model_probability: float
    market_probability: float
    decimal_odds: float
    probability_edge: float
    expected_return: float
    full_kelly: float
    stake_fraction: float
    stake: float


@dataclass(frozen=True)
class MarketComparison:
    overround: float
    bankroll: float
    selections: tuple[MarketSelection, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "overround": self.overround,
            "bankroll": self.bankroll,
            "selections": [asdict(selection) for selection in self.selections],
        }


def compare_market(
    model_probabilities: Iterable[float],
    decimal_odds: Iterable[float],
    *,
    market_probabilities: Iterable[float] | None = None,
    bankroll: float = 0,
    kelly_multiplier: float = 0.25,
    min_edge: float = 0.03,
    max_selection_fraction: float = 0.01,
    max_total_fraction: float = 0.02,
) -> MarketComparison:
    """Compare model and market consensus while pricing EV at offered odds."""
    model = normalize_1x2(model_probabilities)
    odds = _decimal_odds(decimal_odds)
    market = (
        devig_1x2(odds)
        if market_probabilities is None
        else normalize_1x2(market_probabilities)
    )
    bankroll = float(bankroll)
    parameters = (kelly_multiplier, min_edge, max_selection_fraction, max_total_fraction)
    if not isfinite(bankroll) or bankroll < 0:
        raise ValueError("bankroll must be finite and non-negative")
    if any(not isfinite(value) or value < 0 for value in parameters):
        raise ValueError("staking parameters must be finite and non-negative")
    if kelly_multiplier > 1:
        raise ValueError("kelly_multiplier cannot exceed 1")
    if max_selection_fraction > 1 or max_total_fraction > 1:
        raise ValueError("staking fractions cannot exceed 1")

    raw_fractions = []
    for probability, market_probability, price in zip(model, market, odds):
        edge = probability - market_probability
        fraction = kelly_fraction(probability, price) * kelly_multiplier
        if edge < min_edge:
            fraction = 0.0
        raw_fractions.append(min(fraction, max_selection_fraction))

    total = sum(raw_fractions)
    if total > max_total_fraction and total > 0:
        scale = max_total_fraction / total
        raw_fractions = [value * scale for value in raw_fractions]

    selections = tuple(
        MarketSelection(
            outcome=label,
            model_probability=probability,
            market_probability=market_probability,
            decimal_odds=price,
            probability_edge=probability - market_probability,
            expected_return=probability * price - 1,
            full_kelly=kelly_fraction(probability, price),
            stake_fraction=stake_fraction,
            stake=bankroll * stake_fraction,
        )
        for label, probability, market_probability, price, stake_fraction in zip(
            LABELS, model, market, odds, raw_fractions
        )
    )
    return MarketComparison(
        overround=sum(1 / price for price in odds) - 1,
        bankroll=bankroll,
        selections=selections,
    )
