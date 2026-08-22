"""Dixon-Coles model training, prediction and leakage-safe backtesting."""

from __future__ import annotations

import os
from math import exp
from dataclasses import asdict, dataclass
from pathlib import Path

import pandas as pd

os.environ.setdefault("MPLCONFIGDIR", str((Path.cwd() / "data" / "matplotlib-cache").resolve()))

import penaltyblog as pb

from .probabilities import actual_label, brier_score, fair_odds, log_loss, normalize_1x2
from .elo import EloHistoryError, elo_pair
from .xg import XgHistoryError, expected_goals_from_xg
from .context import fixture_schedule_context
from .market import devig_1x2


@dataclass(frozen=True)
class Prediction:
    home_team: str
    away_team: str
    home: float
    draw: float
    away: float
    fair_home: float
    fair_draw: float
    fair_away: float
    expected_home_goals: float | None = None
    expected_away_goals: float | None = None
    dc_home_goals: float | None = None
    dc_away_goals: float | None = None
    xg_home_goals: float | None = None
    xg_away_goals: float | None = None
    xg_used: bool = False
    home_elo: float | None = None
    away_elo: float | None = None
    elo_difference: float | None = None
    elo_used: bool = False

    def to_dict(self) -> dict[str, str | float]:
        return asdict(self)


def fit_model(matches: pd.DataFrame, xi: float = 0.001):
    if matches.empty:
        raise ValueError("cannot fit a model without completed matches")
    weights = pb.models.dixon_coles_weights(matches["date"], xi=xi)

    def build_model():
        return pb.models.DixonColesGoalModel(
            goals_home=matches["goals_home"].to_numpy(),
            goals_away=matches["goals_away"].to_numpy(),
            teams_home=matches["home_team"].to_numpy(),
            teams_away=matches["away_team"].to_numpy(),
            weights=weights,
        )

    model = build_model()
    try:
        model.fit(
            use_gradient=True,
            minimizer_options={"maxiter": 3000, "ftol": 1e-9},
        )
    except ValueError as error:
        if "Optimization failed" not in str(error):
            raise
        model = build_model()
        model.fit(
            use_gradient=False,
            minimizer_options={"maxiter": 10000, "ftol": 1e-8},
        )
    return model


def predict_1x2(model, home_team: str, away_team: str) -> Prediction:
    grid = model.predict(home_team, away_team)
    probabilities = normalize_1x2(grid.home_draw_away)
    odds = fair_odds(probabilities)
    return Prediction(
        home_team=home_team,
        away_team=away_team,
        home=probabilities[0],
        draw=probabilities[1],
        away=probabilities[2],
        fair_home=odds[0],
        fair_draw=odds[1],
        fair_away=odds[2],
        expected_home_goals=float(grid.home_goal_expectation),
        expected_away_goals=float(grid.away_goal_expectation),
        dc_home_goals=float(grid.home_goal_expectation),
        dc_away_goals=float(grid.away_goal_expectation),
    )


def predict_hybrid_1x2(
    model,
    xg_matches: pd.DataFrame | None,
    home_team: str,
    away_team: str,
    *,
    as_of: pd.Timestamp,
    xg_alpha: float = 1.0,
    elo_history: pd.DataFrame | None = None,
    elo_weight: float = 0.0,
) -> Prediction:
    """Blend Dixon-Coles with leakage-safe xG and optional ClubElo."""
    if not 0 <= xg_alpha <= 1:
        raise ValueError("xg_alpha must be between 0 and 1")
    if not 0 <= elo_weight <= 5:
        raise ValueError("elo_weight must be between 0 and 5")
    dc_grid = model.predict(home_team, away_team)
    dc_home = float(dc_grid.home_goal_expectation)
    dc_away = float(dc_grid.away_goal_expectation)
    home_lambda = dc_home
    away_lambda = dc_away
    xg = None
    if xg_matches is not None:
        try:
            xg = expected_goals_from_xg(
                xg_matches, home_team, away_team, as_of=as_of
            )
        except XgHistoryError:
            pass
        else:
            home_lambda = (1 - xg_alpha) * dc_home + xg_alpha * xg.home_lambda
            away_lambda = (1 - xg_alpha) * dc_away + xg_alpha * xg.away_lambda

    if xg is None:
        probabilities = normalize_1x2(dc_grid.home_draw_away)
    else:
        rho = float(model.params.get("rho", 0.0))
        grid = pb.models.create_dixon_coles_grid(home_lambda, away_lambda, rho=rho)
        probabilities = normalize_1x2(grid.home_draw_away)

    home_elo = None
    away_elo = None
    elo_used = False
    if elo_history is not None and elo_weight > 0:
        try:
            home_elo, away_elo = elo_pair(
                elo_history, home_team, away_team, as_of
            )
        except EloHistoryError:
            pass
        else:
            factor = exp(elo_weight * (home_elo - away_elo) / 400.0)
            probabilities = normalize_1x2(
                (probabilities[0] * factor, probabilities[1], probabilities[2] / factor)
            )
            elo_used = True
    odds = fair_odds(probabilities)
    return Prediction(
        home_team=home_team,
        away_team=away_team,
        home=probabilities[0],
        draw=probabilities[1],
        away=probabilities[2],
        fair_home=odds[0],
        fair_draw=odds[1],
        fair_away=odds[2],
        expected_home_goals=home_lambda,
        expected_away_goals=away_lambda,
        dc_home_goals=dc_home,
        dc_away_goals=dc_away,
        xg_home_goals=None if xg is None else xg.home_lambda,
        xg_away_goals=None if xg is None else xg.away_lambda,
        xg_used=xg is not None,
        home_elo=home_elo,
        away_elo=away_elo,
        elo_difference=None if home_elo is None else home_elo - away_elo,
        elo_used=elo_used,
    )


