from __future__ import annotations

import json
from types import SimpleNamespace

import pandas as pd
import pytest

import football_quant.batch as batch


def test_predict_odds_snapshot_builds_market_ready_report(tmp_path, monkeypatch):
    source = tmp_path / "odds.json"
    source.write_text(
        json.dumps(
            {
                "horizon": "24h",
                "leagues": {
                    "epl": {
                        "eligible_summaries": [
                            {
                                "event_id": "one",
                                "commence_time": "2026-08-20T19:00:00Z",
                                "home_team": "Arsenal FC",
                                "away_team": "Chelsea FC",
                                "best_available_odds": {"home": 2.1, "draw": 3.5, "away": 4.0},
                                "consensus_probabilities": {"home": 0.48, "draw": 0.29, "away": 0.23},
                                "timing_error_seconds": 0,
                                "bookmaker_count": 3,
                            }
                        ]
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    matches = pd.DataFrame(
        [
            {
                "date": f"2025-01-{day:02d}",
                "home_team": "Arsenal",
                "away_team": "Chelsea",
                "goals_home": 1,
                "goals_away": 0,
            }
            for day in range(1, 7)
        ]
    )
    prediction = SimpleNamespace(
        home=0.5,
        draw=0.3,
        away=0.2,
        to_dict=lambda: {"home_team": "Arsenal", "away_team": "Chelsea", "home": 0.5, "draw": 0.3, "away": 0.2},
    )
    monkeypatch.setattr(batch, "fit_model", lambda _: object())
    monkeypatch.setattr(batch, "load_xg", lambda _: pd.DataFrame())
    monkeypatch.setattr(batch, "load_clubelo_history", lambda _: pd.DataFrame())
    monkeypatch.setattr(batch, "load_clubelo", lambda _: pd.DataFrame())
    monkeypatch.setattr(batch, "predict_hybrid_1x2", lambda *args, **kwargs: prediction)

    result = batch.predict_odds_snapshot(
        source,
        matches,
        tmp_path / "xg.csv",
        tmp_path / "history.csv",
        tmp_path / "snapshot.csv",
        bankroll=1000,
    )
    assert result["prediction_count"] == 1
    row = result["predictions"][0]
    assert row["model_kind"] == "dixon-coles-hybrid"
    assert row["market_snapshot"]["event_id"] == "one"
    assert row["market"]["bankroll"] == 1000


def test_predict_odds_snapshot_rejects_invalid_payload(tmp_path):
    source = tmp_path / "bad.json"
    source.write_text("{}", encoding="utf-8")
    with pytest.raises(batch.BatchPredictionError, match="invalid"):
        batch.predict_odds_snapshot(
            source,
            pd.DataFrame(),
            tmp_path / "xg.csv",
            tmp_path / "history.csv",
            tmp_path / "snapshot.csv",
        )
