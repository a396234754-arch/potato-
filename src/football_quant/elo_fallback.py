"""Leakage-safe Elo-only fallback for promoted Premier League teams."""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd
from scipy.optimize import minimize

from .elo import EloHistoryError
from .probabilities import fair_odds, normalize_1x2
from .team_names import resolve_team_name


@dataclass(frozen=True)
class EloFallbackParameters:
    home_intercept: float
    draw_intercept: float
    elo_coefficient: float


def _probabilities(difference: float, parameters: EloFallbackParameters) -> tuple[float, float, float]:
    scaled = difference / 400.0
    scores = np.array(
        [
            parameters.home_intercept + parameters.elo_coefficient * scaled,
            parameters.draw_intercept,
            -parameters.elo_coefficient * scaled,
        ],
        dtype=float,
    )
    scores -= scores.max()
    return normalize_1x2(np.exp(scores))


def fit_elo_fallback(
    matches: pd.DataFrame, elo_history: pd.DataFrame
) -> tuple[EloFallbackParameters, int]:
    indexed_history = {}
    for team, group in elo_history.groupby("team"):
        ordered = group.copy()
        ordered["valid_from"] = pd.to_datetime(
            ordered["valid_from"], errors="coerce", utc=True
        ).dt.tz_localize(None)
        ordered["valid_to"] = pd.to_datetime(
            ordered["valid_to"], errors="coerce", utc=True
        ).dt.tz_localize(None)
        ordered = ordered.dropna(subset=["valid_from", "elo"]).sort_values("valid_from")
        indexed_history[str(team)] = (
            ordered["valid_from"].to_numpy(dtype="datetime64[ns]"),
            ordered["valid_to"].to_numpy(dtype="datetime64[ns]"),
            ordered["elo"].to_numpy(dtype=float),
        )

    def rating(team: str, match_date: pd.Timestamp) -> float:
        try:
            valid_from, valid_to, values = indexed_history[team]
        except KeyError as error:
            raise EloHistoryError(f"no ClubElo history for {team}") from error
        cutoff = pd.Timestamp(match_date)
        if cutoff.tzinfo is not None:
            cutoff = cutoff.tz_convert("UTC").tz_localize(None)
        cutoff = cutoff.normalize()
        position = int(np.searchsorted(valid_from, cutoff.to_datetime64(), side="left") - 1)
        if position < 0:
            raise EloHistoryError(f"no leakage-safe ClubElo rating for {team}")
        end = valid_to[position]
        prior_day = (cutoff - pd.Timedelta(1, unit="D")).to_datetime64()
        if not np.isnat(end) and end < prior_day:
            raise EloHistoryError(f"ClubElo rating is stale for {team}")
        return float(values[position])

    rows: list[tuple[float, int]] = []
    for fixture in matches.sort_values("date").itertuples(index=False):
        try:
            home_elo = rating(fixture.home_team, fixture.date)
            away_elo = rating(fixture.away_team, fixture.date)
        except EloHistoryError:
            continue
        outcome = 0 if fixture.goals_home > fixture.goals_away else 2
        if fixture.goals_home == fixture.goals_away:
            outcome = 1
        rows.append((home_elo - away_elo, outcome))
    if len(rows) < 100:
        raise ValueError("at least 100 Elo-covered matches are required for new-team fallback")

    def objective(values: np.ndarray) -> float:
        params = EloFallbackParameters(*map(float, values))
        losses = [-np.log(max(_probabilities(diff, params)[outcome], 1e-15)) for diff, outcome in rows]
        return float(np.mean(losses))

    fitted = minimize(
        objective,
        x0=np.array([0.35, -0.55, 1.0]),
        method="L-BFGS-B",
        bounds=[(-3, 3), (-3, 3), (0, 6)],
    )
    if not fitted.success:
        raise RuntimeError("Elo fallback optimization failed")
    return EloFallbackParameters(*map(float, fitted.x)), len(rows)


def _snapshot_rating(
    ratings: pd.DataFrame, team: str, *, kickoff: pd.Timestamp
) -> tuple[str, float]:
    rating_dates = pd.to_datetime(ratings["rating_date"], errors="coerce", utc=True)
    cutoff = pd.Timestamp(kickoff)
    cutoff = cutoff.tz_localize("UTC") if cutoff.tzinfo is None else cutoff.tz_convert("UTC")
    if rating_dates.dropna().empty or rating_dates.max() > cutoff:
        raise EloHistoryError("Elo snapshot is missing or later than kickoff")
    available = set(ratings["team"].dropna().astype(str))
    resolved = resolve_team_name(team, available)
    rows = ratings.loc[ratings["team"].astype(str) == resolved]
    if len(rows) != 1:
        raise EloHistoryError(f"Elo snapshot does not contain exactly one {team}")
    return resolved, float(rows.iloc[0]["elo"])


def predict_with_elo_fallback(
    matches: pd.DataFrame,
    elo_history: pd.DataFrame,
    ratings: pd.DataFrame,
    home_team: str,
    away_team: str,
    *,
    kickoff: pd.Timestamp,
) -> dict[str, object]:
    parameters, training_matches = fit_elo_fallback(matches, elo_history)
    resolved_home, home_elo = _snapshot_rating(ratings, home_team, kickoff=kickoff)
    resolved_away, away_elo = _snapshot_rating(ratings, away_team, kickoff=kickoff)
    probabilities = _probabilities(home_elo - away_elo, parameters)
    odds = fair_odds(probabilities)
    return {
        "home_team": resolved_home,
        "away_team": resolved_away,
        "home": probabilities[0],
        "draw": probabilities[1],
        "away": probabilities[2],
        "fair_home": odds[0],
        "fair_draw": odds[1],
        "fair_away": odds[2],
        "home_elo": home_elo,
        "away_elo": away_elo,
        "elo_difference": home_elo - away_elo,
        "model_kind": "elo-only-new-team-fallback",
        "training_matches": training_matches,
        "parameters": asdict(parameters),
        "xg_used": False,
        "elo_used": True,
    }