def save_model(model, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    model.save(destination)


def rolling_backtest(
    matches: pd.DataFrame,
    test_start: pd.Timestamp,
    test_end: pd.Timestamp | None = None,
    xi: float = 0.001,
    refit_every: int = 10,
    xg_matches: pd.DataFrame | None = None,
    xg_alpha: float = 1.0,
    elo_history: pd.DataFrame | None = None,
    elo_weight: float = 0.0,
) -> tuple[pd.DataFrame, dict[str, float | int]]:
    """Expanding-window backtest; every prediction uses only earlier matches."""
    ordered = matches.sort_values("date").reset_index(drop=True)
    test = ordered.loc[ordered["date"] >= test_start]
    if test_end is not None:
        test = test.loc[test["date"] <= test_end]
    rows: list[dict[str, object]] = []
    model = None
    known_teams: set[str] = set()

    for position, fixture in enumerate(test.itertuples(index=False)):
        history = ordered.loc[ordered["date"] < fixture.date]
        current_teams = set(history["home_team"]) | set(history["away_team"])
        must_refit = model is None or position % refit_every == 0 or current_teams != known_teams
        if must_refit:
            model = fit_model(history, xi=xi)
            known_teams = current_teams
        if fixture.home_team not in known_teams or fixture.away_team not in known_teams:
            continue

        prediction = (
            predict_1x2(model, fixture.home_team, fixture.away_team)
            if xg_matches is None and (elo_history is None or elo_weight == 0)
            else predict_hybrid_1x2(
                model,
                xg_matches,
                fixture.home_team,
                fixture.away_team,
                as_of=fixture.date,
                xg_alpha=xg_alpha,
                elo_history=elo_history,
                elo_weight=elo_weight,
            )
        )
        probabilities = (prediction.home, prediction.draw, prediction.away)
        actual = actual_label(fixture.goals_home, fixture.goals_away)
        schedule = fixture_schedule_context(
            ordered,
            fixture.home_team,
            fixture.away_team,
            as_of=fixture.date,
        )
        row = {
                "date": fixture.date,
                "home_team": fixture.home_team,
                "away_team": fixture.away_team,
                "actual": actual,
                "p_home": prediction.home,
                "p_draw": prediction.draw,
                "p_away": prediction.away,
                "expected_home_goals": prediction.expected_home_goals,
                "expected_away_goals": prediction.expected_away_goals,
                "xg_used": prediction.xg_used,
                "elo_used": prediction.elo_used,
                "home_elo": prediction.home_elo,
                "away_elo": prediction.away_elo,
                "elo_difference": prediction.elo_difference,
                "predicted": ("home", "draw", "away")[probabilities.index(max(probabilities))],
                "log_loss": log_loss(actual, probabilities),
                "brier": brier_score(actual, probabilities),
                "home_fatigue_advantage": schedule["home_fatigue_advantage"],
                "home_rest_days": schedule["home"]["rest_days"],
                "away_rest_days": schedule["away"]["rest_days"],
                "home_matches_last_14d": schedule["home"]["matches_last_14d"],
                "away_matches_last_14d": schedule["away"]["matches_last_14d"],
            }
        market_odds = tuple(
            getattr(fixture, column, None)
            for column in ("market_home_odds", "market_draw_odds", "market_away_odds")
        )
        try:
            market_probabilities = devig_1x2(market_odds)
        except (TypeError, ValueError):
            pass
        else:
            row.update(
                {
                    "market_home_odds": market_odds[0],
                    "market_draw_odds": market_odds[1],
                    "market_away_odds": market_odds[2],
                    "market_p_home": market_probabilities[0],
                    "market_p_draw": market_probabilities[1],
                    "market_p_away": market_probabilities[2],
                    "market_log_loss": log_loss(actual, market_probabilities),
                    "market_brier": brier_score(actual, market_probabilities),
                }
            )
        rows.append(row)

    results = pd.DataFrame(rows)
    if results.empty:
        raise ValueError("backtest produced no predictions; use an earlier test start date")
    summary: dict[str, float | int] = {
        "matches": len(results),
        "accuracy": float((results["actual"] == results["predicted"]).mean()),
        "log_loss": float(results["log_loss"].mean()),
        "brier": float(results["brier"].mean()),
        "xg_used_matches": int(results["xg_used"].sum()),
        "elo_used_matches": int(results["elo_used"].sum()),
    }
    return results, summary
