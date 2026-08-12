"""Download and normalize football-data.co.uk results through soccerdata."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Iterable

import pandas as pd

os.environ.setdefault("SOCCERDATA_DIR", str((Path.cwd() / "data" / "soccerdata").resolve()))

import soccerdata as sd


LEAGUE = "ENG-Premier League"
REQUIRED_COLUMNS = ("date", "home_team", "away_team", "FTHG", "FTAG")


def fetch_matches(seasons: Iterable[int | str], cache_dir: Path) -> pd.DataFrame:
    """Fetch Premier League matches and return completed fixtures only."""
    reader = sd.MatchHistory(
        leagues=LEAGUE,
        seasons=list(seasons),
        data_dir=cache_dir,
    )
    raw = reader.read_games().reset_index()
    missing = [column for column in REQUIRED_COLUMNS if column not in raw.columns]
    if missing:
        raise ValueError(f"soccerdata output is missing columns: {', '.join(missing)}")

    matches = raw.loc[:, REQUIRED_COLUMNS].rename(
        columns={"FTHG": "goals_home", "FTAG": "goals_away"}
    )
    matches["date"] = pd.to_datetime(matches["date"], errors="coerce")
    matches["goals_home"] = pd.to_numeric(matches["goals_home"], errors="coerce")
    matches["goals_away"] = pd.to_numeric(matches["goals_away"], errors="coerce")
    matches = matches.dropna(subset=list(matches.columns)).copy()
    matches[["goals_home", "goals_away"]] = matches[
        ["goals_home", "goals_away"]
    ].astype(int)
    return matches.sort_values("date").drop_duplicates(
        subset=["date", "home_team", "away_team"], keep="last"
    ).reset_index(drop=True)


def save_matches(matches: pd.DataFrame, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    matches.to_csv(destination, index=False, date_format="%Y-%m-%dT%H:%M:%S")


def load_matches(source: Path) -> pd.DataFrame:
    matches = pd.read_csv(source, parse_dates=["date"])
    expected = {"date", "home_team", "away_team", "goals_home", "goals_away"}
    missing = sorted(expected.difference(matches.columns))
    if missing:
        raise ValueError(f"match CSV is missing columns: {', '.join(missing)}")
    return matches.sort_values("date").reset_index(drop=True)
