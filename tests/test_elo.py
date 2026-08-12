from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from football_quant.elo import (
    elo_pair,
    latest_clubelo_snapshot,
    normalize_clubelo,
    normalize_clubelo_history,
)


def test_normalize_clubelo_keeps_source_and_project_names():
    raw = pd.DataFrame(
        [
            {"team": "Forest", "country": "ENG", "level": 1, "elo": "1750", "rank": "30"},
            {"team": "Arsenal", "country": "ENG", "level": 1, "elo": "2050", "rank": "1"},
        ]
    ).set_index("team")
    ratings = normalize_clubelo(raw, date(2026, 8, 10))
    forest = ratings.loc[ratings["source_team"] == "Forest"].iloc[0]
    assert forest["team"] == "Nott'm Forest"
    assert forest["elo"] == pytest.approx(1750)
    assert ratings.iloc[0]["team"] == "Arsenal"


def test_normalize_clubelo_rejects_missing_columns():
    with pytest.raises(ValueError, match="missing columns"):
        normalize_clubelo(pd.DataFrame({"team": []}), date(2026, 8, 10))


def test_history_lookup_excludes_ratings_starting_on_match_day():
    raw = pd.DataFrame(
        [
            {"from": "2026-01-01", "to": "2026-01-10", "elo": 1500},
            {"from": "2026-01-10", "to": "2026-01-20", "elo": 1600},
        ]
    ).set_index("from")
    home = normalize_clubelo_history(raw, team="Home", source_team="Home")
    away = home.assign(team="Away", elo=1400)
    history = pd.concat([home, away], ignore_index=True)

    home_elo, away_elo = elo_pair(history, "Home", "Away", pd.Timestamp("2026-01-10"))

    assert home_elo == 1500
    assert away_elo == 1400


def test_history_lookup_accepts_timezone_aware_kickoff():
    raw = pd.DataFrame(
        [{"from": "2026-01-01", "to": "2026-01-20", "elo": 1500}]
    ).set_index("from")
    home = normalize_clubelo_history(raw, team="Home", source_team="Home")
    away = home.assign(team="Away", elo=1400)
    history = pd.concat([home, away], ignore_index=True)

    ratings = elo_pair(
        history, "Home", "Away", pd.Timestamp("2026-01-10T20:00:00+08:00")
    )
    assert ratings == (1500, 1400)


def test_latest_snapshot_never_selects_after_kickoff(tmp_path):
    for day in ("2026-08-09", "2026-08-11"):
        pd.DataFrame(
            [{"rating_date": day, "team": "A", "source_team": "A", "country": "X", "level": 1, "elo": 1500, "rank": 1}]
        ).to_csv(tmp_path / f"{day}.csv", index=False)
    source, _ = latest_clubelo_snapshot(
        tmp_path, as_of=pd.Timestamp("2026-08-10T12:00:00+08:00")
    )
    assert source.name == "2026-08-09.csv"
