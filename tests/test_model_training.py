from __future__ import annotations

import pandas as pd
import pytest

from football_quant import model


def completed_matches() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "date": pd.Timestamp("2026-01-01"),
                "home_team": "Home",
                "away_team": "Away",
                "goals_home": 2,
                "goals_away": 1,
            }
        ]
    )


def test_fit_model_rejects_empty_history():
    with pytest.raises(ValueError, match="without completed matches"):
        model.fit_model(pd.DataFrame())


def test_fit_model_retries_without_gradient_after_optimization_failure(monkeypatch):
    fit_calls = []
    constructed = []

    class FakeModel:
        def fit(self, **kwargs):
            fit_calls.append(kwargs)
            if kwargs["use_gradient"]:
                raise ValueError("Optimization failed: synthetic test failure")

    def fake_constructor(**kwargs):
        constructed.append(kwargs)
        return FakeModel()

    monkeypatch.setattr(model.pb.models, "dixon_coles_weights", lambda dates, xi: [1.0])
    monkeypatch.setattr(model.pb.models, "DixonColesGoalModel", fake_constructor)

    fitted = model.fit_model(completed_matches(), xi=0.02)

    assert isinstance(fitted, FakeModel)
    assert len(constructed) == 2
    assert [call["use_gradient"] for call in fit_calls] == [True, False]
    assert fit_calls[1]["minimizer_options"]["maxiter"] == 10000


def test_fit_model_does_not_hide_unrelated_value_errors(monkeypatch):
    class FakeModel:
        def fit(self, **kwargs):
            raise ValueError("invalid team encoding")

    monkeypatch.setattr(model.pb.models, "dixon_coles_weights", lambda dates, xi: [1.0])
    monkeypatch.setattr(
        model.pb.models,
        "DixonColesGoalModel",
        lambda **kwargs: FakeModel(),
    )

    with pytest.raises(ValueError, match="invalid team encoding"):
        model.fit_model(completed_matches())
