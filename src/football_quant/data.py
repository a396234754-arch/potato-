"""Download and normalize football-data.co.uk results through soccerdata."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Iterable

import pandas as pd

os.environ.setdefault("SOCCERDATA_DIR", str((Path.cwd() / "data" / "soccerdata").resolve()))

import soccerdata as sd

from .team_names import resolve_team_name, team_key


LEAGUE = "ENG-Premier League"
REQUIRED_COLUMNS = ("date", "home_team", "away_team", "FTHG", "FTAG")
MARKET_COLUMNS = {
    "AvgH": "market_home_odds",
    "AvgD": "market_draw_odds",
    "AvgA": "market_away_odds",
    "AvgCH": "closing_home_odds",
    "AvgCD": "closing_draw_odds",
    "AvgCA": "closing_away_odds",
}


def load_cached_market_odds(cache_dir: Path) -> pd.DataFrame:
    """Load free football-data.co.uk average odds without making network calls."""
    rows = []
    for source in sorted(cache_dir.glob("E0_*.csv")):
        try:
            if source.read_bytes()[:1] == b"<":
                continue
            raw = pd.read_csv(source)
        except (OSError, pd.errors.ParserError, UnicodeDecodeError):
            continue
        required = {"Date", "HomeTeam", "AwayTeam", "AvgH", "AvgD", "AvgA"}
        if not required.issubset(raw.columns):
            continue
        available = [column for column in MARKET_COLUMNS if column in raw.columns]
        frame = raw.loc[:, ["Date", "HomeTeam", "AwayTeam", *available]].copy()
        frame["_date"] = pd.to_datetime(
            frame.pop("Date"), dayfirst=True, errors="coerce"
        ).dt.date
        frame["_home"] = frame.pop("HomeTeam").map(team_key)
        frame["_away"] = frame.pop("AwayTeam").map(team_key)
        frame = frame.rename(columns=MARKET_COLUMNS)
        for column in MARKET_COLUMNS.values():
            if column in frame:
                frame[column] = pd.to_numeric(frame[column], errors="coerce")
        rows.append(frame)
    if not rows:
        return pd.DataFrame(columns=["_date", "_home", "_away", *MARKET_COLUMNS.values()])
    return (
        pd.concat(rows, ignore_index=True)
        .dropna(subset=["_date", "_home", "_away"])
        .drop_duplicates(subset=["_date", "_home", "_away"], keep="last")
    )


def enrich_matches_with_market_odds(
    matches: pd.DataFrame, cache_dir: Path
) -> pd.DataFrame:
    """Attach free historical average and closing odds to normalized matches."""
    market = load_cached_market_odds(cache_dir)
    if market.empty:
        return matches.copy()
    enriched = matches.copy()
    existing_market_columns = [
        column for column in MARKET_COLUMNS.values() if column in enriched.columns
    ]
    enriched = enriched.rename(
        columns={column: f"{column}__existing" for column in existing_market_columns}
    )
    enriched["_date"] = pd.to_datetime(enriched["date"], errors="coerce").dt.date
    enriched["_home"] = enriched["home_team"].map(team_key)
    enriched["_away"] = enriched["away_team"].map(team_key)
    enriched = enriched.merge(
        market, on=["_date", "_home", "_away"], how="left", validate="one_to_one"
    )
    for column in existing_market_columns:
        existing = enriched.pop(f"{column}__existing")
        if column in enriched:
            enriched[column] = enriched[column].combine_first(existing)
        else:
            enriched[column] = existing
    return enriched.drop(columns=["_date", "_home", "_away"])


def merge_completed_fixture_results(
    matches: pd.DataFrame, fixtures: Iterable[dict[str, object]]
) -> pd.DataFrame:
    """Merge only finished, scored football-data.org fixtures into match history."""
    candidates = set(matches["home_team"].astype(str)) | set(matches["away_team"].astype(str))
    rows: list[dict[str, object]] = []
    for fixture in fixtures:
        if fixture.get("status") != "FINISHED":
            continue
        home = fixture.get("homeTeam") or {}
        away = fixture.get("awayTeam") or {}
        score = fixture.get("score") or {}
        full_time = score.get("fullTime") if isinstance(score, dict) else None
        if not isinstance(home, dict) or not isinstance(away, dict) or not isinstance(full_time, dict):
            continue
        try:
            date = pd.Timestamp(fixture["utcDate"])
            goals_home = int(full_time["home"])
            goals_away = int(full_time["away"])
        except (KeyError, TypeError, ValueError):
            continue
        if date.tzinfo is None:
            continue
        provider_home = str(home.get("name") or "")
        provider_away = str(away.get("name") or "")
        if not provider_home or not provider_away or goals_home < 0 or goals_away < 0:
            continue
        rows.append(
            {
                "date": date.tz_convert("UTC"),
                "home_team": resolve_team_name(provider_home, candidates),
                "away_team": resolve_team_name(provider_away, candidates),
                "goals_home": goals_home,
                "goals_away": goals_away,
            }
        )
    if not rows:
        return matches.copy()
    combined = pd.concat([matches, pd.DataFrame(rows)], ignore_index=True, sort=False)
    combined["date"] = pd.to_datetime(combined["date"], errors="coerce", utc=True)
    combined["_date"] = combined["date"].dt.date
    combined["_home"] = combined["home_team"].map(team_key)
    combined["_away"] = combined["away_team"].map(team_key)
    combined = (
        combined.sort_values("date")
        .drop_duplicates(subset=["_date", "_home", "_away"], keep="last")
        .drop(columns=["_date", "_home", "_away"])
        .reset_index(drop=True)
    )
    return combined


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
    matches = matches.sort_values("date").drop_duplicates(
        subset=["date", "home_team", "away_team"], keep="last"
    ).reset_index(drop=True)
    return enrich_matches_with_market_odds(matches, cache_dir)


def save_matches(matches: pd.DataFrame, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(destination.suffix + ".tmp")
    matches.to_csv(temporary, index=False, date_format="%Y-%m-%dT%H:%M:%S")
    temporary.replace(destination)


def load_matches(source: Path) -> pd.DataFrame:
    matches = pd.read_csv(source, parse_dates=["date"])
    expected = {"date", "home_team", "away_team", "goals_home", "goals_away"}
    missing = sorted(expected.difference(matches.columns))
    if missing:
        raise ValueError(f"match CSV is missing columns: {', '.join(missing)}")
    return matches.sort_values("date").reset_index(drop=True)
