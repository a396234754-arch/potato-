"""Complete live evaluation metrics with horizon splits and bootstrap intervals."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable

import numpy as np
import pandas as pd


def _calibration_curve(frame: pd.DataFrame, bins: int = 10) -> dict[str, list[dict[str, float | int]]]:
    if frame.empty:
        return {outcome: [] for outcome in ("home", "draw", "away")}
    curves: dict[str, list[dict[str, float | int]]] = {}
    edges = np.linspace(0.0, 1.0, bins + 1)
    actual = frame["actual"].astype(str).to_numpy()
    for outcome in ("home", "draw", "away"):
        probabilities = pd.to_numeric(frame[f"p_{outcome}"], errors="coerce").to_numpy(float)
        observed = (actual == outcome).astype(float)
        rows = []
        for index in range(bins):
            selected = np.isfinite(probabilities) & (probabilities >= edges[index]) & (
                probabilities <= edges[index + 1] if index == bins - 1 else probabilities < edges[index + 1]
            )
            if selected.any():
                rows.append({"lower": float(edges[index]), "upper": float(edges[index + 1]), "count": int(selected.sum()), "mean_probability": float(probabilities[selected].mean()), "observed_frequency": float(observed[selected].mean())})
        curves[outcome] = rows
    return curves


def _ece(frame: pd.DataFrame, bins: int = 10) -> float | None:
    if frame.empty:
        return None
    total = len(frame) * 3
    error = 0.0
    for rows in _calibration_curve(frame, bins).values():
        for row in rows:
            error += int(row["count"]) * abs(float(row["mean_probability"]) - float(row["observed_frequency"]))
    return error / total


def _max_drawdown(profits: pd.Series) -> float:
    equity = np.concatenate(([0.0], pd.to_numeric(profits, errors="coerce").fillna(0.0).cumsum().to_numpy(float)))
    return float((np.maximum.accumulate(equity) - equity).max(initial=0.0))


def _metric_values(frame: pd.DataFrame) -> dict[str, float | int | None]:
    if frame.empty:
        return {"matches": 0}
    total_stake = float(pd.to_numeric(frame["stake"], errors="coerce").fillna(0.0).sum())
    total_profit = float(pd.to_numeric(frame["profit"], errors="coerce").fillna(0.0).sum())
    values: dict[str, float | int | None] = {
        "matches": len(frame),
        "accuracy": float((frame["actual"] == frame["predicted"]).mean()),
        "log_loss": float(frame["log_loss"].mean()),
        "brier": float(frame["brier"].mean()),
        "ece": _ece(frame),
        "staked": total_stake,
        "profit": total_profit,
        "roi": 0.0 if total_stake == 0 else total_profit / total_stake,
        "max_drawdown": _max_drawdown(frame.sort_values("date")["profit"]),
    }
    market = frame.dropna(subset=["market_log_loss", "market_brier"]) if {"market_log_loss", "market_brier"}.issubset(frame) else frame.iloc[0:0]
    values["market_matches"] = len(market)
    values["market_log_loss"] = None if market.empty else float(market["market_log_loss"].mean())
    values["market_brier"] = None if market.empty else float(market["market_brier"].mean())
    values["log_loss_gain_vs_market"] = None if market.empty else float((market["market_log_loss"] - market["log_loss"]).mean())
    values["brier_gain_vs_market"] = None if market.empty else float((market["market_brier"] - market["brier"]).mean())
    clv = pd.to_numeric(frame.get("clv", pd.Series(dtype=float)), errors="coerce").dropna()
    values["clv_matches"] = len(clv)
    values["mean_clv"] = None if clv.empty else float(clv.mean())
    return values


def _bootstrap(
    frame: pd.DataFrame,
    *,
    samples: int,
    seed: int,
) -> dict[str, dict[str, float]]:
    if frame.empty or samples <= 0:
        return {}
    rng = np.random.default_rng(seed)
    keys = ("accuracy", "log_loss", "brier", "ece", "roi", "max_drawdown", "log_loss_gain_vs_market", "brier_gain_vs_market", "mean_clv")
    values: dict[str, list[float]] = {key: [] for key in keys}
    for _ in range(samples):
        sample = frame.iloc[rng.integers(0, len(frame), len(frame))]
        metrics = _metric_values(sample)
        for key in keys:
            value = metrics.get(key)
            if value is not None and np.isfinite(float(value)):
                values[key].append(float(value))
    return {
        key: {"low": float(np.quantile(rows, 0.025)), "high": float(np.quantile(rows, 0.975))}
        for key, rows in values.items()
        if rows
    }


def live_metrics_report(
    frame: pd.DataFrame,
    *,
    bootstrap_samples: int = 1000,
    seed: int = 20260822,
) -> dict[str, Any]:
    groups: dict[str, Any] = {}
    horizon_groups = [] if "horizon" not in frame.columns else [(str(h), group) for h, group in frame.groupby("horizon")]
    for label, subset in [("overall", frame), *horizon_groups]:
        metrics = _metric_values(subset)
        groups[label] = {
            "metrics": metrics,
            "calibration_curve": _calibration_curve(subset),
            "bootstrap_95_ci": _bootstrap(subset, samples=bootstrap_samples, seed=seed),
            "status": "ready" if len(subset) >= 200 else "collecting",
        }
    return {
        "schema_version": 1,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "bootstrap_samples": bootstrap_samples,
        "bootstrap_seed": seed,
        "horizons": groups,
        "notes": {
            "clv": "log(obtained decimal odds / recorded closing odds); null until a point-in-time closing price is available",
            "market_gain": "positive values mean the deployed probability beat the de-vigged market baseline",
            "completion_threshold": "each horizon requires at least 200 strictly pre-match settled predictions",
        },
    }
