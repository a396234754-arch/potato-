from __future__ import annotations

import pandas as pd
import pytest

from football_quant.context import fixture_schedule_context, team_schedule_load


def matches() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {"date": "2026-08-10", "home_team": "Home", "away_team": "Other"},
            {"date": "2026-08-17", "home_team": "Other", "away_team": "Home"},
            {"date": "2026-08-19", "home_team": "Away", "away_team": "Other"},
        ]
    )


def test_schedule_load_uses_only_matches_before_kickoff():
    load = team_schedule_load(matches(), "Home", as_of=pd.Timestamp("2026-08-20T19:00:00Z"))

    assert load.matches_last_14d == 2
    assert load.rest_days == pytest.approx(3.79, abs=0.01)
    assert load.short_rest_index > 0


def test_fixture_context_reports_relative_fatigue():
    context = fixture_schedule_context(
        matches(), "Home", "Away", as_of=pd.Timestamp("2026-08-20T19:00:00Z")
    )

    assert context["home_fatigue_advantage"] > 0
    assert "Premier League" in context["scope"]
