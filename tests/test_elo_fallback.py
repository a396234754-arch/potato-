from __future__ import annotations

import pandas as pd
import pytest

from football_quant.elo_fallback import fit_elo_fallback, predict_with_elo_fallback


def sample_data():
    teams = {"A": 1700, "B": 1600, "C": 1500, "D": 1400}
    matches = []
    start = pd.Timestamp("2024-01-01")
    for index in range(120):
        home = ("A", "B")[index % 2]
        away = ("C", "D")[index % 2]
        result = index % 5
        matches.append(
            {
                "date": start + pd.Timedelta(index, unit="D"),
                "home_team": home,
                "away_team": away,
                "goals_home": 1 if result != 0 else 0,
                "goals_away": 1 if result in {0, 1} else 0,
            }
        )
    history = pd.DataFrame(
        [
            {
                "team": team,
                "source_team": team,
                "valid_from": pd.Timestamp("2023-01-01"),
                "valid_to": pd.Timestamp("2027-01-01"),
                "elo": elo,
            }
            for team, elo in teams.items()
        ]
    )
    return pd.DataFrame(matches), history


def test_fit_elo_fallback_uses_covered_historical_matches():
    matches, history = sample_data()
    parameters, count = fit_elo_fallback(matches, history)
    assert count == 120
    assert parameters.elo_coefficient >= 0


def test_predict_elo_fallback_supports_promoted_team_alias():
    matches, history = sample_data()
    ratings = pd.DataFrame(
        [
            {"rating_date": "2026-08-09", "team": "A", "elo": 1700},
            {"rating_date": "2026-08-09", "team": "Coventry", "elo": 1600},
        ]
    )
    prediction = predict_with_elo_fallback(
        matches,
        history,
        ratings,
        "A",
        "Coventry City FC",
        kickoff=pd.Timestamp("2026-08-21T19:00:00Z"),
    )
    assert prediction["away_team"] == "Coventry"
    assert prediction["model_kind"] == "elo-only-new-team-fallback"
    assert sum(prediction[label] for label in ("home", "draw", "away")) == pytest.approx(1)
