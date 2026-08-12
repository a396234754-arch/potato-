"""ClubElo snapshots for cross-league team strength."""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path
from typing import Iterable

import pandas as pd


ELO_COLUMNS = ("rating_date", "team", "source_team", "country", "level", "elo", "rank")
ELO_HISTORY_COLUMNS = ("team", "source_team", "valid_from", "valid_to", "elo")
TEAM_ALIASES = {
    "Forest": "Nott'm Forest",
}


class EloHistoryError(ValueError):
    pass


def _naive_utc_day(value: pd.Timestamp) -> pd.Timestamp:
    timestamp = pd.Timestamp(value)
    if timestamp.tzinfo is not None:
        timestamp = timestamp.tz_convert("UTC").tz_localize(None)
    return timestamp.normalize()


def normalize_clubelo(raw: pd.DataFrame, rating_date: date) -> pd.DataFrame:
    frame = raw.reset_index()
    required = {"team", "country", "level", "elo", "rank"}
    missing = sorted(required.difference(frame.columns))
    if missing:
        raise ValueError(f"ClubElo output is missing columns: {', '.join(missing)}")
    ratings = frame.loc[:, ["team", "country", "level", "elo", "rank"]].copy()
    ratings = ratings.rename(columns={"team": "source_team"})
    ratings["team"] = ratings["source_team"].replace(TEAM_ALIASES)
    ratings["rating_date"] = pd.Timestamp(rating_date)
    ratings["elo"] = pd.to_numeric(ratings["elo"], errors="coerce")
    ratings["rank"] = pd.to_numeric(ratings["rank"], errors="coerce")
    ratings["level"] = pd.to_numeric(ratings["level"], errors="coerce")
    ratings = ratings.dropna(subset=["team", "elo"])
    return ratings.loc[:, ELO_COLUMNS].sort_values("elo", ascending=False).reset_index(drop=True)


def fetch_clubelo(
    rating_date: date,
    *,
    cache_dir: Path = Path("data/soccerdata/data/ClubElo"),
) -> pd.DataFrame:
    os.environ.setdefault(
        "SOCCERDATA_DIR", str((Path.cwd() / "data" / "soccerdata").resolve())
    )
    import soccerdata as sd

    reader = sd.ClubElo(data_dir=cache_dir)
    return normalize_clubelo(reader.read_by_date(rating_date.isoformat()), rating_date)


