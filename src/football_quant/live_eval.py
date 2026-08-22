"""Settle saved pre-match predictions against completed Premier League results."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import pandas as pd

from .probabilities import actual_label, brier_score, log_loss
from .team_names import team_key


def evaluate_saved_predictions(
    predictions_root: Path, matches: pd.DataFrame
) -> tuple[pd.DataFrame, dict[str, float | int]]:
    candidates: dict[tuple[str, str], dict[str, Any]] = {}
    for source in predictions_root.glob("*/*.json"):
        try:
            payload = json.loads(source.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        horizon = str(payload.get("horizon") or "")
        for row in payload.get("predictions") or []:
            metadata = row.get("market_snapshot") or {}
            event_id = str(metadata.get("event_id") or "")
            if not event_id or not horizon:
                continue
            key = (event_id, horizon)
            error = abs(float(metadata.get("timing_error_seconds") or 0))
            existing = candidates.get(key)
            if existing is None or error < existing["_timing_abs"]:
                candidates[key] = {
                    **row,
                    "_horizon": horizon,
                    "_source": str(source),
                    "_timing_abs": error,
                    "_generated_at_utc": payload.get("generated_at_utc"),
                    "_captured_at_utc": payload.get("odds_captured_at_utc"),
                }

    results = matches.copy()
    results["_date"] = pd.to_datetime(results["date"], errors="coerce").dt.date
    results["_home"] = results["home_team"].map(team_key)
    results["_away"] = results["away_team"].map(team_key)
    settled = []
    for row in candidates.values():
        metadata = row["market_snapshot"]
        try:
            kickoff_date = pd.Timestamp(metadata["commence_time"]).date()
            layers = row.get("probability_layers") or {}
            decision = layers.get("blended") or row
            probabilities = tuple(float(decision[label]) for label in ("home", "draw", "away"))
        except (KeyError, TypeError, ValueError):
            continue
        home = team_key(metadata.get("provider_home_team") or row.get("home_team", ""))
        away = team_key(metadata.get("provider_away_team") or row.get("away_team", ""))
        matched = results.loc[
            (results["_date"] == kickoff_date)
            & (results["_home"] == home)
            & (results["_away"] == away)
        ]
        if len(matched) != 1:
            continue
        fixture = matched.iloc[0]
        actual = actual_label(int(fixture["goals_home"]), int(fixture["goals_away"]))
        stake = 0.0
        profit = 0.0
        clv_weighted = 0.0
        clv_stake = 0.0
        closing_columns = {
            "home": "closing_home_odds",
            "draw": "closing_draw_odds",
            "away": "closing_away_odds",
        }
        for selection in (row.get("market") or {}).get("selections") or []:
            amount = float(selection.get("stake") or 0)
            price = float(selection.get("decimal_odds") or 0)
            stake += amount
            profit += amount * (price - 1) if selection.get("outcome") == actual else -amount
            closing = pd.to_numeric(fixture.get(closing_columns.get(str(selection.get("outcome")), "")), errors="coerce")
            if amount > 0 and pd.notna(closing) and float(closing) > 1 and price > 1:
                clv_weighted += amount * math.log(price / float(closing))
                clv_stake += amount
        market_layer = layers.get("market_consensus") or {}
        try:
            market_probabilities = tuple(float(market_layer[label]) for label in ("home", "draw", "away"))
        except (KeyError, TypeError, ValueError):
            market_probabilities = None
        settled.append(
            {
                "date": fixture["date"],
                "horizon": row["_horizon"],
                "home_team": fixture["home_team"],
                "away_team": fixture["away_team"],
                "actual": actual,
                "predicted": ("home", "draw", "away")[probabilities.index(max(probabilities))],
                "p_home": probabilities[0],
                "p_draw": probabilities[1],
                "p_away": probabilities[2],
                "log_loss": log_loss(actual, probabilities),
                "brier": brier_score(actual, probabilities),
                "stake": stake,
                "profit": profit,
                "source": row["_source"],
                "event_id": metadata.get("event_id"),
                "kickoff_utc": metadata.get("commence_time"),
                "captured_at_utc": metadata.get("captured_at_utc") or row.get("_captured_at_utc"),
                "generated_at_utc": row.get("_generated_at_utc"),
                "timing_error_seconds": metadata.get("timing_error_seconds"),
                "team_p_home": float((layers.get("team_model") or row)["home"]),
                "team_p_draw": float((layers.get("team_model") or row)["draw"]),
                "team_p_away": float((layers.get("team_model") or row)["away"]),
                "market_p_home": market_layer.get("home"),
                "market_p_draw": market_layer.get("draw"),
                "market_p_away": market_layer.get("away"),
                "market_log_loss": None if market_probabilities is None else log_loss(actual, market_probabilities),
                "market_brier": None if market_probabilities is None else brier_score(actual, market_probabilities),
                "clv": None if clv_stake == 0 else clv_weighted / clv_stake,
                "calibration_source": (layers.get("calibration") or {}).get("source"),
                "decision_id": row.get("decision_id"),
            }
        )
    frame = pd.DataFrame(settled)
    if frame.empty:
        return frame, {"matches": 0, "staked": 0.0, "profit": 0.0, "roi": 0.0}
    total_stake = float(frame["stake"].sum())
    summary: dict[str, float | int] = {
        "matches": len(frame),
        "accuracy": float((frame["actual"] == frame["predicted"]).mean()),
        "log_loss": float(frame["log_loss"].mean()),
        "brier": float(frame["brier"].mean()),
        "staked": total_stake,
        "profit": float(frame["profit"].sum()),
        "roi": 0.0 if total_stake == 0 else float(frame["profit"].sum() / total_stake),
    }
    return frame.sort_values(["date", "horizon"]), summary
