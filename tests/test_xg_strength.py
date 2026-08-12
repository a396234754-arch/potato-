from __future__ import annotations

from datetime import timedelta

import pandas as pd
import pytest

from football_quant.xg import XgHistoryError, expected_goals_from_xg


def history() -> pd.DataFrame:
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


def test_expected_goals_use_only_matches_before_cutoff():
    matches = history()
    matches.loc[len(matches)] = {
        "date": pd.Timestamp("2026-01-01"),
        "home_team": "Home",
        "away_team": "Away",
        "xg_home": 99,
        "xg_away": 99,
    }
    expectation = expected_goals_from_xg(
        matches, "Home", "Away", as_of=pd.Timestamp("2025-12-01")
    )
    assert expectation.home_lambda < 4
    assert expectation.away_lambda < 4
    assert expectation.home_matches == 6
    assert expectation.away_matches == 6


def test_expected_goals_accepts_timezone_aware_cutoff():
    expectation = expected_goals_from_xg(
        history(), "Home", "Away", as_of=pd.Timestamp("2025-12-01T00:00:00Z")
    )
    assert expectation.home_matches == 6
    assert expectation.away_matches == 6


def test_expected_goals_falls_back_when_history_is_insufficient():
    with pytest.raises(XgHistoryError, match="insufficient"):
        expected_goals_from_xg(
            history().head(2), "Home", "Away", as_of=pd.Timestamp("2025-12-01")
        )
