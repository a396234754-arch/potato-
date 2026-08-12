"""Small dependency-free probability helpers."""

from __future__ import annotations

from math import isfinite, log
from typing import Iterable


LABELS = ("home", "draw", "away")


def actual_label(home_goals: int, away_goals: int) -> str:
    if home_goals > away_goals:
        return "home"
    if home_goals < away_goals:
        return "away"
    return "draw"


def normalize_1x2(values: Iterable[float]) -> tuple[float, float, float]:
    probabilities = tuple(float(value) for value in values)
    if len(probabilities) != 3:
        raise ValueError("1X2 probabilities must contain exactly three values")
    if any(not isfinite(value) or value < 0 for value in probabilities):
        raise ValueError("probabilities must be finite and non-negative")
    total = sum(probabilities)
    if total <= 0:
        raise ValueError("probability total must be greater than zero")
    return tuple(value / total for value in probabilities)  # type: ignore[return-value]


def fair_odds(values: Iterable[float]) -> tuple[float, float, float]:
    probabilities = normalize_1x2(values)
    return tuple(float("inf") if value == 0 else 1 / value for value in probabilities)  # type: ignore[return-value]


def log_loss(actual: str, values: Iterable[float], epsilon: float = 1e-15) -> float:
    if actual not in LABELS:
        raise ValueError(f"actual must be one of {LABELS}")
    probabilities = normalize_1x2(values)
    probability = probabilities[LABELS.index(actual)]
    return -log(max(probability, epsilon))


def brier_score(actual: str, values: Iterable[float]) -> float:
    if actual not in LABELS:
        raise ValueError(f"actual must be one of {LABELS}")
    probabilities = normalize_1x2(values)
    targets = tuple(1.0 if label == actual else 0.0 for label in LABELS)
    return sum((probability - target) ** 2 for probability, target in zip(probabilities, targets))
