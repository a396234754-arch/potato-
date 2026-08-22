"""Leakage-safe free schedule-load features for Premier League fixtures."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import timedelta

import pandas as pd


@dataclass(frozen=True)
class TeamScheduleLoad:
    team: str
    rest_days: float | None
    matches_last_14d: int
    short_rest_index: float

    def to_dict(self) -> dict[str, str | float | int | None]:
        return asdict(self)


def _naive_utc(value: pd.Timestamp) -> pd.Timestamp:
    timestamp = pd.Timestamp(value)
    if timestamp.tzinfo is not None:
        timestamp = timestamp.tz_convert("UTC").tz_localize(None)
    return timestamp


def team_schedule_load(
    matches: pd.DataFrame, team: str, *, as_of: pd.Timestamp
) -> TeamScheduleLoad:
    cutoff = _naive_utc(as_of)
    dates = pd.to_datetime(matches["date"], errors="coerce")
    if getattr(dates.dt, "tz", None) is not None:
        dates = dates.dt.tz_convert("UTC").dt.tz_localize(None)
    involved = matches.loc[
        ((matches["home_team"] == team) | (matches["away_team"] == team))
        & (dates < cutoff)
    ].copy()
    involved["_date"] = dates.loc[involved.index]
    involved = involved.dropna(subset=["_date"]).sort_values("_date")
    if involved.empty:
        return TeamScheduleLoad(team, None, 0, 0.0)
    rest_days = max(0.0, (cutoff - involved.iloc[-1]["_date"]).total_seconds() / 86400.0)
    matches_last_14d = int((involved["_date"] >= cutoff - timedelta(days=14)).sum())
    short_rest = max(0.0, (5.0 - rest_days) / 5.0)
    congestion = max(0, matches_last_14d - 2) * 0.25
    return TeamScheduleLoad(
        team=team,
        rest_days=rest_days,
        matches_last_14d=matches_last_14d,
        short_rest_index=min(1.5, short_rest + congestion),
    )


def fixture_schedule_context(
    matches: pd.DataFrame, home_team: str, away_team: str, *, as_of: pd.Timestamp
) -> dict[str, object]:
    home = team_schedule_load(matches, home_team, as_of=as_of)
    away = team_schedule_load(matches, away_team, as_of=as_of)
    return {
        "home": home.to_dict(),
        "away": away.to_dict(),
        "home_fatigue_advantage": away.short_rest_index - home.short_rest_index,
        "scope": "Premier League match history only; cup and international load unavailable in free feed",
    }
