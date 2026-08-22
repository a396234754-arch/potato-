"""Turn one validated odds snapshot into executable Premier League predictions."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from importlib.metadata import PackageNotFoundError, version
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
from .calibration import (
    apply_context_tilt,
    blend_probabilities,
    load_calibration_config,
)
from .context import fixture_schedule_context
from .provenance import canonical_hash, materialize_audit_objects, source_record


class BatchPredictionError(ValueError):
    pass


def _latest_before(frame: pd.DataFrame, column: str, cutoff: pd.Timestamp) -> pd.Timestamp:
    if column not in frame.columns:
        return pd.NaT
    values = pd.to_datetime(frame[column], errors="coerce", utc=True)
    return values.loc[values < cutoff].max()


def predict_odds_snapshot(
    odds_source: Path,
    matches: pd.DataFrame,
    xg_source: Path,
    elo_history_source: Path,
    elo_snapshot_source: Path,
    *,
    matches_source: Path | None = None,
    fpl_source: Path | None = None,
    calibration_source: Path | None = Path("models/market_calibration.json"),
    bankroll: float = 0,
    xi: float = 0.001,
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

    declared_capture = snapshot.get("captured_at_utc")
    if declared_capture:
        feature_as_of = pd.Timestamp(declared_capture)
        capture_timestamp_source = "snapshot"
    elif summaries:
        horizon = str(snapshot.get("horizon") or "24h")
        offset = timedelta(minutes=30) if horizon == "30m" else timedelta(hours=24)
        feature_as_of = min(pd.Timestamp(row["commence_time"]) for row in summaries) - offset
        capture_timestamp_source = "derived-legacy"
    else:
        feature_as_of = pd.Timestamp.now(tz="UTC")
        capture_timestamp_source = "generated-empty-snapshot"
    if feature_as_of.tzinfo is None:
        raise BatchPredictionError("odds captured_at_utc must include a timezone")
    feature_as_of = feature_as_of.tz_convert("UTC")
    match_dates = pd.to_datetime(matches["date"], errors="coerce", utc=True)
    training_matches = matches.loc[match_dates < feature_as_of].copy()
    if training_matches.empty:
        raise BatchPredictionError("no completed matches exist before the feature cutoff")
    training_max = pd.to_datetime(training_matches["date"], errors="coerce", utc=True).max()

    model = fit_model(training_matches, xi=xi)
    all_teams = set(training_matches["home_team"]) | set(training_matches["away_team"])
    model_teams = trained_teams(training_matches)
    xg_matches = load_xg(xg_source)
    elo_history = load_clubelo_history(elo_history_source)
    elo_snapshot = load_clubelo(elo_snapshot_source)
    calibration = load_calibration_config(calibration_source)
    xg_max = _latest_before(xg_matches, "date", feature_as_of)
    elo_history_max = _latest_before(elo_history, "valid_from", feature_as_of)
    elo_snapshot_max = _latest_before(elo_snapshot, "rating_date", feature_as_of)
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
                training_matches,
                elo_history,
                elo_snapshot,
                home_team,
                away_team,
                kickoff=feature_as_of,
            )
            probabilities = tuple(float(output[label]) for label in ("home", "draw", "away"))
        else:
            prediction = predict_hybrid_1x2(
                model,
                xg_matches,
                home_team,
                away_team,
                as_of=feature_as_of,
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
        schedule_context = fixture_schedule_context(
            training_matches, home_team, away_team, as_of=feature_as_of
        )
        schedule_adjusted = apply_context_tilt(
            probabilities,
            home_advantage=float(schedule_context["home_fatigue_advantage"]),
            weight=calibration.fatigue_weight,
        )
        fpl_context = None
        availability_advantage = 0.0
        if fpl_source is not None:
            fpl_context = load_fpl_context(
                fpl_source,
                home_team,
                away_team,
                kickoff=kickoff.to_pydatetime(),
                as_of=feature_as_of.to_pydatetime(),
            )
            availability_advantage = float(fpl_context["away"]["unavailable_impact"]) - float(
                fpl_context["home"]["unavailable_impact"]
            )
        context_adjusted = apply_context_tilt(
            schedule_adjusted,
            home_advantage=availability_advantage,
            weight=calibration.availability_weight,
        )
        decision_probabilities = blend_probabilities(
            context_adjusted,
            market_probabilities,
            model_weight=calibration.model_weight,
        )
        output["probability_layers"] = {
            "team_model": dict(zip(("home", "draw", "away"), probabilities)),
            "schedule_adjusted": dict(zip(("home", "draw", "away"), schedule_adjusted)),
            "context_adjusted": dict(zip(("home", "draw", "away"), context_adjusted)),
            "market_consensus": dict(zip(("home", "draw", "away"), market_probabilities)),
            "blended": dict(zip(("home", "draw", "away"), decision_probabilities)),
            "calibration": calibration.to_dict(),
        }
        output["market"] = compare_market(
            decision_probabilities,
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
            "captured_at_utc": None if not declared_capture else feature_as_of.isoformat(),
        }
        output["raw_market"] = {
            "best_available_odds": dict(zip(("home", "draw", "away"), odds)),
            "consensus_probabilities": dict(zip(("home", "draw", "away"), market_probabilities)),
            "bookmaker_count": summary.get("bookmaker_count"),
        }
        output["prematch_context"] = {
            "schedule": schedule_context,
            "availability": fpl_context,
            "availability_home_advantage": availability_advantage,
            "schedule_adjustment_applied": calibration.fatigue_weight != 0,
            "availability_adjustment_applied": calibration.availability_weight != 0,
            "availability_reason": (
                "free FPL player impact is recorded but weight remains zero until point-in-time snapshots have enough settled matches"
                if calibration.availability_weight == 0
                else "fitted point-in-time availability weight"
            ),
        }
        output["temporal_integrity"] = {
            "feature_as_of_utc": feature_as_of.isoformat(),
            "training_data_max_utc": None if pd.isna(training_max) else training_max.isoformat(),
            "kickoff_utc": kickoff.tz_convert("UTC").isoformat(),
            "capture_timestamp_source": capture_timestamp_source,
            "target_result_in_training": False,
            "feature_timestamps": {
                "odds_captured_at_utc": None if not declared_capture else feature_as_of.isoformat(),
                "matches_data_max_utc": None if pd.isna(training_max) else training_max.isoformat(),
                "xg_data_max_utc": None if pd.isna(xg_max) else xg_max.isoformat(),
                "elo_history_max_utc": None if pd.isna(elo_history_max) else elo_history_max.isoformat(),
                "elo_snapshot_utc": None if pd.isna(elo_snapshot_max) else elo_snapshot_max.isoformat(),
                "fpl_captured_at_utc": None if fpl_context is None else fpl_context.get("captured_at_utc"),
                "calibration_fitted_at_utc": calibration.fitted_at_utc,
            },
        }
        output["decision_id"] = canonical_hash(
            {
                "event_id": summary.get("event_id"),
                "horizon": snapshot.get("horizon"),
                "captured_at_utc": feature_as_of.isoformat(),
                "probabilities": decision_probabilities,
            }
        )
        predictions.append(output)
    try:
        package_version = version("football-quant")
    except PackageNotFoundError:
        package_version = "0.2.0"
    generated_at = datetime.now(timezone.utc).isoformat()
    fpl_as_of = None
    if fpl_source is not None:
        try:
            fpl_as_of = json.loads(fpl_source.read_text(encoding="utf-8")).get("captured_at_utc")
        except (OSError, json.JSONDecodeError, AttributeError):
            fpl_as_of = None
    sources = {
        "odds": source_record(odds_source, as_of_utc=feature_as_of.isoformat()),
        "matches": source_record(matches_source, as_of_utc=feature_as_of.isoformat()),
        "xg": source_record(xg_source, as_of_utc=feature_as_of.isoformat()),
        "elo_history": source_record(elo_history_source, as_of_utc=feature_as_of.isoformat()),
        "elo_snapshot": source_record(elo_snapshot_source, as_of_utc=feature_as_of.isoformat()),
        "fpl": source_record(fpl_source, as_of_utc=fpl_as_of),
        "calibration": source_record(calibration_source, as_of_utc=calibration.fitted_at_utc),
    }
    return {
        "schema_version": 2,
        "generated_at_utc": generated_at,
        "odds_captured_at_utc": None if not declared_capture else feature_as_of.isoformat(),
        "league": "epl",
        "horizon": snapshot.get("horizon"),
        "odds_snapshot": str(odds_source),
        "elo_snapshot": str(elo_snapshot_source),
        "fpl_snapshot": None if fpl_source is None else str(fpl_source),
        "calibration_snapshot": None if calibration_source is None else str(calibration_source),
        "bankroll": bankroll,
        "model_config": {"xi": xi, "xg_alpha": xg_alpha, "elo_weight": elo_weight},
        "audit_manifest": {
            "schema_version": 1,
            "project": "football-quant",
            "project_version": package_version,
            "feature_as_of_utc": feature_as_of.isoformat(),
            "capture_timestamp_source": capture_timestamp_source,
            "sources": sources,
        },
        "prediction_count": len(predictions),
        "predictions": predictions,
    }


def save_batch_predictions(payload: dict[str, Any], root: Path) -> Path:
    generated = datetime.fromisoformat(str(payload["generated_at_utc"]))
    timestamp = generated.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    destination = root / str(payload["horizon"]) / f"{timestamp}.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        raise FileExistsError(f"prediction artifact already exists: {destination}")
    materialize_audit_objects(payload, root.parent / "audit")
    temporary = destination.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(destination)
    return destination
