from __future__ import annotations

from datetime import timedelta

import pandas as pd

from football_quant.model import predict_hybrid_1x2


class FakeGrid:
    home_draw_away = (0.5, 0.25, 0.25)
    home_goal_expectation = 1.5
    away_goal_expectation = 1.0


class FakeModel:
    params = {"rho": 0.0}

    def predict(self, home_team, away_team):
        return FakeGrid()


def xg_history() -> pd.DataFrame:
    rows = []
    for index in range(6):
        rows.append(
            {
                "date": pd.Timestamp("2025-01-01") + timedelta(days=index * 7),
                "home_team": "Home",
                "away_team": "Other",
                "xg_home": 2.0,
                "xg_away": 0.8,
            }
        )
        rows.append(
            {
                "date": pd.Timestamp("2025-01-02") + timedelta(days=index * 7),
                "home_team": "Other",
                "away_team": "Away",
                "xg_home": 1.0,
                "xg_away": 1.6,
            }
        )
    return pd.DataFrame(rows)


def test_hybrid_prediction_uses_xg_when_history_is_sufficient():
    prediction = predict_hybrid_1x2(
        FakeModel(),
        xg_history(),
        "Home",
        "Away",
        as_of=pd.Timestamp("2025-12-01"),
        xg_alpha=1,
    )
    assert prediction.xg_used is True
    assert prediction.xg_home_goals is not None
    assert prediction.expected_home_goals == prediction.xg_home_goals
    assert prediction.home + prediction.draw + prediction.away == 1


def test_hybrid_prediction_falls_back_to_dc_when_xg_is_missing():
    prediction = predict_hybrid_1x2(
        FakeModel(),
        xg_history().head(1),
        "Home",
        "Away",
        as_of=pd.Timestamp("2025-12-01"),
    )
    assert prediction.xg_used is False
    assert prediction.expected_home_goals == 1.5
    assert prediction.home == 0.5


def test_hybrid_prediction_applies_leakage_safe_elo_tilt():
    history = pd.DataFrame(
        [
            {
                "team": "Home",
                "source_team": "Home",
                "valid_from": pd.Timestamp("2025-01-01"),
                "valid_to": pd.Timestamp("2025-12-31"),
                "elo": 1700,
            },
            {
                "team": "Away",
                "source_team": "Away",
                "valid_from": pd.Timestamp("2025-01-01"),
                "valid_to": pd.Timestamp("2025-12-31"),
                "elo": 1500,
            },
        ]
    )
    prediction = predict_hybrid_1x2(
        FakeModel(),
        None,
        "Home",
        "Away",
        as_of=pd.Timestamp("2025-12-01"),
        elo_history=history,
        elo_weight=0.5,
    )

    assert prediction.elo_used is True
    assert prediction.elo_difference == 200
    assert prediction.home > 0.5
    assert prediction.away < 0.25


def test_hybrid_prediction_rejects_excessive_elo_weight():
    import pytest

    with pytest.raises(ValueError, match="between 0 and 5"):
        predict_hybrid_1x2(
            FakeModel(),
            None,
            "Home",
            "Away",
            as_of=pd.Timestamp("2025-12-01"),
            elo_weight=6,
        )
