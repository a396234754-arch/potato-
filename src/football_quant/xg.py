"""Fetch and normalize free Premier League xG data from Understat."""

from __future__ import annotations

import os
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Iterable

import numpy as np
import pandas as pd


UNDERSTAT_LEAGUE = "ENG-Premier League"
XG_COLUMNS = (
    "date",
    "season",
    "home_team",
    "away_team",
    "goals_home",
    "goals_away",
    "xg_home",
    "xg_away",
)

TEAM_ALIASES = {
    "Manchester City": "Man City",
    "Manchester United": "Man United",
    "Newcastle United": "Newcastle",
    "Nottingham Forest": "Nott'm Forest",
    "Wolverhampton Wanderers": "Wolves",
}


class XgHistoryError(ValueError):
    pass


@dataclass(frozen=True)
class XgExpectation:
    home_lambda: float
    away_lambda: float
    league_home_xg: float
    league_away_xg: float
    home_matches: int
    away_matches: int

    def to_dict(self) -> dict[str, float | int]:
        return asdict(self)


def normalize_understat_schedule(raw: pd.DataFrame) -> pd.DataFrame:
    """Return completed EPL matches with numeric goals and xG."""
    frame = raw.reset_index()
    required = {
        "date",
        "season",
        "home_team",
        "away_team",
        "home_goals",
        "away_goals",
        "home_xg",
        "away_xg",
        "is_result",
    }
    missing = sorted(required.difference(frame.columns))
    if missing:
        raise ValueError(f"Understat output is missing columns: {', '.join(missing)}")

    matches = frame.loc[frame["is_result"].fillna(False)].copy()
    matches["date"] = pd.to_datetime(matches["date"], errors="coerce")
    for column in ("home_goals", "away_goals", "home_xg", "away_xg"):
        matches[column] = pd.to_numeric(matches[column], errors="coerce")
    matches = matches.dropna(
        subset=[
            "date",
            "home_team",
            "away_team",
            "home_goals",
            "away_goals",
            "home_xg",
            "away_xg",
        ]
    )
    matches = matches.rename(
        columns={
            "home_goals": "goals_home",
            "away_goals": "goals_away",
            "home_xg": "xg_home",
            "away_xg": "xg_away",
        }
    )
    matches["home_team"] = matches["home_team"].replace(TEAM_ALIASES)
    matches["away_team"] = matches["away_team"].replace(TEAM_ALIASES)
    matches[["goals_home", "goals_away"]] = matches[
        ["goals_home", "goals_away"]
    ].astype(int)
    matches[["xg_home", "xg_away"]] = matches[["xg_home", "xg_away"]].astype(
        float
    )
    output_columns = (("league",) + XG_COLUMNS) if "league" in matches.columns else XG_COLUMNS
    return (
        matches.loc[:, output_columns]
        .sort_values("date")
        .drop_duplicates(subset=["date", "home_team", "away_team"], keep="last")
        .reset_index(drop=True)
    )


def fetch_epl_xg(
    seasons: Iterable[int | str],
    *,
    cache_dir: Path = Path("data/soccerdata/data/Understat"),
) -> pd.DataFrame:
    """Download completed EPL schedules with xG through soccerdata."""
    os.environ.setdefault(
        "SOCCERDATA_DIR", str((Path.cwd() / "data" / "soccerdata").resolve())
    )
    import soccerdata as sd

    reader = sd.Understat(
        leagues=UNDERSTAT_LEAGUE,
        seasons=list(seasons),
        data_dir=cache_dir,
    )
    return normalize_understat_schedule(
        reader.read_schedule(include_matches_without_data=False)
    )


def save_xg(matches: pd.DataFrame, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    matches.to_csv(destination, index=False, date_format="%Y-%m-%dT%H:%M:%S")


def load_xg(source: Path) -> pd.DataFrame:
    matches = pd.read_csv(source, parse_dates=["date"])
    missing = sorted(set(XG_COLUMNS).difference(matches.columns))
    if missing:
        raise ValueError(f"xG CSV is missing columns: {', '.join(missing)}")
    return matches.sort_values("date").reset_index(drop=True)


def _recent_weighted_average(
    frame: pd.DataFrame,
    column: str,
    *,
    lookback: int,
    decay: float,
) -> float:
    recent = frame.sort_values("date", ascending=False).head(lookback)
    values = recent[column].astype(float).to_numpy()
    weights = np.power(decay, np.arange(len(values), dtype=float))
    return float(np.average(values, weights=weights))


def expected_goals_from_xg(
    matches: pd.DataFrame,
    home_team: str,
    away_team: str,
    *,
    as_of: datetime | pd.Timestamp,
    lookback: int = 10,
    min_matches: int = 5,
    decay: float = 0.9,
) -> XgExpectation:
    """Estimate fixture lambdas from earlier venue-specific xG only."""
    if lookback < 1 or min_matches < 1 or min_matches > lookback:
        raise ValueError("require 1 <= min_matches <= lookback")
    if not 0 < decay <= 1:
        raise ValueError("decay must be in (0, 1]")
    cutoff = pd.Timestamp(as_of)
    if cutoff.tzinfo is not None:
        cutoff = cutoff.tz_convert("UTC").tz_localize(None)
    match_dates = pd.to_datetime(matches["date"], errors="coerce")
    if match_dates.dt.tz is not None:
        match_dates = match_dates.dt.tz_convert("UTC").dt.tz_localize(None)
    history = matches.loc[match_dates < cutoff].copy()
    if history.empty:
        raise XgHistoryError("no xG history before prediction date")
    home_history = history.loc[history["home_team"] == home_team]
    away_history = history.loc[history["away_team"] == away_team]
    if len(home_history) < min_matches or len(away_history) < min_matches:
        raise XgHistoryError("insufficient venue-specific xG history")

    league_home = float(history["xg_home"].mean())
    league_away = float(history["xg_away"].mean())
    if league_home <= 0 or league_away <= 0:
        raise XgHistoryError("league xG averages must be positive")

    home_attack = _recent_weighted_average(
        home_history, "xg_home", lookback=lookback, decay=decay
    ) / league_home
    home_defense = _recent_weighted_average(
        home_history, "xg_away", lookback=lookback, decay=decay
    ) / league_away
    away_attack = _recent_weighted_average(
        away_history, "xg_away", lookback=lookback, decay=decay
    ) / league_away
    away_defense = _recent_weighted_average(
        away_history, "xg_home", lookback=lookback, decay=decay
    ) / league_home
    home_lambda = float(np.clip(league_home * home_attack * away_defense, 0.2, 4.0))
    away_lambda = float(np.clip(league_away * away_attack * home_defense, 0.2, 4.0))
    return XgExpectation(
        home_lambda=home_lambda,
        away_lambda=away_lambda,
        league_home_xg=league_home,
        league_away_xg=league_away,
        home_matches=min(len(home_history), lookback),
        away_matches=min(len(away_history), lookback),
    )
