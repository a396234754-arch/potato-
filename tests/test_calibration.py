from __future__ import annotations

import pandas as pd
import pytest
from datetime import timedelta

from football_quant.calibration import (
    apply_context_tilt,
    blend_probabilities,
    fit_market_calibration,
)


def test_blend_probabilities_respects_endpoints():
    model = (0.6, 0.25, 0.15)
    market = (0.4, 0.3, 0.3)

    assert blend_probabilities(model, market, model_weight=1) == pytest.approx(model)
    assert blend_probabilities(model, market, model_weight=0) == pytest.approx(market)


def test_context_tilt_boosts_home_when_away_is_more_fatigued():
    adjusted = apply_context_tilt((0.4, 0.3, 0.3), home_advantage=0.5, weight=0.4)

    assert adjusted[0] > 0.4
    assert adjusted[2] < 0.3


def test_market_calibration_uses_chronological_holdout():
    rows = []
    for index in range(160):
        actual = ("home", "draw", "away")[index % 3]
        market = {
            "home": (1.7, 4.0, 5.0),
            "draw": (3.0, 2.4, 3.2),
            "away": (5.0, 4.0, 1.7),
        }[actual]
        rows.append(
            {
                "date": pd.Timestamp("2024-01-01") + timedelta(days=index),
                "actual": actual,
                "p_home": 1 / 3,
                "p_draw": 1 / 3,
                "p_away": 1 / 3,
                "market_home_odds": market[0],
                "market_draw_odds": market[1],
                "market_away_odds": market[2],
                "home_fatigue_advantage": 0.0,
            }
        )

    config, report = fit_market_calibration(pd.DataFrame(rows), min_train=100)

    assert config.sample_size == 160
    assert config.model_weight < 0.5
    assert config.fatigue_weight == 0
    assert report["validation_matches"] == 32
    assert report["validation_metrics"]["blended_log_loss"] < report["validation_metrics"]["team_model_log_loss"]
    assert report["validation_reliability"]["matches"] == 32