def save_clubelo(ratings: pd.DataFrame, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    ratings.to_csv(destination, index=False, date_format="%Y-%m-%d")


def load_clubelo(source: Path) -> pd.DataFrame:
    ratings = pd.read_csv(source, parse_dates=["rating_date"])
    missing = sorted(set(ELO_COLUMNS).difference(ratings.columns))
    if missing:
        raise ValueError(f"ClubElo CSV is missing columns: {', '.join(missing)}")
    return ratings.sort_values("elo", ascending=False).reset_index(drop=True)


def latest_clubelo_snapshot(
    root: Path, *, as_of: pd.Timestamp
) -> tuple[Path, pd.DataFrame]:
    candidates = []
    cutoff = _naive_utc_day(as_of)
    for source in root.glob("????-??-??.csv"):
        try:
            snapshot_date = pd.Timestamp(source.stem)
        except ValueError:
            continue
        if snapshot_date <= cutoff:
            candidates.append((snapshot_date, source))
    if not candidates:
        raise FileNotFoundError("no ClubElo snapshot is available on or before kickoff")
    _, source = max(candidates, key=lambda item: item[0])
    return source, load_clubelo(source)


def snapshot_elo_pair(
    ratings: pd.DataFrame,
    home_team: str,
    away_team: str,
    *,
    as_of: pd.Timestamp,
) -> tuple[float, float]:
    rating_dates = pd.to_datetime(ratings["rating_date"], errors="coerce").dropna()
    if rating_dates.empty or rating_dates.max().normalize() > _naive_utc_day(as_of):
        raise EloHistoryError("ClubElo snapshot is missing or later than kickoff")
    values = []
    for team in (home_team, away_team):
        rows = ratings.loc[ratings["team"] == team]
        if len(rows) != 1:
            raise EloHistoryError(f"ClubElo snapshot does not contain exactly one {team}")
        values.append(float(rows.iloc[0]["elo"]))
    return values[0], values[1]


def normalize_clubelo_history(
    raw: pd.DataFrame, *, team: str, source_team: str
) -> pd.DataFrame:
    frame = raw.reset_index().rename(columns={"from": "valid_from", "to": "valid_to"})
    required = {"valid_from", "valid_to", "elo"}
    missing = sorted(required.difference(frame.columns))
    if missing:
        raise ValueError(f"ClubElo history is missing columns: {', '.join(missing)}")
    history = frame.loc[:, ["valid_from", "valid_to", "elo"]].copy()
    history["valid_from"] = pd.to_datetime(history["valid_from"], errors="coerce")
    history["valid_to"] = pd.to_datetime(history["valid_to"], errors="coerce")
    history["elo"] = pd.to_numeric(history["elo"], errors="coerce")
    history["team"] = team
    history["source_team"] = source_team
    return (
        history.dropna(subset=["valid_from", "elo"])
        .loc[:, ELO_HISTORY_COLUMNS]
        .sort_values("valid_from")
        .reset_index(drop=True)
    )


def fetch_clubelo_history(
    teams: Iterable[str],
    *,
    cache_dir: Path = Path("data/soccerdata/data/ClubElo"),
) -> pd.DataFrame:
    """Download full histories for canonical team names."""
    os.environ.setdefault(
        "SOCCERDATA_DIR", str((Path.cwd() / "data" / "soccerdata").resolve())
    )
    import soccerdata as sd

    source_by_team = {canonical: source for source, canonical in TEAM_ALIASES.items()}
    reader = sd.ClubElo(data_dir=cache_dir)
    histories = []
    for team in sorted(set(teams)):
        source_team = source_by_team.get(team, team)
        raw = reader.read_team_history(source_team, max_age=1)
        histories.append(
            normalize_clubelo_history(raw, team=team, source_team=source_team)
        )
    if not histories:
        raise ValueError("at least one team is required")
    return pd.concat(histories, ignore_index=True).sort_values(
        ["team", "valid_from"]
    ).reset_index(drop=True)


def save_clubelo_history(history: pd.DataFrame, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    history.to_csv(destination, index=False, date_format="%Y-%m-%d")


def load_clubelo_history(source: Path) -> pd.DataFrame:
    history = pd.read_csv(source, parse_dates=["valid_from", "valid_to"])
    missing = sorted(set(ELO_HISTORY_COLUMNS).difference(history.columns))
    if missing:
        raise ValueError(f"ClubElo history CSV is missing columns: {', '.join(missing)}")
    history["elo"] = pd.to_numeric(history["elo"], errors="coerce")
    return history.dropna(subset=["team", "valid_from", "elo"]).sort_values(
        ["team", "valid_from"]
    ).reset_index(drop=True)


def elo_as_of(history: pd.DataFrame, team: str, as_of: pd.Timestamp) -> float:
    """Return the last rating that started before match day (never same-day)."""
    match_day = _naive_utc_day(as_of)
    valid_from = pd.to_datetime(history["valid_from"], errors="coerce", utc=True).dt.tz_localize(None)
    candidates = history.loc[
        (history["team"] == team)
        & (valid_from < match_day)
    ].sort_values("valid_from")
    if candidates.empty:
        raise EloHistoryError(f"no leakage-safe ClubElo rating for {team}")
    row = candidates.iloc[-1]
    prior_day = match_day - pd.DateOffset(days=1)
    valid_to = pd.to_datetime(row.get("valid_to"), errors="coerce", utc=True)
    if pd.notna(valid_to):
        valid_to = valid_to.tz_convert("UTC").tz_localize(None)
    if pd.notna(valid_to) and valid_to < prior_day:
        raise EloHistoryError(f"ClubElo rating is stale for {team}")
    return float(row["elo"])


def elo_pair(
    history: pd.DataFrame, home_team: str, away_team: str, as_of: pd.Timestamp
) -> tuple[float, float]:
    return (
        elo_as_of(history, home_team, as_of),
        elo_as_of(history, away_team, as_of),
    )
