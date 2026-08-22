"""Leakage-safe market blending and deployable calibration settings."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from math import exp
from pathlib import Path
from typing import Iterable

import numpy as np
import pandas as pd

from .market import devig_1x2
from .probabilities import LABELS, brier_score, log_loss, normalize_1x2


@dataclass(frozen=True)
class CalibrationConfig:
    model_weight: float = 0.25
    fatigue_weight: float = 0.0
    availability_weight: float = 0.0
    sample_size: int = 0
    source: str = "conservative-prior"
    fitted_at_utc: str | None = None

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def blend_probabilities(
    model_probabilities: Iterable[float],
    market_probabilities: Iterable[float],
    *,
    model_weight: float,
) -> tuple[float, float, float]:
    if not 0 <= model_weight <= 1:
        raise ValueError("model_weight must be between 0 and 1")
    model = normalize_1x2(model_probabilities)
    market = normalize_1x2(market_probabilities)
    return normalize_1x2(
        model_weight * model_value + (1 - model_weight) * market_value
        for model_value, market_value in zip(model, market)
    )


def apply_context_tilt(
    probabilities: Iterable[float],
    *,
    home_advantage: float,
    weight: float,
) -> tuple[float, float, float]:
    base = normalize_1x2(probabilities)
    factor = exp(float(weight) * float(home_advantage))
    return normalize_1x2((base[0] * factor, base[1], base[2] / factor))


def load_calibration_config(source: Path | None) -> CalibrationConfig:
    if source is None or not source.is_file():
        return CalibrationConfig()
    try:
        payload = json.loads(source.read_text(encoding="utf-8"))
        config = CalibrationConfig(
            model_weight=float(payload["model_weight"]),
            fatigue_weight=float(payload.get("fatigue_weight", 0.0)),
            availability_weight=float(payload.get("availability_weight", 0.0)),
            sample_size=int(payload.get("sample_size", 0)),
            source=str(payload.get("source") or "saved-calibration"),
            fitted_at_utc=payload.get("fitted_at_utc"),
        )
    except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError) as error:
        raise ValueError(f"invalid market calibration config: {source}") from error
    if not 0 <= config.model_weight <= 1:
        raise ValueError("calibration model_weight must be between 0 and 1")
    return config


def save_calibration_config(config: CalibrationConfig, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(destination.suffix + ".tmp")
    temporary.write_text(
        json.dumps(config.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    temporary.replace(destination)


def _valid_rows(frame: pd.DataFrame) -> pd.DataFrame:
    required = {
        "actual",
        "p_home",
        "p_draw",
        "p_away",
        "market_home_odds",
        "market_draw_odds",
        "market_away_odds",
        "home_fatigue_advantage",
    }
    missing = sorted(required.difference(frame.columns))
    if missing:
        raise ValueError(f"calibration input is missing columns: {', '.join(missing)}")
    valid = frame.loc[frame["actual"].isin(LABELS)].copy()
    numeric = [column for column in required if column != "actual"]
    for column in numeric:
        valid[column] = pd.to_numeric(valid[column], errors="coerce")
    valid = valid.dropna(subset=numeric)
    valid = valid.loc[
        (valid[["market_home_odds", "market_draw_odds", "market_away_odds"]] > 1).all(axis=1)
    ]
    if "date" in valid:
        valid["date"] = pd.to_datetime(valid["date"], errors="coerce")
        valid = valid.sort_values("date")
    return valid.reset_index(drop=True)


def _arrays(frame: pd.DataFrame) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    model = frame[["p_home", "p_draw", "p_away"]].to_numpy(dtype=float)
    market = np.array(
        [
            devig_1x2(row)
            for row in frame[
                ["market_home_odds", "market_draw_odds", "market_away_odds"]
            ].itertuples(index=False, name=None)
        ],
        dtype=float,
    )
    advantage = frame["home_fatigue_advantage"].to_numpy(dtype=float)
    actual = np.array([LABELS.index(value) for value in frame["actual"]], dtype=int)
    return model, market, advantage, actual


def _decision_array(
    model: np.ndarray,
    market: np.ndarray,
    advantage: np.ndarray,
    *,
    model_weight: float,
    fatigue_weight: float,
) -> np.ndarray:
    factors = np.exp(fatigue_weight * advantage)
    adjusted = model.copy()
    adjusted[:, 0] *= factors
    adjusted[:, 2] /= factors
    adjusted /= adjusted.sum(axis=1, keepdims=True)
    blended = model_weight * adjusted + (1 - model_weight) * market
    return blended / blended.sum(axis=1, keepdims=True)


def _fit_parameters(frame: pd.DataFrame) -> tuple[float, float]:
    model, market, advantage, actual = _arrays(frame)
    best = (float("inf"), 0.25, 0.0)
    for model_weight in np.linspace(0, 1, 21):
        for fatigue_weight in np.linspace(-0.5, 0.5, 21):
            probabilities = _decision_array(
                model,
                market,
                advantage,
                model_weight=float(model_weight),
                fatigue_weight=float(fatigue_weight),
            )
            loss = float(-np.log(np.clip(probabilities[np.arange(len(actual)), actual], 1e-15, 1)).mean())
            candidate = (loss, float(model_weight), float(fatigue_weight))
            if loss < best[0] - 1e-12 or (
                abs(loss - best[0]) <= 1e-12 and abs(candidate[2]) < abs(best[2])
            ):
                best = candidate
    return best[1], best[2]


def _fit_model_weight(frame: pd.DataFrame, *, fatigue_weight: float = 0.0) -> float:
    model, market, advantage, actual = _arrays(frame)
    best_loss = float("inf")
    best_weight = 0.25
    for model_weight in np.linspace(0, 1, 21):
        probabilities = _decision_array(
            model,
            market,
            advantage,
            model_weight=float(model_weight),
            fatigue_weight=fatigue_weight,
        )
        loss = float(
            -np.log(np.clip(probabilities[np.arange(len(actual)), actual], 1e-15, 1)).mean()
        )
        if loss < best_loss:
            best_loss = loss
            best_weight = float(model_weight)
    return best_weight


def _metrics(frame: pd.DataFrame, *, model_weight: float, fatigue_weight: float) -> dict[str, float | int]:
    model, market, advantage, actual_indices = _arrays(frame)
    blended = _decision_array(
        model,
        market,
        advantage,
        model_weight=model_weight,
        fatigue_weight=fatigue_weight,
    )
    actual = frame["actual"].tolist()
    return {
        "matches": len(frame),
        "team_model_log_loss": float(np.mean([log_loss(label, row) for label, row in zip(actual, model)])),
        "market_log_loss": float(np.mean([log_loss(label, row) for label, row in zip(actual, market)])),
        "blended_log_loss": float(np.mean([log_loss(label, row) for label, row in zip(actual, blended)])),
        "team_model_brier": float(np.mean([brier_score(label, row) for label, row in zip(actual, model)])),
        "market_brier": float(np.mean([brier_score(label, row) for label, row in zip(actual, market)])),
        "blended_brier": float(np.mean([brier_score(label, row) for label, row in zip(actual, blended)])),
        "blended_accuracy": float((blended.argmax(axis=1) == actual_indices).mean()),
    }


def reliability_report(
    frame: pd.DataFrame,
    *,
    probability_columns: tuple[str, str, str] = ("p_home", "p_draw", "p_away"),
    bins: int = 10,
) -> dict[str, object]:
    if bins < 2:
        raise ValueError("bins must be at least 2")
    required = {"actual", *probability_columns}
    missing = sorted(required.difference(frame.columns))
    if missing:
        raise ValueError(f"calibration report is missing columns: {', '.join(missing)}")
    valid = frame.loc[frame["actual"].isin(LABELS)].copy()
    for column in probability_columns:
        valid[column] = pd.to_numeric(valid[column], errors="coerce")
    valid = valid.dropna(subset=list(probability_columns))
    outcomes: dict[str, list[dict[str, float | int]]] = {}
    calibration_errors = []
    for label, column in zip(LABELS, probability_columns):
        probabilities = valid[column].clip(0, 1)
        targets = (valid["actual"] == label).astype(float)
        bucket = np.minimum((probabilities * bins).astype(int), bins - 1)
        rows = []
        for index in range(bins):
            selected = bucket == index
            count = int(selected.sum())
            if count == 0:
                continue
            predicted = float(probabilities.loc[selected].mean())
            observed = float(targets.loc[selected].mean())
            calibration_errors.append(count * abs(predicted - observed))
            rows.append(
                {
                    "bin_start": index / bins,
                    "bin_end": (index + 1) / bins,
                    "count": count,
                    "mean_probability": predicted,
                    "observed_frequency": observed,
                }
            )
        outcomes[label] = rows
    denominator = max(1, len(valid) * len(LABELS))
    return {
        "matches": len(valid),
        "bins": bins,
        "multiclass_ece": float(sum(calibration_errors) / denominator),
        "outcomes": outcomes,
    }


def fit_market_calibration(
    frame: pd.DataFrame,
    *,
    validation_start: pd.Timestamp | None = None,
    min_train: int = 100,
) -> tuple[CalibrationConfig, dict[str, object]]:
    valid = _valid_rows(frame)
    if len(valid) < min_train + 20:
        raise ValueError(
            f"market calibration requires at least {min_train + 20} valid rows; found {len(valid)}"
        )
    if validation_start is not None:
        if "date" not in valid:
            raise ValueError("validation_start requires a date column")
        train = valid.loc[valid["date"] < validation_start]
        validation = valid.loc[valid["date"] >= validation_start]
    else:
        split = max(min_train, int(len(valid) * 0.8))
        train = valid.iloc[:split]
        validation = valid.iloc[split:]
    if len(train) < min_train or validation.empty:
        raise ValueError("calibration train/validation split is too small")
    train_model_weight, train_fatigue_weight = _fit_parameters(train)
    candidate_metrics = _metrics(
        validation,
        model_weight=train_model_weight,
        fatigue_weight=train_fatigue_weight,
    )
    no_fatigue_metrics = _metrics(
        validation,
        model_weight=train_model_weight,
        fatigue_weight=0.0,
    )
    fatigue_gain = float(no_fatigue_metrics["blended_log_loss"]) - float(
        candidate_metrics["blended_log_loss"]
    )
    fatigue_stable = abs(train_fatigue_weight) < 0.49 and fatigue_gain >= 0.001
    if not fatigue_stable:
        train_fatigue_weight = 0.0
        train_model_weight = _fit_model_weight(train)
        deploy_fatigue_weight = 0.0
        deploy_model_weight = _fit_model_weight(valid)
    else:
        deploy_model_weight, deploy_fatigue_weight = _fit_parameters(valid)
    config = CalibrationConfig(
        model_weight=deploy_model_weight,
        fatigue_weight=deploy_fatigue_weight,
        availability_weight=0.0,
        sample_size=len(valid),
        source="free-football-data-rolling-backtest",
        fitted_at_utc=datetime.now(timezone.utc).isoformat(),
    )
    validation_model, validation_market, validation_advantage, _ = _arrays(validation)
    validation_probabilities = _decision_array(
        validation_model,
        validation_market,
        validation_advantage,
        model_weight=train_model_weight,
        fatigue_weight=train_fatigue_weight,
    )
    report: dict[str, object] = {
        "schema_version": 1,
        "method": "chronological holdout; base team probabilities are expanding-window predictions",
        "market_proxy": "football-data.co.uk AvgH/AvgD/AvgA average pre-closing odds",
        "availability_weight": 0.0,
        "availability_reason": "historical point-in-time FPL snapshots are not yet sufficient for fitting",
        "fatigue_deployed": fatigue_stable,
        "fatigue_validation_log_loss_gain": fatigue_gain,
        "fatigue_reason": (
            "validated chronological improvement"
            if fatigue_stable
            else "feature recorded but coefficient held at zero because validation gain was unstable or too small"
        ),
        "train_matches": len(train),
        "validation_matches": len(validation),
        "validation_start": None if validation_start is None else str(validation_start),
        "train_parameters": {
            "model_weight": train_model_weight,
            "fatigue_weight": train_fatigue_weight,
        },
        "validation_metrics": _metrics(
            validation,
            model_weight=train_model_weight,
            fatigue_weight=train_fatigue_weight,
        ),
        "validation_reliability": reliability_report(
            pd.DataFrame(
                {
                    "actual": validation["actual"].to_numpy(),
                    "p_home": validation_probabilities[:, 0],
                    "p_draw": validation_probabilities[:, 1],
                    "p_away": validation_probabilities[:, 2],
                }
            )
        ),
        "deploy_config": config.to_dict(),
    }
    return config, report
