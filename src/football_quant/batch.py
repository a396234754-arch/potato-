"""Turn one validated odds snapshot into executable Premier League predictions."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from .elo import load_clubelo, load_clubelo_history
from .elo_fallback import predict_with_elo_fallback
from .market import compare_market
from .model import fit_model, predict_hybrid_1x2
from .prematch import load_fpl_context
from .team_names import resolve_team_name, trained_teams
from .xg import load_xg


class BatchPredictionError(ValueError):
    pass


def predict_odds_snapshot(
    odds_source: Path,
    matches: pd.DataFrame,
    xg_source: Path,
    elo_history_source: Path,
    elo_snapshot_source: Path,
    *,
    fpl_source: Path | None = None,
    bankroll: float = 0,
    xg_alpha: float = 1.0,
    elo_weight: float = 0.1,
) -> dict[str, Any]:
    try:
        snapshot = json.loads(odds_source.read_text(encoding="utf-8"))
        summaries = snapshot["leagues"]["epl"]["eligible_summaries"]
    except (OSError, json.JSONDecodeError, KeyError, TypeError) as error:
        raise BatchPredictionError("invalid Premier League odds snapshot") from error
    if not isinstance(summaries, list):
        raise BatchPredictionError("eligible odds summaries must be a list")

    model = fit_model(matches)
    all_teams = set(matches["home_team"]) | set(matches["away_team"])
    model_teams = trained_teams(matches)
    xg_matches = load_xg(xg_source)
    elo_history = load_clubelo_history(elo_history_source)
    elo_snapshot = load_clubelo(elo_snapshot_source)
    predictions = []
    for summary in summaries:
        kickoff = pd.Timestamp(summary.get("commence_time"))
        if kickoff.tzinfo is None:
            raise BatchPredictionError("odds fixture kickoff must include a timezone")
        provider_home = str(summary.get("home_team") or "")
        provider_away = str(summary.get("away_team") or "")
        home_team = resolve_team_name(provider_home, all_teams)
        away_team = resolve_team_name(provider_away, all_teams)
        unknown = [team for team in (home_team, away_team) if team not in model_teams]
        if unknown:
            output = predict_with_elo_fallback(
                matches,
                elo_history,
                elo_snapshot,
                home_team,
                away_team,
                kickoff=kickoff,
            )
            probabilities = tuple(float(output[label]) for label in ("home", "draw", "away"))
        else:
            prediction = predict_hybrid_1x2(
                model,
                xg_matches,
                home_team,
                away_team,
                as_of=kickoff,
                xg_alpha=xg_alpha,
                elo_history=elo_history,
                elo_weight=elo_weight,
            )
            output = prediction.to_dict()
            output["model_kind"] = "dixon-coles-hybrid"
            probabilities = (prediction.home, prediction.draw, prediction.away)

        try:
            odds = tuple(float(summary["best_available_odds"][label]) for label in ("home", "draw", "away"))
            market_probabilities = tuple(
                float(summary["consensus_probabilities"][label])
                for label in ("home", "draw", "away")
            )
        except (KeyError, TypeError, ValueError) as error:
            raise BatchPredictionError("eligible odds summary is incomplete") from error
        output["market"] = compare_market(
            probabilities,
            odds,
            market_probabilities=market_probabilities,
            bankroll=bankroll,
        ).to_dict()
        output["market_snapshot"] = {
            "event_id": summary.get("event_id"),
            "provider_home_team": provider_home,
            "provider_away_team": provider_away,
            "commence_time": summary.get("commence_time"),
            "timing_error_seconds": summary.get("timing_error_seconds"),
            "bookmaker_count": summary.get("bookmaker_count"),
        }
        if fpl_source is not None:
            output["prematch_context"] = {
                "availability": load_fpl_context(
                    fpl_source,
                    home_team,
                    away_team,
                    kickoff=kickoff.to_pydatetime(),
                ),
                "probability_adjustment_applied": False,
                "reason": "context is reported separately until a player-impact model is validated",
            }
        predictions.append(output)
    return {
        "schema_version": 1,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "league": "epl",
        "horizon": snapshot.get("horizon"),
        "odds_snapshot": str(odds_source),
        "elo_snapshot": str(elo_snapshot_source),
        "fpl_snapshot": None if fpl_source is None else str(fpl_source),
        "prediction_count": len(predictions),
        "predictions": predictions,
    }


def save_batch_predictions(payload: dict[str, Any], root: Path) -> Path:
    generated = datetime.fromisoformat(str(payload["generated_at_utc"]))
    timestamp = generated.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    destination = root / str(payload["horizon"]) / f"{timestamp}.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(destination)
    return destination
