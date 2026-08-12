from __future__ import annotations

import pandas as pd
import pytest

from football_quant.xg import normalize_understat_schedule


def test_normalize_understat_schedule_keeps_completed_xg():
    raw = pd.DataFrame(
        [
            {
                "date": "2025-08-15 19:00:00",
                "season": "2526",
                "home_team": "Liverpool",
                "away_team": "Bournemouth",
                "home_goals": "4",
                "away_goals": "2",
                "home_xg": "2.1",
                "away_xg": "1.2",
                "is_result": True,
            },
            {
                "date": "2025-08-16 12:30:00",
                "season": "2526",
                "home_team": "A",
                "away_team": "B",
                "home_goals": None,
                "away_goals": None,
                "home_xg": None,
                "away_xg": None,
                "is_result": False,
            },
        ]
    )
    result = normalize_understat_schedule(raw)
    assert len(result) == 1
    assert result.loc[0, "goals_home"] == 4
    assert result.loc[0, "xg_away"] == pytest.approx(1.2)


def test_normalize_understat_schedule_rejects_missing_columns():
    with pytest.raises(ValueError, match="missing columns"):
        normalize_understat_schedule(pd.DataFrame({"date": []}))

