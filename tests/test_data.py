from __future__ import annotations

import pandas as pd

from football_quant.data import (
    enrich_matches_with_market_odds,
    load_cached_market_odds,
    load_matches,
    save_matches,
)


def test_cached_market_odds_skip_invalid_current_season(tmp_path):
    (tmp_path / "E0_2526.csv").write_text(
        "Date,HomeTeam,AwayTeam,AvgH,AvgD,AvgA,AvgCH,AvgCD,AvgCA\n"
        "17/08/2025,Man United,Arsenal,2.5,3.4,2.8,2.6,3.5,2.7\n",
        encoding="utf-8",
    )
    (tmp_path / "E0_2627.csv").write_text("<html>not ready</html>", encoding="utf-8")

    odds = load_cached_market_odds(tmp_path)

    assert len(odds) == 1
    assert odds.iloc[0]["market_home_odds"] == 2.5
    assert odds.iloc[0]["closing_away_odds"] == 2.7


def test_enrich_matches_with_market_odds_uses_team_aliases(tmp_path):
    (tmp_path / "E0_2526.csv").write_text(
        "Date,HomeTeam,AwayTeam,AvgH,AvgD,AvgA\n"
        "17/08/2025,Man United,Arsenal,2.5,3.4,2.8\n",
        encoding="utf-8",
    )
    matches = pd.DataFrame(
        [{
            "date": "2025-08-17T16:30:00",
            "home_team": "Manchester United",
            "away_team": "Arsenal",
            "goals_home": 0,
            "goals_away": 1,
        }]
    )

    enriched = enrich_matches_with_market_odds(matches, tmp_path)

    assert enriched.iloc[0]["market_draw_odds"] == 3.4


def test_enrich_matches_with_market_odds_is_idempotent(tmp_path):
    (tmp_path / "E0_2526.csv").write_text(
        "Date,HomeTeam,AwayTeam,AvgH,AvgD,AvgA\n"
        "17/08/2025,Man United,Arsenal,2.5,3.4,2.8\n",
        encoding="utf-8",
    )
    matches = pd.DataFrame(
        [{
            "date": "2025-08-17T16:30:00",
            "home_team": "Manchester United",
            "away_team": "Arsenal",
            "goals_home": 0,
            "goals_away": 1,
        }]
    )

    first = enrich_matches_with_market_odds(matches, tmp_path)
    second = enrich_matches_with_market_odds(first, tmp_path)

    assert second.columns.tolist() == first.columns.tolist()
    pd.testing.assert_frame_equal(second, first)


def test_save_matches_writes_atomically_and_round_trips(tmp_path):
    matches = pd.DataFrame(
        [{
            "date": "2025-08-17T16:30:00",
            "home_team": "Arsenal",
            "away_team": "Chelsea",
            "goals_home": 2,
            "goals_away": 1,
        }]
    )
    destination = tmp_path / "matches.csv"
    save_matches(matches, destination)
    assert destination.is_file()
    assert not list(tmp_path.glob("*.tmp"))
    loaded = load_matches(destination)
    assert loaded.iloc[0]["goals_home"] == 2
